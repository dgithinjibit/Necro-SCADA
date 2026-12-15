# Necro-SCADA: The Frankenstein Microgrid & Evolutionary Assembly

> **Turning Africa's e-waste into an autonomous, self-healing energy organism.**

[![Norrsken Fixathon 2026](https://img.shields.io/badge/Norrsken-Fixathon%202026-blueviolet)](https://www.norrsken.org/promptwhatmatters)
[![Challenge](https://img.shields.io/badge/Challenge-01%20Energy-orange)](https://www.norrsken.org/promptwhatmatters)
[![Stack](https://img.shields.io/badge/Stack-Python%20%7C%20MQTT%20%7C%20PLC%20%7C%20SCADA-00C9A7)]()
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

**Nairobi Edition | December 15, 2026 | Hackhouse Africa**

---

## The Blue Ocean

Most teams are building recycling apps. **We're not recycling — we're deploying.**

Every year, Africa receives millions of tons of e-waste. The "Red Ocean" response is to burn it for copper or ship it to landfills. Our **Blue Ocean** approach treats degraded e-waste batteries not as trash, but as a **decentralized, programmable energy asset class** — a "Frankenstein microgrid" of mismatched, second-life hardware that an evolutionary AI can safely orchestrate into a unified power system.

---

## The Problem

Degraded e-waste batteries (from laptops, EVs, solar setups) have **non-linear, unpredictable degradation profiles**. Standard Battery Management Systems (BMS) use rigid, deterministic thresholds that either:

- Prematurely declare the battery "dead" (wasting 20-40% of remaining capacity)
- Push it into thermal runaway (safety hazard)

**Africa doesn't need more rigid software. It needs adaptive intelligence that respects physical safety.**

---

## The Solution: Necro-SCADA

**Necro-SCADA** is a cyber-physical system prototype. The current demo implements:

- A policy trained offline by upstream OpenCog MOSES on synthetic battery/thermal-limit data, with an independent runtime safety gate
- Python MQTT battery and solar edge adapters
- A simulated Soft-PLC and SCADA HMI with software clamps, ramps, and a heartbeat watchdog

Python 3.12 is required for the Hyperon 0.2.10 MeTTa safety-policy cross-check. The candidate policy is proposal-only; the Python checks and simulated PLC remain authoritative. This prototype is not a validated physical safety system.

---

## Architecture

```
MQTT broker (Mosquitto)
  ├─ Soft-PLC telemetry ─ Python MQTT/Modbus bridge ─┐
  ├─ Battery/solar edge adapters ────────────────────┼─ MOSES engine
  └─ Optional BMS gateway adapter ───────────────────┘     │
                                                           ├─ MQTT setpoint
                                                           │    └─ Python bridge
                                                           │         └─ Soft-PLC
                                                           └─ MQTT decision ─ FastAPI HMI
```

The default path is a single simulated battery and a Python Soft-PLC. The optional
BMS adapter consumes telemetry from an external, read-only gateway; no hardware
driver or physical battery control is included.

---

## Tech Stack

| Component | Technology | Current role |
|-----------|------------|--------------|
| Policy | Upstream MOSES model, evaluated by Python | Produces a simulation-trained current proposal; Python safety checks remain authoritative |
| Policy cross-check | MeTTa via Hyperon 0.2.10 | Checks SAFE/DERATE/CRITICAL state; disagreement fails closed |
| Telemetry | Python MQTT battery and solar adapters | Normalizes simulated data and applies solar-surplus limits |
| Control | Python MQTT/Modbus bridge and simulated Soft-PLC | Applies setpoints, clamps current, ramps targets, and trips on simulated over-temperature or stale commands |
| HMI | FastAPI | Displays PLC telemetry and optimizer decision; exposes constrained demo controls |
| Broker | Mosquitto via Docker Compose | Local MQTT transport |
| Optional input | Python BMS gateway adapter | Validates externally published read-only telemetry; not a physical BMS driver |
| Training and tests | Docker and Python `unittest` | Rebuilds the offline candidate and validates the demo |

---

### Project Scope: Stage 1 vs Stage 2

**Current state (simulation demo):**
The repository includes a simulated Modbus Soft-PLC, MQTT bridge, basic SCADA page, and an upstream OpenCog MOSES candidate trained from generated simulation data. The committed policy artifact is reproducibly regenerated with `python -m brain.moses_training`; that command builds pinned upstream source in Docker, trains a continuous-valued regression model, and accepts it only after held-out accuracy and simulated current/thermal checks pass. Runtime evaluates the exported numeric expression without Python `eval`, then applies independent safety checks. The HMI reports the optimizer engine, proposal, and approved current; the PLC's effective target remains separately visible. This is a simplified simulation, not a validated safety system or electrochemical battery model.

An optional read-only BMS MQTT adapter accepts data from a separately implemented, vendor-supported gateway. It does not open a CAN/Modbus/serial connection itself and does not issue BMS commands. The simulator remains the default telemetry source; BMS telemetry uses separate MQTT topics and must be explicitly selected.

**Next validation steps:**
- Validate the simulator against measured data from a specific battery chemistry and pack design.
- Test the read-only gateway contract with a vendor-supported BMS gateway.
- Complete an independently reviewed safety case before considering any physical control.

## Design challenges and current safeguards

Merging evolutionary AI with industrial PLC control is notoriously hard. Here's how we addressed each challenge:

### 1. The "Ground Truth" Problem
**Challenge:** Degraded e-waste has hidden, non-linear failure modes. Optimizing blindly can cause thermal runaway.
**Current limitation:** MOSES learns only from generated synthetic examples using a simplified thermal estimate; it does not learn from real battery data, include a validated electrochemical digital twin, or authorize real-battery operation.

### 2. IT/OT Latency & State Synchronization
**Challenge:** AI thinks in seconds; PLCs think in milliseconds. Sudden setpoint changes cause electrical shock.
**Demo behavior:** The simulated PLC ramps the target; physical timing and hardware behavior have not been validated.

### 3. Protocol Translation
**Challenge:** Edge devices publish MQTT telemetry and setpoints; the simulated PLC uses Modbus TCP.
**Demo behavior:** A lightweight Python bridge translates the demo topics and register map. Production reliability and hardware integration still need validation.

### 4. The "Black Box" Safety Violation
**Challenge:** Evolutionary algorithms can mutate into dangerous programs. PLCs will blindly execute them.
**Current demo behavior:** The simulated PLC clamps current requests and trips on simulated over-temperature or stale commands. These software checks are not independent physical interlocks; do not connect this demo to real batteries.

---

## How to Run (local simulation demo)

### Quick Start (simulation demo)
```bash
# Use the pinned Python version required by the Hyperon 0.2.10 dependency
python3.12 -m venv necro-env
source necro-env/bin/activate

# Install the Python demo dependencies, including Hyperon/MeTTa
pip install -r requirements.txt

# Starts Mosquitto, the Python demo services, and checks startup readiness
python -m run_all
```

`run_all` checks Python 3.12 and installed packages, starts the Mosquitto
container, waits for the broker and Soft-PLC ports, and verifies the dashboard
and simulated telemetry path before reporting success. Docker Engine with the
Compose plugin must be running. Stop the demo with Ctrl+C; the launcher stops
the broker only if it started it. The dashboard is available at
`http://localhost:8000`. The demo expects one battery, `battery_001`, by default.
To provide solar readings from a sensor gateway:
```python
import json
from paho.mqtt.publish import single

single(
    "necro-grid/solar/solar_001/input",
    json.dumps({"pv_power_w": 900, "site_load_w": 300,
                "battery_voltage_v": 48, "max_charge_current_a": 20}),
    hostname="localhost",
)
```
The solar agent converts surplus power into a current ceiling; it does not generate synthetic sensor readings. Run the focused checks with `python -m unittest discover -s tests`.

### Upstream MOSES simulation policy

The runtime policy in `models/upstream_moses_policy.json` is trained from generated `current_limit_a` and `thermal_margin_fraction` examples to estimate a thermal derate fraction. Runtime multiplies that fraction by the available current limit; the fraction must remain between 0 and 1. No physical battery data is used. MOSES minimizes continuous-target mean-square error; a deterministic holdout set is checked for proposal-current RMSE at most 0.1 A and simulated thermal limits. Failed training does not replace the existing model. The runtime AST evaluator accepts only a restricted numeric expression; it never executes generated source as Python.

To rebuild and retrain the candidate, use Python 3.12.3 and Docker:

```bash
python -m brain.moses_training
```

The build pins MOSES commit `f88ccd3279f3dd853e8c23103be5376a0e7eafc1` and CogUtil commit `ad20fb4a80bb5bfdf6421938fdba3b9fd1523bb3`. CogUtil is pinned before removal of `opencog/util/tree.h`, which this MOSES revision requires. Both upstream projects are dual-licensed under Apache-2.0 and AGPL-3.0; review the applicable obligations before redistributing a built image. Training output is proposal-only; current and thermal bounds, telemetry-quality checks, and the simulated PLC remain authoritative. A missing or invalid policy artifact prevents the optimizer from starting rather than silently switching algorithms.

Set `NECRO_MOSES_MODEL` to load a different validated policy artifact. The default is `models/upstream_moses_policy.json`.

### Optional read-only BMS telemetry path

A gateway that already reads the BMS over its documented, read-only interface can publish JSON to:

```text
necro-grid/sources/bms/<battery_id>/raw
```

The adapter validates the pack identity, chemistry, configured required sensor IDs, values, units, timestamps, quality, and fault codes. A gateway sample has this shape:

```json
{
  "battery_id": "pack_01",
  "chemistry": "LFP",
  "source_id": "gateway_01",
  "timestamp": 1797248430.77,
  "max_current_a": 8.0,
  "critical_temp_c": 60.0,
  "actual_current_a": 2.0,
  "overtemp_alarm": false,
  "comm_lost": false,
  "temperature_sensors": [
    {
      "sensor_id": "temp_a",
      "temperature_c": 31.2,
      "unit": "C",
      "quality": "GOOD",
      "fault_codes": [],
      "timestamp": 1797248430.77
    },
    {
      "sensor_id": "temp_b",
      "temperature_c": 32.4,
      "unit": "C",
      "quality": "GOOD",
      "fault_codes": [],
      "timestamp": 1797248430.77
    }
  ]
}
```

Before starting the stack, configure the pack values from the BMS documentation and enable the adapter:

```bash
export NECRO_BMS_ADAPTER_ENABLED=1
export NECRO_TELEMETRY_SOURCE=bms
export NECRO_BATTERY_ID=pack_01
export NECRO_BATTERY_CHEMISTRY=LFP
export NECRO_BATTERY_MAX_CURRENT_A=8
export NECRO_BMS_CRITICAL_TEMP_C=60
export NECRO_BMS_REQUIRED_SENSOR_IDS=temp_a,temp_b
python -m run_all
```

MOSES keeps temperature, limits, telemetry freshness/quality, and decisions separately for each `battery_id`. Set `NECRO_BATTERY_ID` consistently for the battery agent/BMS adapter, dashboard, and Python MQTT-to-Modbus bridge (default `battery_001`): the dashboard shows that pack, and the bridge ignores setpoints addressed to other packs. This prevents one pack's state or command from being applied to the configured PLC. The demo still configures only one simulated PLC; this does not provide multi-PLC routing.

The adapter publishes validated data to `necro-grid/sources/bms/<battery_id>/telemetry`; the battery agent then publishes the selected source to `necro-grid/agents/battery/<battery_id>/telemetry`. The simulator continues to run and its bridge remains on `necro-grid/telemetry`, so the two sources are not merged. `NECRO_TELEMETRY_SOURCE` defaults to `sim`.

Each sensor has a `quality` of `GOOD`, `UNCERTAIN`, `BAD`, `NOT_AVAILABLE`, or `STALE`, plus zero or more `fault_codes`. Overall `data_quality` is `GOOD`, `DEGRADED`, `BAD`, or `STALE`; it includes missing required sensors, invalid units or values, reported faults, and sample freshness. The hottest valid sensor is used as the temperature summary. The optimizer accepts only `GOOD` telemetry; all other states produce a zero-current safe hold and are displayed with sensor diagnostics on the dashboard. Telemetry older than 10 seconds is stale.

This is a gateway contract and testable adapter, not a physical BMS driver. A hardware gateway must be implemented and validated for the exact BMS model and protocol. The existing MQTT-to-Modbus bridge writes optimizer setpoints only to the **simulated PLC**; do not connect this demo to battery charging hardware.

---

## Project Structure

```
necro-scada/
├── README.md
├── LICENSE
├── docker-compose.yml                # Local MQTT broker for the demo
├── run_all.py                         # Starts and verifies all demo services
├── docker/
│   └── moses/
│       └── Dockerfile                # Pinned upstream MOSES build image
├── plc/
│   └── soft_plc.py                   # Modbus TCP software simulator
├── middleware/
│   └── bridge.py                     # Python MQTT/Modbus demo bridge
├── brain/
│   ├── moses_engine.py               # MQTT-connected optimizer and safety gates
│   ├── moses_training.py              # Generate simulation data and train upstream MOSES
│   ├── upstream_moses.py              # Restricted candidate evaluator and optimizer
│   └── charging_optimizer.py         # Shared result type and thermal estimate
├── models/
│   └── upstream_moses_policy.json    # Validated simulation-trained candidate
├── agents/
│   ├── battery_agent.py              # Selects and normalizes battery telemetry
│   ├── bms_adapter.py                # Read-only gateway telemetry and sensor quality
│   └── solar_agent.py                # Solar surplus adapter
├── demo/
│   ├── dashboard.py                  # FastAPI HMI
│   └── ai_status.py                  # Validated optimizer status for the HMI
├── tests/
│   └──                               # Focused optimizer, agent, and control tests
└── docs/
    └── architecture.md               # Runnable Python demo architecture
```

---

## The Pitch (2 Minutes)

> "In Nairobi, thousands of dollars of energy potential is rotting in e-waste dumps because degraded batteries are too unpredictable for standard, rigid Battery Management Systems.
>
> We built **Necro-SCADA**. We don't just recycle e-waste; we give second-life battery simulations an adaptive control layer.
>
> The dashboard shows telemetry and optimizer decisions. A Python Soft-PLC simulation enforces software current limits, ramps, and over-temperature trips.
>
> The optimizer uses an **upstream OpenCog MOSES** program learned offline from generated simulation examples. It estimates a thermal derate fraction, which runtime applies to the available current limit. Independent Python checks and the simulated PLC constrain that proposal; the demo does not use a physical battery, a validated digital twin, or a uAgent connection.
>
> This is a simulation prototype for exploring the learning/control boundary, not a production battery controller."

---

## Roadmap (Post-Fixathon)

- [ ] Deploy on Raspberry Pi + real e-waste battery bank
- [ ] Validate simulated limits against measured data for one target battery design
- [ ] Complete an independently reviewed safety case before any field deployment
- [ ] Partner with Nairobi's Computer Park e-waste recyclers
- [ ] Open-source the Battery Digital Twin library

---

## Team

Built during the **Norrsken Fixathon Nairobi 2026** by a team of problem engineers bridging AGI, industrial automation, and African energy resilience.

---

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.

---

**"The greatest rewards come from solving the greatest challenges."**
— Norrsken Fixathon

*Prompt what matters. Build what lasts.*
