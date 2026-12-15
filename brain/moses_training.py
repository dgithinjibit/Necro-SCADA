"""Train and validate a simulation-only charging proposal with OpenCog MOSES."""
import argparse
import json
import math
import os
import subprocess
from pathlib import Path

from brain.charging_optimizer import ChargingOptimizer
from brain.upstream_moses import (
    COGUTIL_COMMIT,
    FEATURES,
    MOSES_COMMIT,
    POLICY_FORMAT_VERSION,
    TARGET,
    UpstreamMosesPolicy,
    load_simulation_rows,
    write_simulation_datasets,
)

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "docker" / "moses" / "Dockerfile"
IMAGE = f"necro-upstream-moses:{MOSES_COMMIT[:7]}"


def _ensure_docker_image():
    try:
        inspected = subprocess.run(
            ["docker", "image", "inspect", IMAGE],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "Docker is required to build upstream MOSES; pass --moses-executable "
            "to use a local installation"
        ) from exc
    if inspected.returncode != 0:
        subprocess.run(
            ["docker", "build", "--file", str(DOCKERFILE), "--tag", IMAGE, str(ROOT)],
            check=True,
        )


def _training_arguments(training_path, candidate_path):
    return [
        "-H", "it",
        "-i", str(training_path),
        "-u", TARGET,
        "-r", "7",
        "-m", "10000",
        "-C1",
        "-c", "1",
        "-S0",
        "-W1",
        "--output-format=python",
        "-o", str(candidate_path),
    ]


def _run_moses(training_path, candidate_path, *, executable=None):
    arguments = _training_arguments(training_path, candidate_path)
    if executable:
        command = [str(executable), *arguments]
    else:
        _ensure_docker_image()
        command = [
            "docker",
            "run",
            "--rm",
            "--volume",
            f"{training_path.parent.resolve()}:/workspace",
            IMAGE,
            *_training_arguments("/workspace/train.csv", "/workspace/candidate.py"),
        ]
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"upstream MOSES training failed: {detail[-4000:]}")
    return completed.stdout, completed.stderr


def _validate_candidate(policy, holdout_path):
    rows = load_simulation_rows(holdout_path)
    squared_errors = []
    for row in rows:
        derate_fraction = policy.evaluate({
            feature: row[feature]
            for feature in FEATURES
        })
        if not 0.0 <= derate_fraction <= 1.0:
            raise ValueError("MOSES candidate exceeds the safe derate range")
        proposal = row["current_limit_a"] * derate_fraction
        temperature_c = 50.0 * (1.0 - row["thermal_margin_fraction"])
        predicted_temperature = ChargingOptimizer.predicted_temperature(
            proposal, temperature_c
        )
        if (
            not math.isfinite(predicted_temperature)
            or (proposal > 0 and predicted_temperature >= 50.0)
        ):
            raise ValueError("MOSES candidate violates the simulated thermal limit")
        expected_current = row["current_limit_a"] * row[TARGET]
        error = proposal - expected_current
        squared_errors.append(error * error)
    rmse = math.sqrt(sum(squared_errors) / len(squared_errors))
    if rmse > 0.1:
        raise ValueError(
            f"MOSES held-out RMSE {rmse:.4f} A exceeds the 0.1 A acceptance limit"
        )
    return {"rmse_a": rmse, "sample_count": len(rows)}


def train_policy(*, output_path, work_dir, executable=None, max_current_a=10.0):
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    train_path, holdout_path = write_simulation_datasets(
        work_dir, max_current_a=max_current_a
    )
    candidate_path = work_dir / "candidate.py"
    candidate_path.unlink(missing_ok=True)
    stdout, stderr = _run_moses(
        train_path,
        candidate_path,
        executable=executable,
    )
    if not candidate_path.is_file():
        raise RuntimeError(
            "upstream MOSES completed without writing its Python candidate; "
            f"stdout={stdout[-1000:]!r}, stderr={stderr[-1000:]!r}"
        )
    program = candidate_path.read_text(encoding="utf-8").strip()
    policy = UpstreamMosesPolicy(program)
    validation = _validate_candidate(policy, holdout_path)
    artifact = {
        "format_version": POLICY_FORMAT_VERSION,
        "engine": "upstream-opencog-moses",
        "moses_commit": MOSES_COMMIT,
        "cogutil_commit": COGUTIL_COMMIT,
        "features": list(FEATURES),
        "target": TARGET,
        "objective": (
            "Minimize mean squared proposal-current error by fitting the synthetic "
            "thermal derate fraction."
        ),
        "program": program,
        "validation": validation,
    }

    destination = Path(output_path).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination.with_suffix(destination.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(artifact, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(destination)
    return artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "models" / "upstream_moses_policy.json",
        help="destination for the validated simulation policy",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=ROOT / ".moses" / "simulation",
        help="directory for generated training and holdout tables",
    )
    parser.add_argument(
        "--moses-executable",
        default=os.getenv("MOSES_EXECUTABLE"),
        help="local upstream moses executable; defaults to the pinned Docker image",
    )
    args = parser.parse_args()
    artifact = train_policy(
        output_path=args.output,
        work_dir=args.work_dir,
        executable=args.moses_executable,
    )
    print(
        f"Validated upstream MOSES policy: {args.output} "
        f"(held-out RMSE {artifact['validation']['rmse_a']:.4f} A)"
    )


if __name__ == "__main__":
    main()
