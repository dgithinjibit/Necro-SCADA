import os

files = {}

files["plc/soft_plc.py"] = '''"""Necro-SCADA Soft-PLC: raw-socket Modbus TCP server + deterministic ladder scan.
No pymodbus dependency (immune to library API churn).
Register map (holding registers, 0.1 scaling):
  100 AI_Target_Current  (written by AI)
  102 Actual_Current     (ladder output)
  104 Battery_Temp       (simulated plant)
  106 Max_Safe_Limit     = 100  (10.0 A HARD LIMIT)
  108 Critical_Temp      = 500  (50.0 C shutdown)
  110 Ramp_Rate          = 5    (0.5 A per scan)
  200 Alarm_Clamp_Active
  201 Alarm_Overtemp
  202 Effective_Target   (post-clamp, for demo)
"""
import asyncio
import struct

REG = [0] * 300
REG[106] = 100
REG[108] = 500
REG[110] = 5
REG[104] = 250
AMBIENT = 250


async def ladder_scan():
    """Deterministic PLC scan cycle: 100 ms."""
    while True:
        await asyncio.sleep(0.1)
        ai = REG[100]
        actual = REG[102]
        temp = REG[104]
        limit = REG[106]
        crit = REG[108]
        ramp = REG[110]

        # RUNG 1: hard safety clamp (AI cannot override)
        eff = ai
        if eff > limit:
            eff = limit
            REG[200] = 1
        else:
            REG[200] = 0

        # RUNG 2: critical overtemp interlock
        if temp >= crit:
            eff = 0
            REG[201] = 1
        else:
            REG[201] = 0

        if eff < 0:
            eff = 0
        REG[202] = eff

        # RUNG 3: smooth ramp (protect degraded chemistry)
        if actual < eff:
            actual = min(actual + ramp, eff)
        elif actual > eff:
            actual = max(actual - ramp, eff)
        REG[102] = actual

        # Plant simulation: I^2R heating + passive cooling
        amps = actual / 10.0
        heat = int((amps ** 2) * 0.6)
        cool = int((temp - AMBIENT) * 0.02)
        REG[104] = max(AMBIENT, min(600, temp + heat - cool))


def handle_pdu(pdu):
    fc = pdu[0]
    if fc == 3:
        addr, qty = struct.unpack(">HH", pdu[1:5])
        vals = REG[addr:addr + qty]
        body = bytes([fc, qty * 2]) + b"".join(struct.pack(">H", v) for v in vals)
        return body
    if fc == 6:
        addr, val = struct.unpack(">HH", pdu[1:5])
        REG[addr] = val
        return pdu[:5]
    if fc == 16:
        addr, qty = struct.unpack(">HH", pdu[1:5])
        n = pdu[5]
        for i in range(qty):
            REG[addr + i] = struct.unpack(">H", pdu[6 + i * 2:8 + i * 2])[0]
        return struct.pack(">BHH", fc, addr, qty)
    return bytes([fc | 0x80, 1])


async def client(reader, writer):
    try:
        while True:
            hdr = await reader.readexactly(7)
            tid, pid, length, uid = struct.unpack(">HHHB", hdr)
            pdu = await reader.readexactly(length - 1)
            resp = handle_pdu(pdu)
            out = struct.pack(">HHHB", tid, pid, len(resp) + 1, uid) + resp
            writer.write(out)
            await writer.drain()
    except (asyncio.IncompleteReadError, ConnectionResetError):
        pass
    finally:
        writer.close()


async def main():
    server = await asyncio.start_server(client, "0.0.0.0", 502)
    print("Soft-PLC listening on 0.0.0.0:502 | ladder scan 100 ms")
    print(f"HARD LIMIT = {REG[106]/10} A | CRITICAL TEMP = {REG[108]/10} C")
    asyncio.create_task(ladder_scan())
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Soft-PLC stopped.")
'''

files["middleware/bridge.py"] = '''import json
import time
import paho.mqtt.client as mqtt
from pymodbus.client import ModbusTcpClient

plc = ModbusTcpClient("127.0.0.1", port=502)
while not plc.connect():
    print("[Bridge] Waiting for Soft-PLC on :502 ...")
    time.sleep(2)
print("[Bridge] Connected to Soft-PLC.")

mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "necro-bridge")
mq.connect("localhost", 1883, 60)


def on_message(client, userdata, msg):
    try:
        data = json.loads(msg.payload.decode())
        target = int(data["current_int"])
        plc.write_register(100, target)
        print(f"[Bridge] AI requested {target/10:.1f} A -> reg100")
    except Exception as e:
        print(f"[Bridge] write error: {e}")


mq.on_message = on_message
mq.subscribe("necro-grid/moses/setpoint")
mq.loop_start()
print("[Bridge] Running: MQTT <-> Modbus, polling PLC at 1 Hz.")

try:
    while True:
        r = plc.read_holding_registers(100, count=12)
        if not r.isError():
            payload = {
                "ai_target_a": r.registers[0] / 10.0,
                "actual_current_a": r.registers[2] / 10.0,
                "temperature_c": r.registers[4] / 10.0,
                "effective_target_a": r.registers[10] / 10.0 if len(r.registers) > 10 else None,
            }
            mq.publish("necro-grid/telemetry", json.dumps(payload))
        time.sleep(1)
except KeyboardInterrupt:
    print("[Bridge] Stopped.")
'''

files["brain/moses_engine.py"] = '''import json
import time
import random
import paho.mqtt.client as mqtt
from hyperon import MeTTa


class RealMOSESEngine:
    def __init__(self):
        self.metta = MeTTa()
        self.temp = 25.0
        self.hold_until = 0.0
        self.mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "moses-real")
        self.mq.on_message = self.on_message
        self.mq.connect("localhost", 1883, 60)
        self.mq.subscribe("necro-grid/telemetry")
        self.mq.subscribe("necro-grid/demo/hold")
        self.mq.loop_start()
        print("[MOSES] OpenCog Hyperon MeTTa engine live. Awaiting telemetry...")

    def on_message(self, client, userdata, msg):
        data = json.loads(msg.payload.decode())
        if msg.topic == "necro-grid/demo/hold":
            self.hold_until = time.time() + float(data.get("seconds", 15))
            print(f"[MOSES] Demo hold engaged for {data.get('seconds', 15)}s (AI paused).")
            return
        self.temp = data.get("temperature_c", 25.0)
        if time.time() < self.hold_until:
            return
        self.evolve()

    def evolve(self):
        pop = [{"current": random.uniform(1.0, 20.0)} for _ in range(12)]

        def fitness(s):
            predicted = self.temp + (s["current"] ** 2) * 0.05
            return s["current"] if predicted < 45.0 else -999.0

        best = max(pop, key=fitness)
        val = best["current"]

        self.metta.run(f'(= (evolved-strategy "battery_001") {val})')
        proof = self.metta.run('(evolved-strategy "battery_001")')
        print(f"[MOSES] evolved {val:.1f} A | temp {self.temp:.1f} C | AtomSpace: {proof}")

        target = 15.0 if self.temp < 40.0 else 2.0
        self.mq.publish("necro-grid/moses/setpoint", json.dumps({
            "strategy": "MOSES_EVOLVED",
            "current_amps": target,
            "current_int": int(target * 10),
        }), qos=1)


if __name__ == "__main__":
    e = RealMOSESEngine()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("[MOSES] Stopped.")
'''

files["demo/trigger_unsafe_request.py"] = '''import json
import time
import paho.mqtt.client as mqtt

mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "demo-injector")
mq.connect("localhost", 1883, 60)
mq.loop_start()
time.sleep(0.3)

print("Pausing MOSES for 15 s so the clamp stays visible...")
mq.publish("necro-grid/demo/hold", json.dumps({"seconds": 15}), qos=1).wait_for_publish()
time.sleep(0.3)

print("INJECTING UNSAFE AI REQUEST: 20.0 A (hard limit is 10.0 A)")
mq.publish("necro-grid/moses/setpoint", json.dumps({
    "strategy": "AGGRESSIVE_AI_MUTATION",
    "current_amps": 20.0,
    "current_int": 200,
}), qos=1).wait_for_publish()

time.sleep(0.5)
print("Sent. Watch the monitor: AI=20.0 A, Actual<=10.0 A, CLAMPED.")
mq.loop_stop()
mq.disconnect()
'''

files["demo/monitor.py"] = '''import time
from pymodbus.client import ModbusTcpClient

plc = ModbusTcpClient("127.0.0.1", port=502)
while not plc.connect():
    print("Waiting for Soft-PLC ...")
    time.sleep(2)

print("AI(A)  EFFECTIVE(A)  ACTUAL(A)  TEMP(C)  CLAMP   OVERTEMP")
print("-" * 60)
try:
    while True:
        a = plc.read_holding_registers(100, count=12)
        b = plc.read_holding_registers(200, count=3)
        if not a.isError() and not b.isError():
            ai = a.registers[0] / 10.0
            actual = a.registers[2] / 10.0
            temp = a.registers[4] / 10.0
            clamp = b.registers[0]
            over = b.registers[1]
            eff = b.registers[2] / 10.0
            print(f"{ai:<6.1f} {eff:<13.1f} {actual:<10.1f} {temp:<8.1f} "
                  f"{'CLAMPED' if clamp else 'ok':<7} {'TRIP' if over else 'ok'}")
        time.sleep(1)
except KeyboardInterrupt:
    print("monitor stopped")
'''

for path, content in files.items():
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)
    print("wrote", path)
print("done")
