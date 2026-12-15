"""Simulation policy learned offline with upstream OpenCog MOSES."""
import ast
import csv
import json
import math
import operator
from pathlib import Path

from brain.charging_optimizer import ChargingOptimizer, OptimizationResult

FEATURES = ("current_limit_a", "thermal_margin_fraction")
TARGET = "thermal_derate_fraction"
POLICY_FORMAT_VERSION = 2
MOSES_COMMIT = "f88ccd3279f3dd853e8c23103be5376a0e7eafc1"
COGUTIL_COMMIT = "ad20fb4a80bb5bfdf6421938fdba3b9fd1523bb3"


class MosesPolicyError(ValueError):
    """An upstream MOSES candidate cannot be evaluated safely."""


def write_simulation_datasets(directory, *, max_current_a=10.0, samples_per_axis=21):
    if (
        isinstance(max_current_a, bool)
        or not isinstance(max_current_a, (int, float))
        or not math.isfinite(max_current_a)
        or max_current_a <= 0
    ):
        raise ValueError("max_current_a must be positive and finite")
    if (
        isinstance(samples_per_axis, bool)
        or not isinstance(samples_per_axis, int)
        or samples_per_axis < 3
    ):
        raise ValueError("samples_per_axis must be an integer of at least 3")

    rows = []
    for current_index in range(samples_per_axis):
        current_limit = max_current_a * current_index / (samples_per_axis - 1)
        for margin_index in range(samples_per_axis):
            margin = margin_index / (samples_per_axis - 1)
            rows.append({
                "current_limit_a": current_limit,
                "thermal_margin_fraction": margin,
                TARGET: margin,
            })

    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    train_path = root / "train.csv"
    holdout_path = root / "holdout.csv"
    for path, selected_rows in (
        (train_path, [row for index, row in enumerate(rows) if index % 5]),
        (holdout_path, [row for index, row in enumerate(rows) if index % 5 == 0]),
    ):
        with path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=(*FEATURES, TARGET))
            writer.writeheader()
            writer.writerows(
                {
                    key: f"{value:.8f}"
                    for key, value in row.items()
                }
                for row in selected_rows
            )
    return train_path, holdout_path


def load_simulation_rows(path):
    with Path(path).open(newline="", encoding="utf-8") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or ()) != (*FEATURES, TARGET):
            raise ValueError("simulation dataset has an unexpected schema")
        rows = []
        for row in reader:
            values = {}
            for name in (*FEATURES, TARGET):
                try:
                    value = float(row[name])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"{name} must be a finite number") from exc
                if not math.isfinite(value):
                    raise ValueError(f"{name} must be a finite number")
                values[name] = value
            rows.append(values)
    if not rows:
        raise ValueError("simulation dataset is empty")
    return rows


def _extract_expression(source):
    try:
        module = ast.parse(source, mode="exec")
    except SyntaxError as exc:
        raise MosesPolicyError("MOSES output is not valid Python") from exc

    if len(module.body) == 1 and isinstance(module.body[0], ast.Expr):
        expression = module.body[0].value
        if isinstance(expression, ast.Lambda):
            return tuple(argument.arg for argument in expression.args.args), expression.body
        return (), expression

    functions = [
        statement for statement in module.body
        if isinstance(statement, ast.FunctionDef)
    ]
    moses_function = next(
        (statement for statement in functions if statement.name == "moses_eval"),
        None,
    )
    for statement in ([moses_function] if moses_function else functions):
        if isinstance(statement, ast.FunctionDef):
            returns = [
                node for node in statement.body
                if isinstance(node, ast.Return) and node.value is not None
            ]
            if len(returns) != 1 or not statement.args.args:
                continue
            return tuple(argument.arg for argument in statement.args.args), returns[0].value
    raise MosesPolicyError("MOSES output must contain one numeric expression")


_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _add_all(*values):
    return sum(values)


def _multiply_all(*values):
    result = 1.0
    for value in values:
        result *= value
    return result


def _protected_divide(numerator, denominator):
    return numerator / (denominator + 0.000001)


_SAFE_FUNCTIONS = {
    "abs": abs,
    "adds": _add_all,
    "exp": math.exp,
    "log": math.log,
    "max": max,
    "min": min,
    "muls": _multiply_all,
    "pdiv": _protected_divide,
    "sin": math.sin,
    "sqrt": math.sqrt,
}


def _evaluate_node(node, names):
    if isinstance(node, ast.Constant) and (
        isinstance(node.value, (int, float)) and not isinstance(node.value, bool)
    ):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in names:
            return names[node.id]
        if node.id in _SAFE_FUNCTIONS:
            return _SAFE_FUNCTIONS[node.id]
        raise MosesPolicyError(f"unknown name in MOSES output: {node.id}")
    if isinstance(node, ast.Subscript):
        container = _evaluate_node(node.value, names)
        index = node.slice
        if isinstance(index, ast.Constant) and isinstance(
            index.value, (int, str)
        ) and not isinstance(index.value, bool):
            try:
                return container[index.value]
            except (IndexError, KeyError, TypeError) as exc:
                raise MosesPolicyError("MOSES output references an unknown input") from exc
        raise MosesPolicyError("MOSES output uses an unsupported input index")
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left = _evaluate_node(node.left, names)
        right = _evaluate_node(node.right, names)
        if isinstance(node.op, ast.Pow) and abs(right) > 8:
            raise MosesPolicyError("MOSES output exponent is outside the safe range")
        try:
            return _BINARY_OPERATORS[type(node.op)](left, right)
        except (ArithmeticError, OverflowError, TypeError) as exc:
            raise MosesPolicyError("MOSES output arithmetic failed") from exc
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return _UNARY_OPERATORS[type(node.op)](_evaluate_node(node.operand, names))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        function = _SAFE_FUNCTIONS.get(node.func.id)
        if function is None or node.keywords:
            raise MosesPolicyError("MOSES output calls an unsupported function")
        arguments = [_evaluate_node(argument, names) for argument in node.args]
        try:
            return function(*arguments)
        except (ArithmeticError, OverflowError, TypeError, ValueError) as exc:
            raise MosesPolicyError("MOSES output function failed") from exc
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "math"
    ):
        function = _SAFE_FUNCTIONS.get(node.func.attr)
        if function is None or node.keywords:
            raise MosesPolicyError("MOSES output calls an unsupported function")
        arguments = [_evaluate_node(argument, names) for argument in node.args]
        try:
            return function(*arguments)
        except (ArithmeticError, OverflowError, TypeError, ValueError) as exc:
            raise MosesPolicyError("MOSES output function failed") from exc
    raise MosesPolicyError(
        f"MOSES output contains unsupported syntax: {type(node).__name__}"
    )


class UpstreamMosesPolicy:
    def __init__(self, program, features=FEATURES):
        if not isinstance(program, str) or not program.strip():
            raise MosesPolicyError("MOSES program must be a non-empty string")
        if tuple(features) != FEATURES:
            raise MosesPolicyError("MOSES policy feature schema is incompatible")
        self.features = FEATURES
        self.program = program
        self.argument_names, self.expression = _extract_expression(program)

    @classmethod
    def from_file(cls, path):
        model_path = Path(path)
        try:
            artifact = json.loads(model_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise MosesPolicyError("MOSES policy artifact is invalid JSON") from exc
        if (
            not isinstance(artifact, dict)
            or isinstance(artifact.get("format_version"), bool)
            or artifact.get("format_version") != POLICY_FORMAT_VERSION
        ):
            raise MosesPolicyError("MOSES policy artifact version is unsupported")
        if artifact.get("engine") != "upstream-opencog-moses":
            raise MosesPolicyError("policy artifact is not an upstream MOSES model")
        if artifact.get("target") != TARGET:
            raise MosesPolicyError("MOSES policy target schema is incompatible")
        if (
            artifact.get("moses_commit") != MOSES_COMMIT
            or artifact.get("cogutil_commit") != COGUTIL_COMMIT
        ):
            raise MosesPolicyError("policy artifact was trained with different source pins")
        features = artifact.get("features")
        if not isinstance(features, list) or any(
            not isinstance(feature, str) for feature in features
        ):
            raise MosesPolicyError("MOSES policy feature schema is invalid")
        return cls(artifact.get("program"), artifact.get("features"))

    def evaluate(self, inputs):
        if not isinstance(inputs, dict) or set(inputs) != set(self.features):
            raise MosesPolicyError("MOSES policy inputs do not match its feature schema")
        names = {}
        values = []
        for feature in self.features:
            value = inputs[feature]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise MosesPolicyError(f"{feature} must be finite")
            values.append(float(value))
            names[feature] = float(value)
        input_values = {**dict(enumerate(values)), **names}
        names["x"] = input_values
        if len(self.argument_names) == 1:
            argument_name = self.argument_names[0]
            if argument_name not in self.features:
                names[argument_name] = input_values
        elif len(self.argument_names) == len(values):
            names.update(zip(self.argument_names, values))
        elif self.argument_names:
            raise MosesPolicyError("MOSES output has an unsupported function signature")
        try:
            result = _evaluate_node(self.expression, names)
        except MosesPolicyError:
            raise
        except (ArithmeticError, OverflowError, TypeError, ValueError) as exc:
            raise MosesPolicyError("MOSES output arithmetic failed") from exc
        if isinstance(result, bool) or not isinstance(result, (int, float)):
            raise MosesPolicyError("MOSES output did not produce a number")
        if not math.isfinite(result):
            raise MosesPolicyError("MOSES output was not finite")
        return float(result)


class UpstreamMosesOptimizer:
    engine_name = "UPSTREAM_MOSES_SIMULATION_POLICY"

    def __init__(self, policy):
        self.policy = policy

    @classmethod
    def from_file(cls, path):
        return cls(UpstreamMosesPolicy.from_file(path))

    def optimize(self, temperature_c, derate_temp_c, max_temp_c, current_limit_a):
        values = (temperature_c, derate_temp_c, max_temp_c, current_limit_a)
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in values
        ):
            raise ValueError("optimizer inputs must be finite")
        if max_temp_c <= 0 or derate_temp_c >= max_temp_c or current_limit_a < 0:
            raise ValueError("invalid maximum temperature or current limit")

        thermal_margin = min(
            1.0,
            max(0.0, (max_temp_c - temperature_c) / max_temp_c),
        )
        derate_fraction = self.policy.evaluate({
            "current_limit_a": current_limit_a,
            "thermal_margin_fraction": thermal_margin,
        })
        if not 0.0 <= derate_fraction <= 1.0:
            raise MosesPolicyError(
                "MOSES output is outside the safe thermal derate range"
            )
        target = current_limit_a * derate_fraction
        predicted = ChargingOptimizer.predicted_temperature(target, temperature_c)
        return OptimizationResult(target, predicted, ())
