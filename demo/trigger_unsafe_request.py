import json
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
