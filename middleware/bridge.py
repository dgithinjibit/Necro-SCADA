import json
import time
import paho.mqtt.client as mqtt
from pymodbus.client import ModbusTcpClient

# --- Modbus Setup (Soft-PLC on 5020) ---
plc = ModbusTcpClient("127.0.0.1", port=5020)
while not plc.connect():
    print("[Bridge] Waiting for Soft-PLC on port 5020...")
    time.sleep(2)
print("[Bridge] Connected to Soft-PLC.")

# --- MQTT Setup ---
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
        # Read AI target, Actual, Temp (Registers 100, 102, 104)
        r1 = plc.read_holding_registers(100, count=5)
        # Read Clamp, Overtemp, Effective (Registers 200, 201, 202)
        r2 = plc.read_holding_registers(200, count=3)

        if not r1.isError() and not r2.isError():
            payload = {
                "ai_target_a": r1.registers[0] / 10.0,
                "actual_current_a": r1.registers[2] / 10.0,
                "temperature_c": r1.registers[4] / 10.0,
                "effective_target_a": r2.registers[2] / 10.0,
                "clamp_alarm": bool(r2.registers[0]),
                "overtemp_alarm": bool(r2.registers[1])
            }
            mq.publish("necro-grid/telemetry", json.dumps(payload))
        time.sleep(1)
except KeyboardInterrupt:
    print("[Bridge] Stopped.")