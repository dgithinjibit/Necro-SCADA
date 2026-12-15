import json
import os
import re
import time
import threading
import paho.mqtt.client as mqtt
from pymodbus.client import ModbusTcpClient

BATTERY_ID = os.getenv("NECRO_BATTERY_ID", "battery_001")
if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", BATTERY_ID):
    raise ValueError("NECRO_BATTERY_ID must contain 1-64 letters, digits, '_' or '-'")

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
        if not isinstance(data, dict):
            raise ValueError("setpoint payload must be a JSON object")
        if data.get("battery_id") != BATTERY_ID:
            print(
                f"[Bridge] Ignoring setpoint for battery "
                f"{data.get('battery_id')!r}; configured for {BATTERY_ID!r}"
            )
            return
        target = data.get("current_int")
        if isinstance(target, bool) or not isinstance(target, int) or not 0 <= target <= 65535:
            raise ValueError("current_int must be an integer from 0 to 65535")
        print(f"[Bridge] Target value: {target} ({target/10}A)")
        
        with plc_lock:
            heartbeat_state = plc.read_holding_registers(112, count=1)
            if heartbeat_state is None or heartbeat_state.isError():
                print(f"[Bridge] ❌ Unable to read command heartbeat: {heartbeat_state}")
                return
            result = plc.write_register(100, target)
            if result is None or result.isError():
                print(f"[Bridge] ❌ Modbus write failed: {result}")
            else:
                heartbeat_value = (heartbeat_state.registers[0] + 1) % 65536
                heartbeat = plc.write_register(112, heartbeat_value)
                if heartbeat is None or heartbeat.isError():
                    print(f"[Bridge] ❌ Heartbeat write failed: {heartbeat}")
                else:
                    print(f"[Bridge] ✅ Successfully wrote {target} to register 100")
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as e:
        print(f"[Bridge] ❌ Error: {e}")

mq.on_connect = on_connect
mq.on_message = on_message
mq.loop_start()
print("[Bridge] 🚀 Running: MQTT <-> Modbus, polling PLC at 1 Hz.")

try:
    while True:
        with plc_lock:
            r1 = plc.read_holding_registers(100, count=12)
            r2 = plc.read_holding_registers(200, count=4)

        if r1 is None or r2 is None or r1.isError() or r2.isError():
            print("[Bridge] ❌ PLC telemetry read failed")
        else:
            payload = {
                "ai_target_a": r1.registers[0] / 10.0,
                "actual_current_a": r1.registers[2] / 10.0,
                "temperature_c": r1.registers[4] / 10.0,
                "max_current_a": r1.registers[6] / 10.0,
                "plc_critical_temp_c": r1.registers[8] / 10.0,
                "effective_target_a": r2.registers[2] / 10.0,
                "clamp_alarm": bool(r2.registers[0]),
                "overtemp_alarm": bool(r2.registers[1]),
                "comm_lost": bool(r2.registers[3]),
            }
            info = mq.publish("necro-grid/telemetry", json.dumps(payload), qos=1)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                print(f"[Bridge] ❌ MQTT telemetry publish failed: {info.rc}")
        time.sleep(1)
except KeyboardInterrupt:
    print("[Bridge] Stopped.")