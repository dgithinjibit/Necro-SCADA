# Necro-SCADA Demo Architecture

This document describes only the runnable Python simulation. It does not describe
a physical battery controller.

```text
                     ┌─────────────────────┐
                     │  Mosquitto broker   │
                     └──────────┬──────────┘
                                │ MQTT
        ┌───────────────────────┼──────────────────────────┐
        │                       │                          │
        v                       v                          v
 Battery/solar agents   Optional BMS adapter       MOSES engine
        │                       │                          │
        └───────────────────────┴── telemetry ─────────────┘
                                                           │
                                                setpoint + decision status
                                                           │
                     ┌─────────────────────────────────────┘
                     v
              Python MQTT/Modbus bridge <──── Modbus TCP ────> Soft-PLC
                     │                                         │
                     └────────────── MQTT ─────> broker         └─ Modbus ─> HMI
                                                               FastAPI dashboard
```

## Runtime flow

1. The Python bridge polls the simulated Soft-PLC over Modbus TCP and publishes
   PLC telemetry to MQTT.
2. The battery agent validates and normalizes the selected telemetry source.
   The solar agent publishes a current ceiling when solar readings are supplied.
3. The MOSES engine evaluates the checked-in, simulation-trained candidate,
   applies independent Python current and temperature checks, and publishes a
   bounded setpoint and decision status.
4. The Python bridge routes a setpoint for the configured battery to the
   simulated PLC. The PLC applies its own software clamp, ramp, over-temperature
   trip, and heartbeat watchdog.
5. The FastAPI HMI reads PLC state and displays the optimizer decision.

The default telemetry source is the simulator. The optional BMS adapter accepts
validated MQTT messages from an external, read-only gateway; it is not itself a
hardware driver. There is one simulated PLC, and the demo is not designed or
validated for physical battery control.

## Launch and readiness

Run `python -m run_all` from the repository root in the project Python 3.12
environment. The launcher checks required Python packages, starts Mosquitto
through Docker Compose, waits for the broker and PLC TCP ports, then waits for
the HMI and (in simulation mode) a complete AI telemetry decision before it
reports readiness.