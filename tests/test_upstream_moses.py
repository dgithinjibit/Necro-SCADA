import csv
import tempfile
import unittest
from pathlib import Path

from brain.upstream_moses import (
    FEATURES,
    MosesPolicyError,
    UpstreamMosesOptimizer,
    UpstreamMosesPolicy,
    load_simulation_rows,
    write_simulation_datasets,
)


class UpstreamMosesTests(unittest.TestCase):
    def test_simulation_data_has_deterministic_train_and_holdout_rows(self):
        with (
            tempfile.TemporaryDirectory() as first_dir,
            tempfile.TemporaryDirectory() as second_dir,
        ):
            first_train, first_holdout = write_simulation_datasets(first_dir)
            second_train, second_holdout = write_simulation_datasets(second_dir)

            self.assertEqual(first_train.read_bytes(), second_train.read_bytes())
            self.assertEqual(first_holdout.read_bytes(), second_holdout.read_bytes())
            self.assertGreater(len(load_simulation_rows(first_train)), 300)
            self.assertGreater(len(load_simulation_rows(first_holdout)), 50)

            with first_train.open(newline="", encoding="utf-8") as source:
                row = next(csv.DictReader(source))
            self.assertEqual(tuple(row), (*FEATURES, "thermal_derate_fraction"))
            self.assertAlmostEqual(
                float(row["thermal_derate_fraction"]),
                float(row["thermal_margin_fraction"]),
            )

    def test_policy_evaluates_only_the_exported_numeric_program(self):
        policy = UpstreamMosesPolicy(
            "def moses_policy(x):\n    return x[0] * x[1]\n"
        )

        proposal = policy.evaluate({
            "current_limit_a": 8.0,
            "thermal_margin_fraction": 0.25,
        })

        self.assertEqual(proposal, 2.0)
        unsafe_policy = UpstreamMosesPolicy(
            "def moses_policy(x):\n"
            "    return __import__('os').system('true')\n"
        )
        with self.assertRaisesRegex(MosesPolicyError, "unsupported syntax"):
            unsafe_policy.evaluate({
                "current_limit_a": 8.0,
                "thermal_margin_fraction": 0.25,
            })

    def test_policy_selects_moses_program_and_safe_export_functions(self):
        policy = UpstreamMosesPolicy(
            "def l0(i): return 0 < i\n"
            "def pdiv(a, b): return a / (b + 0.000001)\n"
            "def moses_eval(i): return adds(1, pdiv(muls(i[0], i[1]), 2))\n"
        )

        proposal = policy.evaluate({
            "current_limit_a": 8.0,
            "thermal_margin_fraction": 0.25,
        })

        self.assertAlmostEqual(proposal, 1.9999995)

    def test_optimizer_derives_a_bounded_simulation_proposal(self):
        optimizer = UpstreamMosesOptimizer(
            UpstreamMosesPolicy(
                "def moses_policy(x):\n    return x[1]\n"
            )
        )

        result = optimizer.optimize(
            temperature_c=25.0,
            derate_temp_c=45.0,
            max_temp_c=50.0,
            current_limit_a=8.0,
        )
        self.assertEqual(result.target_current_a, 4.0)
        self.assertLess(result.predicted_temperature_c, 50.0)
        self.assertEqual(optimizer.engine_name, "UPSTREAM_MOSES_SIMULATION_POLICY")

        unsafe_optimizer = UpstreamMosesOptimizer(
            UpstreamMosesPolicy(
                "def moses_policy(x):\n    return 2.0\n"
            )
        )
        with self.assertRaisesRegex(MosesPolicyError, "safe thermal derate range"):
            unsafe_optimizer.optimize(
                temperature_c=25.0,
                derate_temp_c=45.0,
                max_temp_c=50.0,
                current_limit_a=8.0,
            )

    def test_committed_policy_artifact_loads_and_scales_the_derate_fraction(self):
        model_path = (
            Path(__file__).resolve().parents[1]
            / "models"
            / "upstream_moses_policy.json"
        )
        optimizer = UpstreamMosesOptimizer.from_file(model_path)

        result = optimizer.optimize(
            temperature_c=25.0,
            derate_temp_c=45.0,
            max_temp_c=50.0,
            current_limit_a=8.0,
        )

        self.assertEqual(result.target_current_a, 4.0)


if __name__ == "__main__":
    unittest.main()
