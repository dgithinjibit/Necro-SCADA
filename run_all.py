"""Start and verify the Python-only Necro-SCADA simulation demo."""
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


ROOT_DIR = Path(__file__).resolve().parent
STARTUP_TIMEOUT_SECONDS = 30
REQUIRED_MODULES = (
    ("fastapi", "fastapi"),
    ("hyperon", "hyperon"),
    ("paho.mqtt.client", "paho-mqtt"),
    ("pymodbus.client", "pymodbus"),
    ("uvicorn", "uvicorn"),
)


def check_python_dependencies():
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError(
            "Python 3.12 is required for the pinned Hyperon dependency; "
            f"found {sys.version.split()[0]}"
        )

    missing = []
    for module_name, package_name in REQUIRED_MODULES:
        try:
            available = importlib.util.find_spec(module_name) is not None
        except ModuleNotFoundError:
            available = False
        if not available:
            missing.append(package_name)

    if missing:
        packages = ", ".join(sorted(set(missing)))
        raise RuntimeError(
            f"Missing Python dependencies: {packages}. "
            "Install them with: python -m pip install -r requirements.txt"
        )


def build_services(environ=None):
    env = os.environ if environ is None else environ
    python = sys.executable
    services = [
        ("Soft-PLC", [python, "plc/soft_plc.py"]),
        ("Python MQTT/Modbus Bridge", [python, "middleware/bridge.py"]),
    ]

    bms_adapter_enabled = env.get(
        "NECRO_BMS_ADAPTER_ENABLED", ""
    ).lower() in {"1", "true", "yes"}
    telemetry_source = env.get("NECRO_TELEMETRY_SOURCE", "sim").lower()
    if telemetry_source not in {"sim", "bms"}:
        raise RuntimeError("NECRO_TELEMETRY_SOURCE must be 'sim' or 'bms'")
    if telemetry_source == "bms" and not bms_adapter_enabled:
        raise RuntimeError(
            "BMS telemetry requires NECRO_BMS_ADAPTER_ENABLED=1"
        )
    if bms_adapter_enabled:
        services.append(
            ("BMS Telemetry Adapter", [python, "-m", "agents.bms_adapter"])
        )

    services.extend([
        ("Battery Agent", [python, "-m", "agents.battery_agent"]),
        ("Solar Agent", [python, "-m", "agents.solar_agent"]),
        ("MOSES Engine", [python, "-m", "brain.moses_engine"]),
        ("SCADA Dashboard", [python, "-m", "demo.dashboard"]),
    ])
    return services


def ensure_broker():
    if shutil.which("docker") is None:
        raise RuntimeError(
            "Docker is required to start the local MQTT broker. "
            "Install Docker with the Compose plugin, then retry."
        )

    status = subprocess.run(
        [
            "docker", "compose", "ps", "--status", "running", "--quiet",
            "mosquitto",
        ],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if status.returncode != 0:
        raise RuntimeError(
            "Unable to inspect the MQTT broker with Docker Compose: "
            f"{status.stderr.strip() or status.stdout.strip()}"
        )
    started_here = not bool(status.stdout.strip())

    result = subprocess.run(
        ["docker", "compose", "up", "-d", "mosquitto"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "Unable to start the MQTT broker with Docker Compose: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return started_here


def ensure_processes_running(processes):
    for name, process in processes:
        return_code = process.poll()
        if return_code is not None:
            raise RuntimeError(
                f"{name} exited during startup with code {return_code}"
            )


def wait_for_tcp_port(
    host,
    port,
    label,
    processes,
    timeout=STARTUP_TIMEOUT_SECONDS,
):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ensure_processes_running(processes)
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.25)
    raise RuntimeError(
        f"{label} did not become reachable at {host}:{port} "
        f"within {timeout} seconds"
    )


def dashboard_health_ready(payload, require_ai_decision):
    required_fields = {"ai", "eff", "actual", "temp", "ai_decision"}
    if not isinstance(payload, dict) or not required_fields.issubset(payload):
        return False
    if not require_ai_decision:
        return True

    ai_status = payload.get("ai_decision")
    if not isinstance(ai_status, dict):
        return False
    return (
        ai_status.get("mode") in {"ACTIVE", "DERATE", "SAFE_HOLD", "PAUSED"}
        and isinstance(ai_status.get("decision"), dict)
    )


def wait_for_dashboard(processes, require_ai_decision):
    deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
    last_error = "dashboard has not responded"
    while time.monotonic() < deadline:
        ensure_processes_running(processes)
        try:
            with urlopen("http://127.0.0.1:8000/api/data", timeout=1) as response:
                payload = json.loads(response.read())
            if dashboard_health_ready(payload, require_ai_decision):
                return
            last_error = "dashboard is responding, but the AI decision is not ready"
        except (OSError, URLError, json.JSONDecodeError) as exc:
            last_error = str(exc)
        time.sleep(0.25)
    raise RuntimeError(
        f"Dashboard readiness check failed after {STARTUP_TIMEOUT_SECONDS} "
        f"seconds: {last_error}"
    )


def stop_services(processes):
    for _, process in reversed(processes):
        if process.poll() is None:
            process.terminate()
    for _, process in reversed(processes):
        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def stop_broker():
    result = subprocess.run(
        ["docker", "compose", "stop", "mosquitto"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print(
            "Warning: unable to stop the MQTT broker: "
            f"{result.stderr.strip() or result.stdout.strip()}",
            file=sys.stderr,
        )


def main():
    processes = []
    broker_started_here = False
    try:
        check_python_dependencies()
        services = build_services()

        print("Starting the local MQTT broker...")
        broker_started_here = ensure_broker()
        wait_for_tcp_port("127.0.0.1", 1883, "MQTT broker", processes)

        print("Starting the Python-only Necro-SCADA demo...")
        for name, command in services:
            print(f"Starting {name}...")
            process = subprocess.Popen(
                command,
                cwd=ROOT_DIR,
                start_new_session=True,
            )
            processes.append((name, process))
            if name == "Soft-PLC":
                wait_for_tcp_port("127.0.0.1", 5020, "Soft-PLC", processes)
            else:
                ensure_processes_running(processes)

        require_ai_decision = (
            os.getenv("NECRO_TELEMETRY_SOURCE", "sim").lower() != "bms"
        )
        print("Verifying dashboard and telemetry readiness...")
        wait_for_dashboard(processes, require_ai_decision)
        print("\nAll demo services are ready. Dashboard: http://localhost:8000")
        print("Press Ctrl+C to shut down the demo.\n")

        while True:
            time.sleep(1)
            ensure_processes_running(processes)
    except KeyboardInterrupt:
        print("\nShutting down Necro-SCADA...")
    except RuntimeError as exc:
        print(f"Unable to start Necro-SCADA: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    finally:
        stop_services(processes)
        if broker_started_here:
            stop_broker()


if __name__ == "__main__":
    main()