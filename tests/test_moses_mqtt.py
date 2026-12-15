import json
import threading
import time
import unittest
from types import SimpleNamespace

from brain.charging_optimizer import ChargingOptimizer
from brain.moses_engine import RealMOSESEngine
from brain.upstream_moses import (
    MosesPolicyError,
    UpstreamMosesOptimizer,
    UpstreamMosesPolicy,
)

try:
    from hyperon import MeTTa
except ImportError:
    MeTTa = None


class FakeMqtt:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos):
        self.published.append((topic, json.loads(payload), qos))


class FakeMeTTa:
    def run(self, expression):
        if expression.startswith("!(safety-status "):
            temperature, derate, critical = expression[
                len("!(safety-status "):-1
            ].split()
            temperature = float(temperature)
            derate = float(derate)
            critical = float(critical)
            if temperature >= critical:
                return ["CRITICAL"]
            return ["DERATE" if temperature >= derate else "SAFE"]
        return []


class MosesMqttTests(unittest.TestCase):
    def setUp(self):
        self.engine = object.__new__(RealMOSESEngine)
        self.engine.default_chemistry = "NMC"
        self.engine.state_lock = threading.RLock()
        self.engine.max_current_a = 10.0
        self.engine.batteries = {}
        self.engine._battery_state("battery_001")
        self.engine.solar_max_current_a = None
        self.engine.solar_updated_at = None
        self.engine.hold_until = 0.0
        self.engine.optimizer = ChargingOptimizer(seed=3)
        self.engine.metta = FakeMeTTa()
        self.engine.mq = FakeMqtt()

    def send(self, topic, payload):
        message = SimpleNamespace(
            topic=topic,
            payload=json.dumps(payload).encode("utf-8"),
        )
        self.engine._on_message(None, None, message)

    def test_battery_and_solar_messages_produce_bounded_setpoints(self):
        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
            },
        )
        self.send(
            "necro-grid/agents/solar/solar_001/telemetry",
            {"max_charge_current_a": 5.0},
        )

        topic, payload, qos = [
            item for item in self.engine.mq.published
            if item[0] == "necro-grid/moses/setpoint"
        ][-1]
        self.assertEqual(topic, "necro-grid/moses/setpoint")
        self.assertEqual(qos, 1)
        self.assertLessEqual(payload["current_amps"], 5.0)
        self.assertEqual(payload["current_int"], round(payload["current_amps"] * 10))
        status_topic, status, status_qos = [
            item for item in self.engine.mq.published
            if item[0] == "necro-grid/moses/status"
        ][-1]
        self.assertEqual(status_topic, "necro-grid/moses/status")
        self.assertEqual(status_qos, 1)
        self.assertEqual(status["mode"], "ACTIVE")
        self.assertEqual(status["policy_engine"], "METTA+PYTHON")
        self.assertEqual(status["optimizer_engine"], "PYTHON_MOSES_STYLE")
        self.assertEqual(status["approved_current_a"], payload["current_amps"])

    def test_upstream_policy_evaluation_error_publishes_zero_current(self):
        def fail_policy(**kwargs):
            raise MosesPolicyError("invalid candidate")

        self.engine.optimizer.optimize = fail_policy

        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
            },
        )

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(setpoint["current_int"], 0)
        self.assertEqual(status["mode"], "SAFE_HOLD")
        self.assertEqual(status["reason"], "UPSTREAM_MOSES_EVALUATION_FAILED")

    def test_upstream_moses_proposal_is_reported_and_safety_checked(self):
        self.engine.optimizer = UpstreamMosesOptimizer(
            UpstreamMosesPolicy(
                "def moses_policy(x):\n    return x[1]\n"
            )
        )

        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
            },
        )

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(setpoint["current_amps"], 5.0)
        self.assertEqual(status["mode"], "ACTIVE")
        self.assertEqual(status["optimizer_engine"], "UPSTREAM_MOSES_SIMULATION_POLICY")

    @unittest.skipIf(MeTTa is None, "Hyperon bindings are optional")
    def test_real_metta_rules_classify_safety_and_store_strategy(self):
        self.engine.metta = MeTTa()
        self.engine._load_knowledge()

        for temperature, expected in (
            (25.0, "SAFE"),
            (47.0, "DERATE"),
            (50.0, "CRITICAL"),
        ):
            battery = self.engine._battery_state("battery_001")
            battery.temp = temperature
            state, policy_engine, _ = self.engine._assess_safety_state(
                battery, 45.0, 50.0
            )
            self.assertEqual(state, expected)
            self.assertEqual(policy_engine, "METTA+PYTHON")

        self.assertNotEqual(self.engine._assert_proof(2.5), "unavailable")

    def test_disagreeing_symbolic_policy_fails_closed(self):
        self.engine.metta.run = lambda expression: ["CRITICAL"]

        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
            },
        )

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(setpoint["current_int"], 0)
        self.assertEqual(status["mode"], "SAFE_HOLD")
        self.assertEqual(status["reason"], "SAFETY_POLICY_DISAGREEMENT")

    def test_python_safety_fallback_is_reported_when_metta_is_unavailable(self):
        self.engine.metta = None

        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
            },
        )

        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(status["mode"], "ACTIVE")
        self.assertEqual(status["policy_engine"], "PYTHON_FALLBACK")

    def test_optimizer_proposal_outside_current_limit_is_rejected(self):
        self.engine.optimizer.optimize = lambda **kwargs: SimpleNamespace(
            target_current_a=15.0,
            predicted_temperature_c=30.0,
            fitness_history=(),
        )

        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
            },
        )

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(setpoint["current_int"], 0)
        self.assertEqual(status["mode"], "SAFE_HOLD")
        self.assertEqual(status["reason"], "OPTIMIZER_PROPOSAL_REJECTED")

    def test_stale_battery_timestamp_publishes_zero_current(self):
        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
                "timestamp": time.time() - 11.0,
            },
        )

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(setpoint["current_int"], 0)
        self.assertEqual(status["mode"], "SAFE_HOLD")
        self.assertEqual(status["reason"], "STALE_BATTERY_TELEMETRY")
        self.assertEqual(status["data_quality"], "STALE")

    def test_degraded_bms_sensor_sample_fails_closed_and_reports_fault(self):
        self.send(
            "necro-grid/agents/battery/pack_01/telemetry",
            {
                "battery_id": "pack_01",
                "chemistry": "LFP",
                "source_type": "bms",
                "source_id": "gateway_01",
                "data_quality": "DEGRADED",
                "temperature_c": 32.0,
                "critical_temp_c": 60.0,
                "max_current_a": 8.0,
                "timestamp": time.time(),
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
            },
        )

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(setpoint["current_int"], 0)
        self.assertEqual(setpoint["reason"], "SENSOR_DATA_DEGRADED")
        self.assertEqual(status["data_quality"], "DEGRADED")
        self.assertEqual(status["telemetry_source"], "bms")
        self.assertEqual(status["sensor_faults"][0]["code"], "OPEN_CIRCUIT")

    def test_bms_good_quality_without_sensor_readings_fails_closed(self):
        self.send(
            "necro-grid/agents/battery/pack_01/telemetry",
            {
                "battery_id": "pack_01",
                "chemistry": "NMC",
                "source_type": "bms",
                "data_quality": "GOOD",
                "temperature_c": 25.0,
                "critical_temp_c": 60.0,
                "max_current_a": 8.0,
                "timestamp": time.time(),
                "sensor_readings": [],
            },
        )

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(setpoint["current_int"], 0)
        self.assertEqual(status["data_quality"], "BAD")
        self.assertEqual(status["reason"], "SENSOR_DATA_BAD")

    def test_critical_temperature_publishes_zero_current(self):
        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 50.0,
                "max_current_a": 10.0,
                "plc_critical_temp_c": 50.0,
            },
        )

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        self.assertEqual(setpoint["current_int"], 0)
        self.assertEqual(setpoint["reason"], "CRITICAL_TEMPERATURE")
        status = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/status"
        )
        self.assertEqual(status["mode"], "SAFE_HOLD")

    def test_stale_solar_measurement_fails_closed(self):
        battery = self.engine._battery_state("battery_001")
        battery.temp = 25.0
        self.engine.solar_max_current_a = 5.0
        self.engine.solar_updated_at = time.monotonic() - 31

        self.engine._evolve(battery)

        setpoint = next(
            payload for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        self.assertEqual(setpoint["current_int"], 0)

    def test_interleaved_battery_telemetry_keeps_state_and_outputs_isolated(self):
        self.send(
            "necro-grid/agents/battery/battery_001/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
            },
        )
        self.send(
            "necro-grid/agents/battery/pack_01/telemetry",
            {
                "battery_id": "pack_01",
                "chemistry": "LFP",
                "temperature_c": 47.0,
                "max_current_a": 6.0,
            },
        )

        default_battery = self.engine.batteries["battery_001"]
        second_battery = self.engine.batteries["pack_01"]
        self.assertEqual(default_battery.temp, 25.0)
        self.assertEqual(second_battery.temp, 47.0)
        self.assertEqual(default_battery.chemistry, "NMC")
        self.assertEqual(second_battery.chemistry, "LFP")
        self.assertEqual(default_battery.max_current_a, 10.0)
        self.assertEqual(second_battery.max_current_a, 6.0)
        self.assertEqual(default_battery.tick, 1)
        self.assertEqual(second_battery.tick, 1)

        setpoints = [
            payload
            for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        ]
        self.assertEqual(
            [payload["battery_id"] for payload in setpoints],
            ["battery_001", "pack_01"],
        )
        self.assertLessEqual(setpoints[1]["current_amps"], 6.0)

    def test_battery_topic_and_payload_id_must_match(self):
        self.send(
            "necro-grid/agents/battery/pack_01/telemetry",
            {
                "battery_id": "battery_001",
                "chemistry": "NMC",
                "temperature_c": 25.0,
                "max_current_a": 10.0,
            },
        )

        self.assertEqual(self.engine.batteries["battery_001"].temp, None)
        self.assertEqual(self.engine.batteries["pack_01"].data_quality, "BAD")
        setpoint = next(
            payload
            for topic, payload, _ in self.engine.mq.published
            if topic == "necro-grid/moses/setpoint"
        )
        self.assertEqual(setpoint["battery_id"], "pack_01")
        self.assertEqual(setpoint["current_int"], 0)

    def test_stale_watchdog_stops_only_the_stale_battery(self):
        for battery_id in ("battery_001", "pack_01"):
            self.send(
                f"necro-grid/agents/battery/{battery_id}/telemetry",
                {
                    "battery_id": battery_id,
                    "chemistry": "NMC",
                    "temperature_c": 25.0,
                    "max_current_a": 10.0,
                },
            )
        self.engine.batteries["battery_001"].last_battery_update -= 20.0

        self.engine.check_stale_telemetry()

        status = next(
            payload
            for topic, payload, _ in reversed(self.engine.mq.published)
            if topic == "necro-grid/moses/status"
        )
        setpoint = next(
            payload
            for topic, payload, _ in reversed(self.engine.mq.published)
            if topic == "necro-grid/moses/setpoint"
        )
        self.assertEqual(status["battery_id"], "battery_001")
        self.assertEqual(status["reason"], "STALE_BATTERY_TELEMETRY")
        self.assertEqual(setpoint["battery_id"], "battery_001")
        self.assertEqual(setpoint["current_int"], 0)
        self.assertFalse(self.engine.batteries["pack_01"].stale_stop_published)


if __name__ == "__main__":
    unittest.main()
