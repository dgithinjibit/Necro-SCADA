import os


def start_mqtt_client(client_id, on_connect, on_message):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
    )
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(
        os.getenv("NECRO_MQTT_HOST", "localhost"),
        int(os.getenv("NECRO_MQTT_PORT", "1883")),
        60,
    )
    client.loop_forever()
