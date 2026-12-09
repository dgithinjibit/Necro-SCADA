# Necro-SCADA: The Frankenstein Microgrid & Evolutionary Assembly

> **Turning Africa's e-waste into an autonomous, self-healing energy organism.**

[![Norrsken Fixathon 2026](https://img.shields.io/badge/Norrsken-Fixathon%202026-blueviolet)](https://www.norrsken.org/promptwhatmatters)
[![Challenge](https://img.shields.io/badge/Challenge-01%20Energy-orange)](https://www.norrsken.org/promptwhatmatters)
[![Stack](https://img.shields.io/badge/Stack-OpenCog%20%7C%20uAgents%20%7C%20PLC%20%7C%20SCADA-00C9A7)]()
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

**Necro-SCADA** is a cyber-physical system that merges:

- **OpenCog MOSES (Classic) + Hyperon DAS/MeTTa** — an evolutionary algorithm that continuously mutates charging profiles, grounded in a symbolic knowledge graph
- **Fetch.ai uAgents** — decentralized edge agents representing each e-waste component
- **Industrial PLC + SCADA** — deterministic Ladder Logic that enforces hard physical safety

The AI evolves the *strategy*. The PLC enforces the *safety*. The SCADA visualizes the *truth*.

---

## Architecture

```
+-------------------------------------------------------------+
|                    THE BRAIN (AGI Layer)                    |
|                                                             |
|  +--------------+    +--------------+    +--------------+   |
|  |  OpenCog     |    |   MOSES      |    |  AtomSpace   |   |
|  |  PLN         |<-->|  Evolution   |<-->|  Distributed |   |
|  |  (Reasoning) |    |  (Optimizer) |    |  AtomSpace   |   |
|  +------+-------+    +------+-------+    +--------------+   |
|         |                   |                                |
+---------+-------------------+--------------------------------+
          |                   |
          v                   v
+-------------------------------------------------------------+
|                 THE NERVOUS SYSTEM (Edge)                   |
|                                                             |
|  +--------------+    +--------------+    +--------------+   |
|  |  uAgent #1   |    |  uAgent #2   |    |  uAgent #N   |   |
|  |  (Laptop     |    |  (EV Battery)|    |  (Solar      |   |
|  |   Battery)   |    |              |    |   Controller)|   |
|  +------+-------+    +------+-------+    +------+-------+   |
|         |                   |                   |           |
|         +-------------------+-------------------+           |
|                             | MQTT                          |
+-----------------------------+-------------------------------+
                              |
                              v
+-------------------------------------------------------------+
|              THE MUSCLE (Industrial OT Layer)               |
|                                                             |
|  +------------------------------------------------------+   |
|  |              Middleware Bridge (Python)               |   |
|  |        MQTT <--------------> Modbus TCP / OPC-UA      |   |
|  +------------------------------------------------------+   |
|                             |                               |
|                             v                               |
|  +------------------------------------------------------+   |
|  |           Soft-PLC (OpenPLC / CODESYS)               |   |
|  |   +----------------+  +----------------+              |   |
|  |   | Ladder Logic:  |  | Ladder Logic:  |              |   |
|  |   | Safety Limits  |  | Ramp Functions |              |   |
|  |   | Thermal Derate |  | Contactor Ctrl |              |   |
|  |   +----------------+  +----------------+              |   |
|  +------------------------------------------------------+   |
|                             |                               |
|                             v                               |
|  +------------------------------------------------------+   |
|  |              SCADA HMI (Node-RED / OpenPLC)           |   |
|  |   Real-time graphs * Alarms * Operator overrides      |   |
|  +------------------------------------------------------+   |
+-------------------------------------------------------------+
```

---

## Tech Stack

| Layer | Technology | Role |
|-------|-----------|------|
| **AGI Brain** | OpenCog Classic [MOSES](https://github.com/opencog/moses) + OpenCog Hyperon (DAS + MeTTa) | Evolutionary optimization of charging profiles; MeTTa port of PLN rules planned |
| **Symbolic Language** | [MeTTa](https://singularitynet.io/research/opencog-hyperon/) (`hyperon` Python bindings) | Introspective symbolic representation of safety rules and evolved strategies |
| **Knowledge Store** | Distributed AtomSpace (DAS) | Hypergraph knowledge base for battery states, degradation models, and PLN truth values |
| **Edge Agents** | [Fetch.ai uAgents](https://fetch.ai/) | Decentralized representation of each e-waste component |
| **Industrial Control** | [OpenPLC](https://openplc.com/) / CODESYS | Deterministic Ladder Logic + hardware safety interlocks |
| **Visualization** | Node-RED / OpenPLC HMI | Real-time SCADA dashboard |
| **Telemetry** | Grafana + InfluxDB | Time-series history for operator dashboards and MOSES fitness evaluation |
| **Middleware** | Python (`pymodbus`, `paho-mqtt`) | IT/OT protocol bridge (`diagslave` Modbus simulator for hardware-free testing) |
| **Simulation** | Python Digital Twin on [PyBaMM](https://www.pybamm.org/) | Electrochemically-grounded simulation of degraded battery behaviors |
| **Hardware** | Raspberry Pi 5 + INA226 sensors + JK/Daly BMS (serial) | Real instrumentation of the e-waste battery bank |
| **DevOps** | Docker Compose, pytest, GitHub Actions CI | One-command demo, reproducible tests, continuous integration |

---

### Project Scope: Stage 1 vs Stage 2

**Stage 1 (Fixathon Deliverable - Validated Simulation):**  
This build is a fully functional Software-in-the-Loop (SIL) control system. It proves that an evolutionary AI can dynamically optimize charging policies, while a deterministic Soft-PLC enforces hard safety clamps and ramps. All telemetry, optimization, and SCADA visualization are simulated but architecturally identical to a physical deployment.

**Stage 2 (Post-Hackathon Field Validation):**  
- Integration with physical second-life e-waste battery banks and real BMS hardware.
- Deployment of Fetch.ai uAgents on edge devices (Raspberry Pi) for decentralized mesh networking.
- Full symbolic reasoning integration using OpenCog Hyperon's native MeTTa language.

## The 4 Technical Challenges We Solved

Merging evolutionary AI with industrial PLC control is notoriously hard. Here's how we addressed each challenge:

### 1. The "Ground Truth" Problem
**Challenge:** Degraded e-waste has hidden, non-linear failure modes. Optimizing blindly can cause thermal runaway.
**Solution:** A Python **Battery Digital Twin** built on [PyBaMM](https://www.pybamm.org/), with hidden degradation curves. MOSES evolves strategies against the simulation first, only deploying validated setpoints to the physical PLC.

### 2. IT/OT Latency & State Synchronization
**Challenge:** AI thinks in seconds; PLCs think in milliseconds. Sudden setpoint changes cause electrical shock.
**Solution:** A **Rate Limiter / Ramp Function** in Ladder Logic. The AI provides the *strategic goal*; the PLC handles the *tactical, smooth execution*.

### 3. Protocol Translation
**Challenge:** uAgents speak MQTT/HTTP; PLCs speak Modbus/OPC-UA.
**Solution:** A lightweight **Python Middleware Bridge** using `paho-mqtt` and `pymodbus` to translate between worlds reliably.

### 4. The "Black Box" Safety Violation
**Challenge:** Evolutionary algorithms can mutate into dangerous programs. PLCs will blindly execute them.
**Solution:** **Defense in Depth.** Hard-coded Ladder Logic interlocks (`IF setpoint > MAX THEN clamp`) + OpenCog PLN secondary validation. The AI *never* overrides physical safety.

---

## How to Run (Hardware-in-the-Loop Demo)

### Quick Start (Docker Compose)
```bash
# Spins up MQTT broker, middleware bridge, MOSES loop, and Grafana
docker compose up
# Grafana dashboard: http://localhost:3000
```

### Prerequisites
```bash
# Install Python dependencies
pip install pymodbus paho-mqtt fetchai-uagents

# Install Mosquitto MQTT broker
# Ubuntu: sudo apt install mosquitto mosquitto-clients
# macOS: brew install mosquitto

# Download OpenPLC from https://openplc.com/download
```

### Step 1: Start the Soft-PLC
1. Open OpenPLC Editor
2. Load `plc/necro_scada_controller.plc`
3. Build and run the PLC runtime

### Step 2: Start the Middleware Bridge
```bash
python middleware/mqtt_modbus_bridge.py
```

### Step 3: Start the MOSES Evolutionary Loop
```bash
python brain/moses_evolutionary_loop.py
```

### Step 4: Open the SCADA Dashboard
Navigate to `http://localhost:8080` (OpenPLC HMI) or your Node-RED dashboard.

---

## Project Structure

```
necro-scada/
├── README.md
├── LICENSE
├── docker-compose.yml                # One-command demo stack
├── plc/
│   ├── necro_scada_controller.plc    # Ladder Logic + Safety Interlocks
│   └── scada_config.json             # HMI configuration
├── middleware/
│   ├── mqtt_modbus_bridge.py         # IT/OT protocol translator
│   └── requirements.txt
├── brain/
│   ├── moses_evolutionary_loop.py    # MOSES simulator
│   ├── battery_digital_twin.py       # PyBaMM-based degraded battery simulation
│   └── opencog_pln_rules.metta       # Probabilistic reasoning rules (MeTTa)
├── agents/
│   ├── battery_agent.py              # Fetch.ai uAgent for battery
│   └── solar_agent.py                # Fetch.ai uAgent for solar
├── telemetry/
│   ├── influxdb/                     # Time-series storage config
│   └── grafana/dashboards/           # Live MOSES + PLC dashboards
├── dashboard/
│   └── node_red_flow.json            # SCADA visualization
├── tests/
│   └── test_safety_interlocks.py     # PLC clamp + ramp regression tests
└── docs/
    ├── architecture.md
    ├── pitch_script.md
    └── safety_analysis.md
```

---

## The Pitch (2 Minutes)

> "In Nairobi, thousands of dollars of energy potential is rotting in e-waste dumps because degraded batteries are too unpredictable for standard, rigid Battery Management Systems.
>
> We built **Necro-SCADA**. We don't just recycle e-waste; we give it a decentralized nervous system.
>
> On the left, you see our SCADA dashboard. In the middle, our PLC executing deterministic Ladder Logic — the physical guardian that enforces hard thermal limits and ramps current smoothly to prevent chemical shock.
>
> But the magic is on the right. This is our **MOSES evolutionary engine**, part of the OpenCog AGI stack. Every five seconds, it mutates and evolves new charging profiles, testing them against a digital twin of the degraded battery. When it finds a profile that extracts maximum power without triggering the PLC's thermal safety limits, it pushes that setpoint via a uAgent directly to the PLC.
>
> We combined the unbreakable physical safety of industrial Ladder Logic with the adaptive, evolutionary intelligence of decentralized AGI. We aren't just building a microgrid; we're building an autonomous, self-healing energy organism out of the world's trash."

---

## Roadmap (Post-Fixathon)

- [ ] Deploy on Raspberry Pi + real e-waste battery bank
- [ ] Complete the PLN port from OpenCog Classic to native Hyperon MeTTa
- [ ] Add peer-to-peer energy trading between uAgents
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
