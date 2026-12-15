import json
import time
import unittest
from types import SimpleNamespace

from agents.battery_agent import BatteryAgent, normalize_battery_telemetry
from agents.bms_adapter import BmsTelemetryAdapter, normalize_bms_telemetry


class FakeMqtt:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos):
        self.published.append((topic, json.loads(payload), qos))
        return SimpleNamespace(rc=0)


class BmsAdapterTests(unittest.TestCase):
    def setUp(self):
        self.now = time.time()
        self.required_sensor_ids = ("temp_a", "temp_b")

    def sample(self):
        return {
            "battery_id": "pack_01",
            "chemistry": "LFP",
            "source_id": "gateway_01",
            "timestamp": self.now,
            "max_current_a": 8.0,
            "critical_temp_c": 60.0,
            "actual_current_a": 2.0,
            "overtemp_alarm": False,
            "comm_lost": False,
            "temperature_sensors": [
                {
                    "sensor_id": "temp_a",
                    "temperature_c": 31.2,
                    "unit": "C",
                    "quality": "GOOD",
                    "fault_codes": [],
                    "timestamp": self.now,
                },
                {
                    "sensor_id": "temp_b",
                    "temperature_c": 32.4,
                    "unit": "C",
                    "quality": "GOOD",
                    "fault_codes": [],
                    "timestamp": self.now,
                },
            ],
        }

    def normalize(self, payload):
        return normalize_bms_telemetry(
            payload,
            "pack_01",
            "LFP",
            10.0,
            65.0,
            self.required_sensor_ids,
            now=self.now,
        )

    def test_good_sample_uses_hottest_valid_sensor_and_caps_current(self):
        result = self.normalize(self.sample())

        self.assertEqual(result["data_quality"], "GOOD")
        self.assertEqual(result["temperature_c"], 32.4)
        self.assertEqual(result["max_current_a"], 8.0)
        self.assertEqual(result["critical_temp_c"], 60.0)
        self.assertEqual(result["source_type"], "bms")
        self.assertEqual(len(result["sensor_readings"]), 2)
        self.assertEqual(result["sensor_faults"], [])

    def test_faulty_sensor_is_reported_and_sample_is_degraded(self):
        payload = self.sample()
        payload["temperature_sensors"][0]["quality"] = "BAD"
        payload["temperature_sensors"][0]["fault_codes"] = ["OPEN_CIRCUIT"]

        result = self.normalize(payload)

        self.assertEqual(result["data_quality"], "DEGRADED")
        self.assertEqual(result["temperature_c"], 32.4)
        self.assertEqual(result["sensor_faults"][0]["code"], "OPEN_CIRCUIT")

    def test_missing_required_sensor_is_reported(self):
        payload = self.sample()
        payload["temperature_sensors"] = payload["temperature_sensors"][:1]

        result = self.normalize(payload)

        self.assertEqual(result["data_quality"], "DEGRADED")
        self.assertIn("MISSING_SENSOR", [item["code"] for item in result["sensor_faults"]])

    def test_old_sample_is_marked_stale(self):
        payload = self.sample()
        payload["timestamp"] = self.now - 11.0
        for reading in payload["temperature_sensors"]:
            reading["timestamp"] = self.now - 11.0

        result = self.normalize(payload)

        self.assertEqual(result["data_quality"], "STALE")
        self.assertIn("STALE_SAMPLE", [item["code"] for item in result["quality_issues"]])

    def test_no_good_sensor_yields_bad_quality_and_no_temperature(self):
        payload = self.sample()
        payload["temperature_sensors"][0]["temperature_c"] = 200.0
        payload["temperature_sensors"][1]["quality"] = "NOT_AVAILABLE"

        result = self.normalize(payload)

        self.assertEqual(result["data_quality"], "BAD")
        self.assertIsNone(result["temperature_c"])
        self.assertIn("OUT_OF_RANGE", [item["code"] for item in result["sensor_faults"]])

    def test_malformed_gateway_payload_is_published_as_bad_quality(self):
        adapter = BmsTelemetryAdapter(
            "pack_01", "LFP", 10.0, 65.0, self.required_sensor_ids
        )
        client = FakeMqtt()
        message = SimpleNamespace(
            payload=b"not-json",
        )

        adapter.on_message(client, None, message)

        topic, payload, qos = client.published[0]
        self.assertEqual(topic, "necro-grid/sources/bms/pack_01/telemetry")
        self.assertEqual(qos, 1)
        self.assertEqual(payload["data_quality"], "BAD")
        self.assertEqual(payload["sensor_faults"][0]["code"], "INVALID_PAYLOAD")

    def test_battery_agent_selects_bms_topic_and_preserves_quality(self):
        agent = BatteryAgent(
            battery_id="pack_01",
            chemistry="LFP",
            max_current_a=10.0,
            source_type="bms",
        )
        telemetry = self.normalize(self.sample())

        result = normalize_battery_telemetry(
            telemetry,
            "pack_01",
            "LFP",
            10.0,
            source_type="bms",
        )

        self.assertEqual(agent.input_topic, "necro-grid/sources/bms/pack_01/telemetry")
        self.assertEqual(result["data_quality"], "GOOD")
        self.assertEqual(result["sensor_readings"][1]["temperature_c"], 32.4)
        self.assertEqual(result["critical_temp_c"], 60.0)

    def test_battery_agent_publishes_normalized_bms_sample(self):
        agent = BatteryAgent(
            battery_id="pack_01",
            chemistry="LFP",
            max_current_a=10.0,
            source_type="bms",
        )
        gateway_payload = self.normalize(self.sample())
        client = FakeMqtt()

        agent.on_message(
            client,
            None,
            SimpleNamespace(payload=json.dumps(gateway_payload).encode("utf-8")),
        )

        topic, normalized, qos = client.published[0]
        self.assertEqual(topic, "necro-grid/agents/battery/pack_01/telemetry")
        self.assertEqual(qos, 1)
        self.assertEqual(normalized["source_type"], "bms")
        self.assertEqual(normalized["data_quality"], "GOOD")
        self.assertEqual(normalized["temperature_c"], 32.4)


if __name__ == "__main__":
    unittest.main()
