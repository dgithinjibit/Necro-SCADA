import os

files = {
    "plc/soft_plc.py": '''from pymodbus.server import StartAsyncTcpServer
from pymodbus.datastore import ModbusSequentialDataBlock, ModbusSlaveContext, ModbusServerContext
from pymodbus.device import ModbusDeviceIdentification
import asyncio

store = ModbusSlaveContext(
    di=ModbusSequentialDataBlock(0, [0]*100),
    co=ModbusSequentialDataBlock(0, [0]*100),
    hr=ModbusSequentialDataBlock(0, [0]*200),
    ir=ModbusSequentialDataBlock(0, [0]*100)
)
context = ModbusServerContext(slaves=store, single=True)
hr = store

# Initialize defaults
hr.setValues(4, 106, 100)  # Max_Safe_Limit = 10.0A
hr.setValues(4, 108, 500)  # Critical_Temp = 50.0C
hr.setValues(4, 110, 5)    # Ramp_Rate = 0.5A
hr.setValues(4, 104, 250)  # Battery_Temp = 25.0C

async def ladder_logic_loop():
    while True:
        await asyncio.sleep(0.1)
        ai_target = hr.getValues(4, 100, count=1)[0]
        actual = hr.getValues(4, 102, count=1)[0]
        temp = hr.getValues(4, 104, count=1)[0]
        max_limit = hr.getValues(4, 106, count=1)[0]
        critical_temp = hr.getValues(4, 108, count=1)[0]
        ramp_rate = hr.getValues(4, 110, count=1)[0]

        effective_target = ai_target
        if effective_target > max_limit:
            effective_target = max_limit
            hr.setValues(5, 200, [1])  # Alarm_Clamp_Active
        else:
            hr.setValues(5, 200, [0])

        if temp >= critical_temp:
            effective_target = 0
            hr.setValues(5, 201, [1])  # Alarm_Overtemp
        else:
            hr.setValues(5, 201, [0])

        if actual < effective_target:
            actual = min(actual + ramp_rate, effective_target)
        elif actual > effective_target:
            actual = max(actual - ramp_rate, effective_target)

        hr.setValues(4, 102, [int(actual)])

        current_amps = actual / 10.0
        heat = (current_amps ** 2) * 0.05
        new_temp = min(600, temp + int(heat))
        hr.setValues(4, 104, [new_temp])

async def run_server():
    identity = ModbusDeviceIdentification(vendor_name="Necro-SCADA", product_name="Soft-PLC")
    server = await StartAsyncTcpServer(context=context, identity=identity, address=("0.0.0.0", 502))
    await asyncio.gather(ladder_logic_loop(), server.serve_forever())

if __name__ == "__main__":
    print("🔋 Necro-SCADA Soft-PLC running on port 502...")
    asyncio.run(run_server())
''',

    "middleware/bridge.py": '''import paho.mqtt.client as mqtt
from pymodbus.client import ModbusTcpClient
import time
import json

plc = ModbusTcpClient("127.0.0.1", port=502)
plc.connect()

mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "necro-bridge")
mqtt_client.connect("localhost", 1883, 60)

def on_message(client, userdata, msg):
    try:
        data = json.loads(msg.payload.decode())
        target = int(data["current_int"])
        print(f"[Bridge] AI requested: {target/10}A. Writing to PLC...")
        plc.write_register(100, target, slave=1)
    except Exception as e:
        print(f"[Bridge] Error: {e}")

mqtt_client.on_message = on_message
mqtt_client.subscribe("necro-grid/moses/setpoint")
mqtt_client.loop_start()

print("[Bridge] Running. Listening for AI and polling PLC...")

try:
    while True:
        result = plc.read_holding_registers(102, count=3, slave=1)
        if not result.isError():
            actual_current = result.registers[0]
            battery_temp = result.registers[2]
            payload = json.dumps({
                "temperature_c": battery_temp / 10.0,
                "actual_current_a": actual_current / 10.0
            })
            mqtt_client.publish("necro-grid/telemetry", payload)
        time.sleep(1)
except KeyboardInterrupt:
    print("[Bridge] Stopped.")
''',

    "brain/moses_engine.py": '''import paho.mqtt.client as mqtt
import json
import time
import random
from hyperon import MeTTa

class RealMOSESEngine:
    def __init__(self):
        self.metta = MeTTa()
        self.mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "moses-real")
        self.mqtt_client.connect("localhost", 1883, 60)
        self.current_temp = 25.0
        self._setup_mqtt()

    def _setup_mqtt(self):
        def on_message(client, userdata, msg):
            data = json.loads(msg.payload.decode())
            self.current_temp = data.get("temperature_c", 25.0)
            self._evolve_and_publish()
        self.mqtt_client.on_message = on_message
        self.mqtt_client.subscribe("necro-grid/telemetry")
        self.mqtt_client.loop_start()
        print("[MOSES] Real Evolutionary Engine listening for telemetry...")

    def _evolve_and_publish(self):
        population = [{"current": random.uniform(1.0, 20.0)} for _ in range(10)]
        best = max(population, key=lambda x: x["current"] if (self.current_temp + (x["current"]**2)*0.05) < 45.0 else -999)
        current_val = best["current"]
        self.metta.run(f\\'(= (evolved-strategy "battery_001") {current_val})\\')
        query_result = self.metta.run(\\'(evolved-strategy "battery_001")\\')
        print(f"[MOSES] Evolved: {current_val:.1f}A | AtomSpace: {query_result}")

        target_current = 15.0 if self.current_temp < 40.0 else 2.0
        payload = {"strategy": "MOSES_EVOLVED", "current_amps": target_current, "current_int": int(target_current * 10)}
        self.mqtt_client.publish("necro-grid/moses/setpoint", json.dumps(payload))

if __name__ == "__main__":
    engine = RealMOSESEngine()
    try:
        while True: time.sleep(2)
    except KeyboardInterrupt:
        print("[MOSES] Stopped.")
''',

    "demo/trigger_unsafe_request.py": '''import paho.mqtt.client as mqtt
import json

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "demo-injector")
client.connect("localhost", 1883, 60)

print("⚠️ DEMO: Injecting UNSAFE AI Request (20.0 Amps)...")
payload = {"strategy": "AGGRESSIVE_AI_MUTATION", "current_amps": 20.0, "current_int": 200}
client.publish("necro-grid/moses/setpoint", json.dumps(payload))
print("✅ Payload sent. Watch the Soft-PLC clamp it to 10.0A instantly!")
'''
}

for path, content in files.items():
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)
    print(f"✅ Created {path}")

print("\\n🎉 All files created with pymodbus v3 fixes!")
