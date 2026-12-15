"""MQTT edge adapter for a solar/BMS gateway publishing raw PV measurements."""
import json
import logging
import math
import os
import re
import time

from agents.battery_agent import _number
from agents.mqtt_support import start_mqtt_client

log = logging.getLogger("solar-agent")
IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def normalize_solar_telemetry(payload, solar_id):
    if not isinstance(payload, dict):
        raise ValueError("telemetry must be a JSON object")
    pv_power = _number(payload, "pv_power_w", minimum=0)
    site_load = _number(payload, "site_load_w", minimum=0)
    battery_voltage = _number(payload, "battery_voltage_v", minimum=1, maximum=1000)
    max_current = _number(payload, "max_charge_current_a", minimum=0, default=1000.0)
    timestamp = _number(payload, "timestamp", minimum=0, default=time.time())
    surplus = max(0.0, pv_power - site_load)
    return {
        "solar_id": solar_id,
        "pv_power_w": pv_power,
        "site_load_w": site_load,
        "available_charge_power_w": surplus,
        "battery_voltage_v": battery_voltage,
        "max_charge_current_a": min(max_current, surplus / battery_voltage),
        "timestamp": timestamp,
    }


class SolarAgent:
    def __init__(self, solar_id="solar_001"):
        if not isinstance(solar_id, str) or not IDENTIFIER_PATTERN.fullmatch(solar_id):
            raise ValueError("solar_id must contain only letters, digits, '_' or '-'")
        self.solar_id = solar_id
        self.input_topic = f"necro-grid/solar/{solar_id}/input"
        self.output_topic = f"necro-grid/agents/solar/{solar_id}/telemetry"

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("MQTT connection failed: %s", reason_code)
            return
        client.subscribe(self.input_topic, qos=1)
        log.info("Listening for solar measurements on %s", self.input_topic)

    def on_message(self, client, userdata, message):
        try:
            source = json.loads(message.payload.decode("utf-8"))
            state = normalize_solar_telemetry(source, self.solar_id)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            log.warning("Discarding invalid solar telemetry: %s", exc)
            return
        client.publish(self.output_topic, json.dumps(state), qos=1)
        log.info("Published solar state for %s", self.solar_id)


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    agent = SolarAgent(solar_id=os.getenv("NECRO_SOLAR_ID", "solar_001"))
    start_mqtt_client(
        f"necro-solar-{agent.solar_id}",
        agent.on_connect,
        agent.on_message,
    )


if __name__ == "__main__":
    main()