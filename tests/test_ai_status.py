import time
import unittest

from demo.ai_status import AIDecisionStore


class AIDecisionStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = AIDecisionStore(stale_after_seconds=1.0)
        self.store.set_connection(True)

    def decision(self):
        return {
            "mode": "ACTIVE",
            "reason": "EVOLVED",
            "battery_id": "battery_001",
            "policy_state": "SAFE",
            "policy_engine": "METTA+PYTHON",
            "optimizer_engine": "UPSTREAM_MOSES_SIMULATION_POLICY",
            "generation": 3,
            "proposed_current_a": 4.0,
            "approved_current_a": 4.0,
            "predicted_temperature_c": 30.0,
            "telemetry_timestamp": time.time(),
            "timestamp": time.time(),
        }

    def test_snapshot_exposes_fresh_decision_and_input_age(self):
        self.store.update(self.decision())

        snapshot = self.store.snapshot()

        self.assertEqual(snapshot["mode"], "ACTIVE")
        self.assertEqual(snapshot["decision"]["approved_current_a"], 4.0)
        self.assertEqual(
            snapshot["decision"]["optimizer_engine"],
            "UPSTREAM_MOSES_SIMULATION_POLICY",
        )
        self.assertIsNotNone(snapshot["telemetry_age_seconds"])

    def test_waiting_without_a_decision_eventually_becomes_stale(self):
        connected_at = time.monotonic()
        self.store.set_connection(True)

        snapshot = self.store.snapshot(now_monotonic=connected_at + 2.0)

        self.assertEqual(snapshot["mode"], "STALE")
        self.assertEqual(snapshot["reason"], "No AI decision received")

    def test_stale_decision_is_not_reported_as_active(self):
        started = time.monotonic()
        self.store.update(self.decision())

        snapshot = self.store.snapshot(now_monotonic=started + 2.0)

        self.assertEqual(snapshot["mode"], "STALE")
        self.assertEqual(snapshot["last_mode"], "ACTIVE")
        self.assertEqual(snapshot["reason"], "No fresh AI decision received")

    def test_invalid_decision_is_rejected(self):
        payload = self.decision()
        payload["approved_current_a"] = float("nan")

        with self.assertRaisesRegex(ValueError, "must be finite"):
            self.store.update(payload)

    def test_decisions_are_kept_separate_by_battery(self):
        first = self.decision()
        second = self.decision()
        second.update({
            "battery_id": "pack_01",
            "mode": "SAFE_HOLD",
            "reason": "SENSOR_DATA_BAD",
            "approved_current_a": 0.0,
            "generation": 1,
        })

        self.store.update(first)
        self.store.update(second)

        first_snapshot = self.store.snapshot(battery_id="battery_001")
        second_snapshot = self.store.snapshot(battery_id="pack_01")
        self.assertEqual(first_snapshot["decision"]["mode"], "ACTIVE")
        self.assertEqual(second_snapshot["decision"]["mode"], "SAFE_HOLD")
        self.assertEqual(
            self.store.snapshot(battery_id="unconfigured")["mode"],
            "WAITING",
        )

    def test_missing_battery_id_is_rejected(self):
        payload = self.decision()
        payload.pop("battery_id")

        with self.assertRaisesRegex(ValueError, "battery_id is invalid"):
            self.store.update(payload)

    def test_sensor_faults_and_quality_are_preserved(self):
        payload = self.decision()
        payload.update({
            "telemetry_source": "bms",
            "telemetry_source_id": "gateway_01",
            "data_quality": "DEGRADED",
            "sensor_readings": [{
                "sensor_id": "temp_1",
                "temperature_c": None,
                "unit": "C",
                "quality": "BAD",
                "fault_codes": ["OPEN_CIRCUIT"],
                "timestamp": time.time(),
            }],
            "sensor_faults": [{
                "sensor_id": "temp_1",
                "code": "OPEN_CIRCUIT",
                "detail": "Sensor circuit is open",
            }],
            "quality_issues": [],
        })

        self.store.update(payload)

        decision = self.store.snapshot()["decision"]
        self.assertEqual(decision["data_quality"], "DEGRADED")
        self.assertEqual(decision["telemetry_source_id"], "gateway_01")
        self.assertEqual(decision["sensor_faults"][0]["code"], "OPEN_CIRCUIT")

    def test_invalid_sensor_quality_is_rejected(self):
        payload = self.decision()
        payload["sensor_readings"] = [{
            "sensor_id": "temp_1",
            "temperature_c": 25.0,
            "unit": "C",
            "quality": "PERFECT",
            "fault_codes": [],
        }]

        with self.assertRaisesRegex(ValueError, "sensor quality is invalid"):
            self.store.update(payload)


if __name__ == "__main__":
    unittest.main()
