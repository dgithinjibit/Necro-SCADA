import json
import time
import threading
import paho.mqtt.client as mqtt
from pymodbus.client import ModbusTcpClient

plc = ModbusTcpClient("127.0.0.1", port=5020)
while not plc.connect():
    print("[Bridge] Waiting for Soft-PLC on port 5020...")
    time.sleep(2)
print("[Bridge] ✅ Connected to Soft-PLC.")

plc_lock = threading.Lock()

mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "necro-bridge")
mq.connect("localhost", 1883, 60)

def on_connect(client, userdata, flags, rc, properties=None):
    print(f"[Bridge] MQTT connected with result code {rc}")
    client.subscribe("necro-grid/moses/setpoint")
    print("[Bridge] 📡 Subscribed to necro-grid/moses/setpoint")

def on_message(client, userdata, msg):
    print(f"[Bridge] 📨 Received MQTT message on {msg.topic}")
    try:
        data = json.loads(msg.payload.decode())
        target = int(data["current_int"])
        print(f"[Bridge] Target value: {target} ({target/10}A)")
        
        with plc_lock:
            result = plc.write_register(100, target)
            if hasattr(result, 'isError') and result.isError():
                print(f"[Bridge] ❌ Modbus write failed: {result}")
            else:
                print(f"[Bridge] ✅ Successfully wrote {target} to register 100")
    except Exception as e:
        print(f"[Bridge] ❌ Error: {e}")

mq.on_connect = on_connect
mq.on_message = on_message
mq.loop_start()
print("[Bridge] 🚀 Running: MQTT <-> Modbus, polling PLC at 1 Hz.")

try:
    while True:
        with plc_lock:
            r1 = plc.read_holding_registers(100, count=5)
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