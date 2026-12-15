"""MQTT-connected upstream MOSES simulation policy with independent safety gates."""
import json
import logging
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field

from brain.upstream_moses import MosesPolicyError, UpstreamMosesOptimizer

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [MOSES] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("moses")

CHEMISTRY_LIMITS = {
    "NMC": (45.0, 60.0),
    "LFP": (50.0, 65.0),
    "LeadAcid": (40.0, 50.0),
}
IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
BATTERY_TOPIC_PREFIX = "necro-grid/agents/battery/"
SOLAR_TOPIC_PREFIX = "necro-grid/agents/solar/"
AI_STATUS_TOPIC = "necro-grid/moses/status"
BATTERY_TELEMETRY_TIMEOUT_SECONDS = 10.0


@dataclass
class BatteryState:
    battery_id: str
    chemistry: str
    derate_temp: float
    max_temp: float
    max_current_a: float
    temp: float | None = None
    plc_critical_temp_c: float = 50.0
    last_battery_update: float | None = None
    last_telemetry_timestamp: float | None = None
    stale_stop_published: bool = False
    telemetry_source: str = "unknown"
    telemetry_source_id: str = "unknown"
    data_quality: str = "UNKNOWN"
    sensor_readings: list = field(default_factory=list)
    sensor_faults: list = field(default_factory=list)
    quality_issues: list = field(default_factory=list)
    tick: int = 0
    last_result: object = None


def _finite_number(data, key, *, minimum=None, maximum=None, default=None):
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} must be a number")
    if not math.isfinite(value):
        raise ValueError(f"{key} must be finite")
    if minimum is not None and value < minimum:
        raise ValueError(f"{key} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{key} must be at most {maximum}")
    return float(value)


def _sanitize_diagnostics(value, field):
    if not isinstance(value, list) or len(value) > 128:
        return [], False
    expected = (
        ("sensor_id", "code", "detail")
        if field == "sensor_faults"
        else ("code", "field", "detail")
    )
    cleaned = []
    valid = True
    for item in value:
        if not isinstance(item, dict) or any(
            not isinstance(item.get(key), str) for key in expected
        ):
            valid = False
            continue
        cleaned.append({key: item[key][:240] for key in expected})
    return cleaned, valid


def _sanitize_sensor_readings(value):
    if not isinstance(value, list) or len(value) > 64:
        return [], False
    valid = True
    readings = []
    for item in value:
        if not isinstance(item, dict):
            valid = False
            continue
        sensor_id = item.get("sensor_id")
        quality = item.get("quality")
        unit = item.get("unit")
        temperature = item.get("temperature_c")
        codes = item.get("fault_codes", [])
        timestamp = item.get("timestamp")
        if (
            not isinstance(sensor_id, str)
            or not sensor_id
            or not isinstance(quality, str)
            or quality not in {"GOOD", "UNCERTAIN", "BAD", "NOT_AVAILABLE", "STALE"}
            or unit != "C"
            or (temperature is not None and (
                isinstance(temperature, bool)
                or not isinstance(temperature, (int, float))
                or not math.isfinite(temperature)
                or not -50 <= temperature <= 150
            ))
            or not isinstance(codes, list)
            or len(codes) > 16
            or any(not isinstance(code, str) for code in codes)
            or (timestamp is not None and (
                isinstance(timestamp, bool)
                or not isinstance(timestamp, (int, float))
                or not math.isfinite(timestamp)
                or timestamp < 0
            ))
        ):
            valid = False
            readings.append({
                "sensor_id": sensor_id[:64] if isinstance(sensor_id, str) else "unknown",
                "temperature_c": None,
                "unit": "C",
                "quality": "BAD",
                "fault_codes": ["INVALID_SENSOR_RECORD"],
                "timestamp": None,
            })
            continue
        readings.append({
            "sensor_id": sensor_id[:64],
            "temperature_c": float(temperature) if temperature is not None else None,
            "unit": unit,
            "quality": quality,
            "fault_codes": [code[:64] for code in codes],
            "timestamp": float(timestamp) if timestamp is not None else None,
        })
    return readings, valid


class RealMOSESEngine:
    def __init__(self, chemistry="NMC"):
        if chemistry not in CHEMISTRY_LIMITS:
            raise ValueError(f"unsupported battery chemistry: {chemistry}")
        self.default_chemistry = chemistry
        self.state_lock = threading.RLock()
        self.max_current_a = float(os.getenv("NECRO_BATTERY_MAX_CURRENT_A", "10"))
        if not math.isfinite(self.max_current_a) or self.max_current_a <= 0:
            raise ValueError("NECRO_BATTERY_MAX_CURRENT_A must be positive and finite")
        self.batteries = {}
        self.solar_max_current_a = None
        self.solar_updated_at = None
        self.hold_until = 0.0
        model_path = os.getenv(
            "NECRO_MOSES_MODEL",
            os.path.abspath(
                os.path.join(
                    os.path.dirname(__file__),
                    "..",
                    "models",
                    "upstream_moses_policy.json",
                )
            ),
        )
        self.optimizer = UpstreamMosesOptimizer.from_file(model_path)

        try:
            from hyperon import MeTTa
        except ImportError as exc:
            self.metta = None
            log.warning(
                "Hyperon bindings unavailable; using the Python safety gate "
                "and disabling MeTTa policy/proof checks: %s",
                exc,
            )
        else:
            self.metta = MeTTa()
            self._load_knowledge()

        import paho.mqtt.client as mqtt

        self.mq = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id="moses-real",
        )
        self.mq.on_connect = self._on_connect
        self.mq.on_message = self._on_message
        self.mq.connect(
            os.getenv("NECRO_MQTT_HOST", "localhost"),
            int(os.getenv("NECRO_MQTT_PORT", "1883")),
            60,
        )
        self.mq.loop_start()
        log.info(
            "Optimizer ready with default chemistry %s and max-current %.1fA",
            chemistry,
            self.max_current_a,
        )

    def _battery_state(self, battery_id):
        state = self.batteries.get(battery_id)
        if state is None:
            derate_temp, max_temp = CHEMISTRY_LIMITS[self.default_chemistry]
            state = BatteryState(
                battery_id=battery_id,
                chemistry=self.default_chemistry,
                derate_temp=derate_temp,
                max_temp=max_temp,
                max_current_a=self.max_current_a,
            )
            self.batteries[battery_id] = state
        return state

    @staticmethod
    def _battery_id_from_topic(topic):
        if not topic.startswith(BATTERY_TOPIC_PREFIX):
            return None
        parts = topic[len(BATTERY_TOPIC_PREFIX):].split("/")
        if (
            len(parts) != 2
            or parts[1] != "telemetry"
            or not IDENTIFIER_PATTERN.fullmatch(parts[0])
        ):
            return None
        return parts[0]

    def _load_knowledge(self):
        if self.metta is None:
            return
        knowledge = "\n".join(
            f'(= (derate-temp "{chemistry}") {limits[0]})\n'
            f'(= (max-temp "{chemistry}") {limits[1]})'
            for chemistry, limits in CHEMISTRY_LIMITS.items()
        )
        knowledge += """
(= (safety-status $temp $derate $critical)
   (if (< $temp $derate) "SAFE"
       (if (< $temp $critical) "DERATE" "CRITICAL")))
"""
        self.metta.run(knowledge)

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("MQTT connection failed: %s", reason_code)
            return
        client.subscribe(
            [
                (f"{BATTERY_TOPIC_PREFIX}+/telemetry", 1),
                (f"{SOLAR_TOPIC_PREFIX}+/telemetry", 1),
                ("necro-grid/demo/hold", 1),
            ]
        )
        log.info("Subscribed to battery, solar, and demo-control topics")

    def _current_limit(self, state):
        limit = min(state.max_current_a, self.max_current_a)
        if self.solar_updated_at is not None:
            if time.monotonic() - self.solar_updated_at > 30:
                return 0.0
            limit = min(limit, self.solar_max_current_a)
        return limit

    def _publish_setpoint(self, state, target, reason, predicted_temp=None):
        target = max(0.0, min(float(target), state.max_current_a))
        payload = {
            "battery_id": state.battery_id,
            "strategy": "UPSTREAM_MOSES_SIMULATION_POLICY",
            "reason": reason,
            "current_amps": round(target, 2),
            "current_int": int(round(target * 10)),
            "predicted_temperature_c": predicted_temp,
            "generation": state.tick,
            "timestamp": time.time(),
        }
        self.mq.publish(
            "necro-grid/moses/setpoint",
            json.dumps(payload),
            qos=1,
        )

    def _publish_ai_status(
        self,
        state,
        mode,
        reason,
        proposed_current_a,
        approved_current_a,
        predicted_temperature_c,
        policy_state,
        policy_engine,
    ):
        payload = {
            "battery_id": state.battery_id,
            "mode": mode,
            "reason": reason,
            "proposed_current_a": proposed_current_a,
            "approved_current_a": approved_current_a,
            "predicted_temperature_c": predicted_temperature_c,
            "policy_state": policy_state,
            "policy_engine": policy_engine,
            "optimizer_engine": getattr(
                self.optimizer,
                "engine_name",
                "PYTHON_MOSES_STYLE",
            ),
            "telemetry_source": state.telemetry_source,
            "telemetry_source_id": state.telemetry_source_id,
            "data_quality": state.data_quality,
            "sensor_readings": state.sensor_readings,
            "sensor_faults": state.sensor_faults,
            "quality_issues": state.quality_issues,
            "generation": state.tick,
            "telemetry_timestamp": state.last_telemetry_timestamp,
            "timestamp": time.time(),
        }
        self.mq.publish(AI_STATUS_TOPIC, json.dumps(payload), qos=1)

    def _assess_safety_state(self, state, derate_temp, critical_temp):
        python_state = (
            "CRITICAL"
            if state.temp >= critical_temp
            else "DERATE"
            if state.temp >= derate_temp
            else "SAFE"
        )
        if self.metta is None:
            return python_state, "PYTHON_FALLBACK", "MeTTa unavailable"

        query = f"!(safety-status {state.temp} {derate_temp} {critical_temp})"
        try:
            result = self.metta.run(query)
        except (RuntimeError, ValueError) as exc:
            log.error("MeTTa safety evaluation failed: %s", exc)
            return "UNKNOWN", "METTA", f"MeTTa evaluation failed: {exc}"

        metta_value = self._first_metta_value(result)
        if metta_value is None:
            return "UNKNOWN", "METTA", "MeTTa returned no safety state"
        metta_state = metta_value.upper()
        if metta_state not in {"SAFE", "DERATE", "CRITICAL"}:
            return "UNKNOWN", "METTA", "MeTTa returned an invalid safety state"
        if metta_state != python_state:
            return (
                "CONFLICT",
                "METTA+PYTHON",
                f"Safety disagreement: MeTTa={metta_state}, Python={python_state}",
            )
        return metta_state, "METTA+PYTHON", "MeTTa and Python checks agree"

    @staticmethod
    def _first_metta_value(result):
        if not result:
            return None
        value = result[0]
        while isinstance(value, (list, tuple)) and len(value) == 1:
            value = value[0]
        if value is None:
            return None
        return str(value).strip('"')

    def _assert_proof(self, state, value):
        if self.metta is None:
            return "MeTTa proof storage disabled"
        self.metta.run(
            f'(= (evolved-strategy "{state.battery_id}") {value})'
        )
        result = self.metta.run(
            f'!(evolved-strategy "{state.battery_id}")'
        )
        return self._first_metta_value(result) or "unavailable"

    def _evolve(self, state):
        if state.temp is None:
            return
        state.tick += 1
        critical_temp = min(state.max_temp, state.plc_critical_temp_c)
        derate_temp = min(state.derate_temp, critical_temp - 0.1)
        policy_state, policy_engine, policy_detail = self._assess_safety_state(
            state, derate_temp, critical_temp
        )
        if policy_state in {"CRITICAL", "UNKNOWN", "CONFLICT"}:
            state.last_result = None
            reason = (
                "CRITICAL_TEMPERATURE"
                if policy_state == "CRITICAL"
                else "SAFETY_POLICY_UNAVAILABLE"
                if policy_state == "UNKNOWN"
                else "SAFETY_POLICY_DISAGREEMENT"
            )
            self._publish_setpoint(state, 0.0, reason, state.temp)
            self._publish_ai_status(
                state,
                "SAFE_HOLD",
                reason,
                None,
                0.0,
                state.temp,
                policy_state,
                policy_engine,
            )
            log.warning("%s: %s; charging halted", reason, policy_detail)
            return

        limit = self._current_limit(state)
        if limit <= 0:
            state.last_result = None
            self._publish_setpoint(
                state, 0.0, "NO_AVAILABLE_CURRENT_LIMIT", state.temp
            )
            self._publish_ai_status(
                state,
                "SAFE_HOLD",
                "NO_AVAILABLE_CURRENT_LIMIT",
                None,
                0.0,
                state.temp,
                policy_state,
                policy_engine,
            )
            return

        try:
            result = self.optimizer.optimize(
                temperature_c=state.temp,
                derate_temp_c=derate_temp,
                max_temp_c=critical_temp,
                current_limit_a=limit,
            )
        except MosesPolicyError as exc:
            state.last_result = None
            reason = "UPSTREAM_MOSES_EVALUATION_FAILED"
            self._publish_setpoint(state, 0.0, reason, state.temp)
            self._publish_ai_status(
                state,
                "SAFE_HOLD",
                reason,
                None,
                0.0,
                state.temp,
                policy_state,
                policy_engine,
            )
            log.error("Upstream MOSES policy evaluation failed: %s", exc)
            return
        state.last_result = result
        proposed = result.target_current_a
        accepted = proposed
        predicted_temperature = result.predicted_temperature_c
        reason = "THERMAL_DERATE" if policy_state == "DERATE" else "EVOLVED"
        mode = "DERATE" if policy_state == "DERATE" else "ACTIVE"
        valid_proposal = (
            not isinstance(proposed, bool)
            and isinstance(proposed, (int, float))
            and math.isfinite(proposed)
        )
        valid_prediction = (
            not isinstance(predicted_temperature, bool)
            and isinstance(predicted_temperature, (int, float))
            and math.isfinite(predicted_temperature)
        )
        invalid_proposal = (
            not valid_proposal
            or proposed < 0
            or proposed > limit
            or not valid_prediction
            or predicted_temperature >= critical_temp
            or (
                policy_state == "SAFE"
                and predicted_temperature >= derate_temp
            )
        )
        if invalid_proposal:
            accepted = 0.0
            mode = "SAFE_HOLD"
            reason = "OPTIMIZER_PROPOSAL_REJECTED"

        reported_proposal = proposed if valid_proposal else None
        reported_prediction = (
            predicted_temperature
            if valid_prediction
            else None
        )
        proof = self._assert_proof(state, accepted)
        self._publish_setpoint(
            state,
            accepted,
            reason,
            reported_prediction,
        )
        self._publish_ai_status(
            state,
            mode,
            reason,
            reported_proposal,
            accepted,
            reported_prediction,
            policy_state,
            policy_engine,
        )
        predicted_display = (
            f"{reported_prediction:.2f}C"
            if reported_prediction is not None
            else "invalid"
        )
        log.info(
            "tick#%d | battery=%s temp=%.1fC | target=%.2fA | "
            "predicted=%s | optimizer=%s | AtomSpace=%s",
            state.tick,
            state.battery_id,
            state.temp,
            accepted,
            predicted_display,
            getattr(self.optimizer, "engine_name", "PYTHON_MOSES_STYLE"),
            proof,
        )

    def _on_message(self, client, userdata, message):
        with self.state_lock:
            self._handle_message(client, userdata, message)

    def _handle_message(self, client, userdata, message):
        topic_battery_id = self._battery_id_from_topic(message.topic)
        try:
            data = json.loads(message.payload.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("MQTT payload must be a JSON object")
            if message.topic == "necro-grid/demo/hold":
                seconds = _finite_number(data, "seconds", minimum=0, default=15)
                self.hold_until = time.monotonic() + min(seconds, 300.0)
                for state in self.batteries.values():
                    self._publish_ai_status(
                        state,
                        "PAUSED",
                        "DEMO_HOLD",
                        None,
                        None,
                        state.temp,
                        "PAUSED",
                        "MOSES",
                    )
                log.info("Demo hold engaged for %.1fs", seconds)
                return
            if message.topic.startswith(SOLAR_TOPIC_PREFIX):
                self.solar_max_current_a = _finite_number(
                    data, "max_charge_current_a", minimum=0
                )
                self.solar_updated_at = time.monotonic()
                if time.monotonic() >= self.hold_until:
                    for state in self.batteries.values():
                        if state.temp is not None:
                            self._evolve(state)
                return
            if topic_battery_id is None:
                log.warning("Ignoring unrecognized topic %s", message.topic)
                return
            battery_id = data.get("battery_id")
            if battery_id != topic_battery_id:
                raise ValueError(
                    "battery_id must match the battery ID in the telemetry topic"
                )
            state = self._battery_state(topic_battery_id)
            source_type = data.get("source_type", "sim")
            data_quality = data.get(
                "data_quality",
                "GOOD" if source_type == "sim" else "BAD",
            )
            if source_type not in {"sim", "bms"}:
                data_quality = "BAD"
                source_type = "unknown"
            if data_quality not in {"GOOD", "DEGRADED", "BAD", "STALE"}:
                data_quality = "BAD"

            state.telemetry_source = source_type
            source_id = data.get("source_id", "unknown")
            source_id_valid = isinstance(source_id, str) and bool(source_id)
            if not source_id_valid:
                source_id = "unknown"
                data_quality = "BAD"
            state.telemetry_source_id = source_id[:64]
            state.data_quality = data_quality

            state.sensor_readings, readings_valid = _sanitize_sensor_readings(
                data.get("sensor_readings", [])
            )
            state.sensor_faults, faults_valid = _sanitize_diagnostics(
                data.get("sensor_faults", []), "sensor_faults"
            )
            state.quality_issues, issues_valid = _sanitize_diagnostics(
                data.get("quality_issues", []), "quality_issues"
            )
            if not readings_valid or not faults_valid or not issues_valid:
                state.data_quality = "BAD"
                state.quality_issues.append({
                    "code": "INVALID_TELEMETRY_DIAGNOSTICS",
                    "field": "sensor_metadata",
                    "detail": "Sensor readings or diagnostic entries failed schema validation",
                })
            if not source_id_valid:
                state.data_quality = "BAD"
                state.quality_issues.append({
                    "code": "INVALID_SOURCE_ID",
                    "field": "source_id",
                    "detail": "Telemetry source ID must be a non-empty string",
                })

            if source_type == "bms":
                if not state.sensor_readings:
                    state.data_quality = "BAD"
                    state.quality_issues.append({
                        "code": "NO_SENSOR_READINGS",
                        "field": "sensor_readings",
                        "detail": "BMS telemetry contained no sensor readings",
                    })
                if data.get("critical_temp_c") is None:
                    state.data_quality = "BAD"
                    state.quality_issues.append({
                        "code": "MISSING_CRITICAL_TEMPERATURE",
                        "field": "critical_temp_c",
                        "detail": "BMS telemetry has no configured critical temperature",
                    })
            state.quality_issues = state.quality_issues[:128]
            good_readings = [
                reading
                for reading in state.sensor_readings
                if reading["quality"] == "GOOD"
                and reading["temperature_c"] is not None
                and not reading["fault_codes"]
            ]
            has_untrusted_readings = any(
                reading["quality"] != "GOOD" or reading["fault_codes"]
                for reading in state.sensor_readings
            )
            if state.data_quality == "GOOD" and (
                state.sensor_faults or state.quality_issues or has_untrusted_readings
            ):
                state.data_quality = "DEGRADED" if good_readings else "BAD"

            timestamp = data.get(
                "timestamp",
                time.time() if source_type == "sim" else None,
            )
            if (
                isinstance(timestamp, bool)
                or not isinstance(timestamp, (int, float))
                or not math.isfinite(timestamp)
                or timestamp < 0
            ):
                timestamp = time.time()
                state.data_quality = "BAD"
                state.quality_issues.append({
                    "code": "INVALID_TIMESTAMP",
                    "field": "timestamp",
                    "detail": "Telemetry timestamp was invalid",
                })
            state.last_telemetry_timestamp = float(timestamp)
            state.last_battery_update = time.monotonic()
            state.stale_stop_published = False
            now = time.time()
            telemetry_age = max(0.0, now - state.last_telemetry_timestamp)
            if state.last_telemetry_timestamp > now + 5.0:
                state.data_quality = "BAD"
                state.quality_issues.append({
                    "code": "FUTURE_TIMESTAMP",
                    "field": "timestamp",
                    "detail": "Telemetry timestamp is in the future",
                })
            if telemetry_age > BATTERY_TELEMETRY_TIMEOUT_SECONDS:
                state.data_quality = "STALE"
                state.quality_issues.append({
                    "code": "STALE_BATTERY_TELEMETRY",
                    "field": "timestamp",
                    "detail": "Battery telemetry timestamp exceeded the freshness limit",
                })

            raw_temperature = data.get("temperature_c")
            if raw_temperature is None:
                state.temp = None
            else:
                try:
                    state.temp = _finite_number(
                        {"temperature_c": raw_temperature},
                        "temperature_c",
                        minimum=-50,
                        maximum=150,
                    )
                except ValueError:
                    state.temp = None
                    state.data_quality = "BAD"
                    state.quality_issues.append({
                        "code": "INVALID_TEMPERATURE",
                        "field": "temperature_c",
                        "detail": "Aggregate temperature was not a finite Celsius value",
                    })

            state.quality_issues = state.quality_issues[:128]
            if state.data_quality != "GOOD":
                state.last_result = None
                reason = {
                    "DEGRADED": "SENSOR_DATA_DEGRADED",
                    "STALE": "SENSOR_DATA_STALE",
                }.get(state.data_quality, "SENSOR_DATA_BAD")
                if telemetry_age > BATTERY_TELEMETRY_TIMEOUT_SECONDS:
                    reason = "STALE_BATTERY_TELEMETRY"
                self._publish_setpoint(state, 0.0, reason, state.temp)
                self._publish_ai_status(
                    state,
                    "SAFE_HOLD",
                    reason,
                    None,
                    0.0,
                    state.temp,
                    "SENSOR_DATA_UNTRUSTED",
                    "DATA_QUALITY",
                )
                log.warning(
                    "%s: source=%s faults=%s issues=%s; charging halted",
                    reason,
                    state.telemetry_source,
                    state.sensor_faults,
                    state.quality_issues,
                )
                if telemetry_age > BATTERY_TELEMETRY_TIMEOUT_SECONDS:
                    state.stale_stop_published = True
                return

            chemistry = data.get("chemistry", state.chemistry)
            if not isinstance(chemistry, str) or chemistry not in CHEMISTRY_LIMITS:
                raise ValueError(f"unsupported battery chemistry: {chemistry}")
            state.chemistry = chemistry
            state.derate_temp, state.max_temp = CHEMISTRY_LIMITS[chemistry]
            if state.temp is None:
                raise ValueError("good-quality telemetry is missing temperature_c")
            state.plc_critical_temp_c = _finite_number(
                data,
                "critical_temp_c",
                minimum=1,
                maximum=150,
                default=data.get(
                    "plc_critical_temp_c", state.plc_critical_temp_c
                ),
            )
            state.max_current_a = min(
                self.max_current_a,
                _finite_number(
                    data,
                    "max_current_a",
                    minimum=0,
                    default=self.max_current_a,
                ),
            )
            overtemp_alarm = data.get("overtemp_alarm", False)
            if not isinstance(overtemp_alarm, bool):
                raise ValueError("overtemp_alarm must be a boolean")
            comm_lost = data.get("comm_lost", False)
            if not isinstance(comm_lost, bool):
                raise ValueError("comm_lost must be a boolean")
            if overtemp_alarm:
                state.last_result = None
                self._publish_setpoint(
                    state, 0.0, "PLC_OVERTEMP_ALARM", state.temp
                )
                self._publish_ai_status(
                    state,
                    "SAFE_HOLD",
                    "PLC_OVERTEMP_ALARM",
                    None,
                    0.0,
                    state.temp,
                    "CRITICAL",
                    "PLC",
                )
                return
            if comm_lost:
                state.last_result = None
                self._publish_setpoint(
                    state, 0.0, "PLC_COMMUNICATION_ALARM", state.temp
                )
                self._publish_ai_status(
                    state,
                    "SAFE_HOLD",
                    "PLC_COMMUNICATION_ALARM",
                    None,
                    0.0,
                    state.temp,
                    "COMM_LOST",
                    "PLC",
                )
                return
            if time.monotonic() >= self.hold_until:
                self._evolve(state)
            else:
                self._publish_ai_status(
                    state,
                    "PAUSED",
                    "DEMO_HOLD",
                    None,
                    None,
                    state.temp,
                    "PAUSED",
                    "MOSES",
                )
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError, TypeError) as exc:
            log.warning("Discarding invalid MQTT telemetry: %s", exc)
            if topic_battery_id is not None:
                state = self._battery_state(topic_battery_id)
                state.last_result = None
                state.telemetry_source = "unknown"
                state.data_quality = "BAD"
                state.temp = None
                state.sensor_readings = []
                state.sensor_faults = [{
                    "sensor_id": "unknown",
                    "code": "INVALID_BATTERY_TELEMETRY",
                    "detail": str(exc)[:240],
                }]
                state.quality_issues = [{
                    "code": "INVALID_BATTERY_TELEMETRY",
                    "field": "payload",
                    "detail": str(exc)[:240],
                }]
                state.last_battery_update = time.monotonic()
                state.last_telemetry_timestamp = time.time()
                state.stale_stop_published = False
                self._publish_setpoint(
                    state, 0.0, "INVALID_BATTERY_TELEMETRY"
                )
                self._publish_ai_status(
                    state,
                    "SAFE_HOLD",
                    "INVALID_BATTERY_TELEMETRY",
                    None,
                    0.0,
                    None,
                    "SENSOR_DATA_UNTRUSTED",
                    "DATA_QUALITY",
                )

    def check_stale_telemetry(
        self,
        timeout=BATTERY_TELEMETRY_TIMEOUT_SECONDS,
    ):
        with self.state_lock:
            now = time.monotonic()
            for state in self.batteries.values():
                if (
                    state.last_battery_update is not None
                    and now - state.last_battery_update > timeout
                    and not state.stale_stop_published
                ):
                    self._publish_setpoint(
                        state, 0.0, "STALE_BATTERY_TELEMETRY"
                    )
                    state.stale_stop_published = True
                    self._publish_ai_status(
                        state,
                        "SAFE_HOLD",
                        "STALE_BATTERY_TELEMETRY",
                        None,
                        0.0,
                        state.temp,
                        "UNKNOWN",
                        "WATCHDOG",
                    )
                    log.error(
                        "Battery %s telemetry stale; charging setpoint set to zero",
                        state.battery_id,
                    )


def main():
    engine = RealMOSESEngine()
    try:
        while True:
            engine.check_stale_telemetry()
            time.sleep(1)
    except KeyboardInterrupt:
        engine.mq.loop_stop()
        engine.mq.disconnect()
        log.info("Stopped cleanly.")


if __name__ == "__main__":
    main()
