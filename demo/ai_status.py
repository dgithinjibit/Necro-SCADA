import math
import re
import threading
import time

BATTERY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class AIDecisionStore:
    def __init__(self, stale_after_seconds=10.0):
        if not math.isfinite(stale_after_seconds) or stale_after_seconds <= 0:
            raise ValueError("stale_after_seconds must be positive and finite")
        self.stale_after_seconds = stale_after_seconds
        self._lock = threading.Lock()
        self._connected = False
        self._connection_error = "AI status broker has not connected"
        self._connected_at = None
        self._decisions = {}
        self._received_at = {}
        self._latest_battery_id = None

    def set_connection(self, connected, error=None):
        if not isinstance(connected, bool):
            raise ValueError("connected must be a boolean")
        if error is not None and not isinstance(error, str):
            raise ValueError("error must be a string or None")
        with self._lock:
            self._connected = connected
            self._connection_error = error
            self._connected_at = time.monotonic() if connected else None

    def update(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("AI status payload must be an object")

        mode = payload.get("mode")
        reason = payload.get("reason")
        battery_id = payload.get("battery_id")
        if not isinstance(mode, str) or mode not in {
            "ACTIVE",
            "DERATE",
            "SAFE_HOLD",
            "PAUSED",
        }:
            raise ValueError("AI status mode is invalid")
        if not isinstance(reason, str) or not reason:
            raise ValueError("AI status reason must be a non-empty string")
        if not isinstance(battery_id, str) or not BATTERY_ID_PATTERN.fullmatch(
            battery_id
        ):
            raise ValueError("battery_id is invalid")

        decision = {
            "mode": mode,
            "reason": reason,
            "battery_id": battery_id,
            "policy_state": payload.get("policy_state"),
            "policy_engine": payload.get("policy_engine"),
            "optimizer_engine": payload.get("optimizer_engine"),
            "telemetry_source": payload.get("telemetry_source", "unknown"),
            "telemetry_source_id": payload.get("telemetry_source_id", "unknown"),
            "data_quality": payload.get("data_quality", "UNKNOWN"),
            "sensor_readings": self._sensor_readings(payload.get("sensor_readings", [])),
            "sensor_faults": self._diagnostics(payload.get("sensor_faults", []), "sensor_faults"),
            "quality_issues": self._diagnostics(payload.get("quality_issues", []), "quality_issues"),
            "generation": payload.get("generation"),
            "proposed_current_a": self._optional_number(
                payload, "proposed_current_a", minimum=0
            ),
            "approved_current_a": self._optional_number(
                payload, "approved_current_a", minimum=0
            ),
            "predicted_temperature_c": self._optional_number(
                payload, "predicted_temperature_c"
            ),
            "telemetry_timestamp": self._optional_number(
                payload, "telemetry_timestamp", minimum=0
            ),
            "timestamp": self._number(payload, "timestamp", minimum=0),
        }
        if decision["policy_state"] is not None and not isinstance(
            decision["policy_state"], str
        ):
            raise ValueError("policy_state must be a string or None")
        if decision["policy_engine"] is not None and not isinstance(
            decision["policy_engine"], str
        ):
            raise ValueError("policy_engine must be a string or None")
        if decision["optimizer_engine"] is not None and not isinstance(
            decision["optimizer_engine"], str
        ):
            raise ValueError("optimizer_engine must be a string or None")
        if not isinstance(decision["telemetry_source"], str) or decision[
            "telemetry_source"
        ] not in {"sim", "bms", "unknown"}:
            raise ValueError("telemetry_source is invalid")
        if not isinstance(decision["telemetry_source_id"], str):
            raise ValueError("telemetry_source_id must be a string")
        decision["telemetry_source_id"] = decision["telemetry_source_id"][:64]
        if not isinstance(decision["data_quality"], str) or decision["data_quality"] not in {
            "GOOD",
            "DEGRADED",
            "BAD",
            "STALE",
            "UNKNOWN",
        }:
            raise ValueError("data_quality is invalid")
        generation = decision["generation"]
        if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
            raise ValueError("generation must be a non-negative integer")

        with self._lock:
            self._decisions[battery_id] = decision
            self._received_at[battery_id] = time.monotonic()
            self._latest_battery_id = battery_id

    def snapshot(
        self,
        *,
        battery_id=None,
        now_monotonic=None,
        now_epoch=None,
    ):
        monotonic_now = time.monotonic() if now_monotonic is None else now_monotonic
        epoch_now = time.time() if now_epoch is None else now_epoch
        with self._lock:
            selected_battery_id = (
                self._latest_battery_id if battery_id is None else battery_id
            )
            stored_decision = self._decisions.get(selected_battery_id)
            decision = (
                None if stored_decision is None else dict(stored_decision)
            )
            received_at = self._received_at.get(selected_battery_id)
            connected = self._connected
            connection_error = self._connection_error
            connected_at = self._connected_at

        if decision is None:
            waiting_age = (
                None
                if not connected or connected_at is None
                else max(0.0, monotonic_now - connected_at)
            )
            waiting_too_long = (
                waiting_age is not None
                and waiting_age > self.stale_after_seconds
            )
            if not connected:
                mode = "OFFLINE"
                reason = connection_error or "AI status broker is offline"
            elif waiting_too_long:
                mode = "STALE"
                reason = "No AI decision received"
            else:
                mode = "WAITING"
                reason = "Waiting for the first AI decision"
            return {
                "mode": mode,
                "reason": reason,
                "decision_age_seconds": waiting_age,
                "telemetry_age_seconds": None,
                "last_mode": None,
                "decision": None,
                "battery_id": selected_battery_id,
            }

        age = max(0.0, monotonic_now - received_at)
        input_timestamp = decision["telemetry_timestamp"]
        telemetry_age = (
            None
            if input_timestamp is None
            else max(0.0, epoch_now - input_timestamp)
        )
        if not connected:
            mode = "OFFLINE"
            reason = connection_error or "AI status broker is offline"
        elif age > self.stale_after_seconds:
            mode = "STALE"
            reason = "No fresh AI decision received"
        else:
            mode = decision["mode"]
            reason = decision["reason"]

        return {
            "mode": mode,
            "reason": reason,
            "decision_age_seconds": age,
            "telemetry_age_seconds": telemetry_age,
            "last_mode": decision["mode"],
            "decision": decision,
            "battery_id": selected_battery_id,
        }

    @staticmethod
    def _optional_number(payload, key, *, minimum=None):
        if key not in payload or payload[key] is None:
            return None
        return AIDecisionStore._number(payload, key, minimum=minimum)

    @staticmethod
    def _number(payload, key, *, minimum=None):
        value = payload.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key} must be a number")
        if not math.isfinite(value):
            raise ValueError(f"{key} must be finite")
        if minimum is not None and value < minimum:
            raise ValueError(f"{key} must be at least {minimum}")
        return float(value)

    @staticmethod
    def _sensor_readings(value):
        if not isinstance(value, list) or len(value) > 64:
            raise ValueError("sensor_readings must be a list of at most 64 items")
        readings = []
        for reading in value:
            if not isinstance(reading, dict):
                raise ValueError("sensor reading must be an object")
            sensor_id = reading.get("sensor_id")
            quality = reading.get("quality")
            unit = reading.get("unit")
            if not isinstance(sensor_id, str) or not sensor_id:
                raise ValueError("sensor_id must be a non-empty string")
            if not isinstance(quality, str) or quality not in {
                "GOOD",
                "UNCERTAIN",
                "BAD",
                "NOT_AVAILABLE",
                "STALE",
            }:
                raise ValueError("sensor quality is invalid")
            if unit != "C":
                raise ValueError("sensor temperature unit must be C")
            temperature = reading.get("temperature_c")
            if temperature is not None:
                temperature = AIDecisionStore._number(
                    {"temperature_c": temperature},
                    "temperature_c",
                    minimum=-50,
                )
                if temperature > 150:
                    raise ValueError("temperature_c must be at most 150")
            codes = reading.get("fault_codes", [])
            if not isinstance(codes, list) or len(codes) > 16 or any(
                not isinstance(code, str) for code in codes
            ):
                raise ValueError("fault_codes must be a list of at most 16 strings")
            timestamp = reading.get("timestamp")
            if timestamp is not None:
                timestamp = AIDecisionStore._number(
                    {"timestamp": timestamp}, "timestamp", minimum=0
                )
            readings.append({
                "sensor_id": sensor_id[:64],
                "temperature_c": temperature,
                "unit": unit,
                "quality": quality,
                "fault_codes": [code[:64] for code in codes],
                "timestamp": timestamp,
            })
        return readings

    @staticmethod
    def _diagnostics(value, field):
        if not isinstance(value, list) or len(value) > 128:
            raise ValueError(f"{field} must be a list of at most 128 items")
        diagnostics = []
        required = ("sensor_id", "code", "detail") if field == "sensor_faults" else (
            "code",
            "field",
            "detail",
        )
        for item in value:
            if not isinstance(item, dict) or any(
                not isinstance(item.get(key), str) for key in required
            ):
                raise ValueError(f"{field} entries have an invalid shape")
            diagnostics.append({
                key: item[key][:240]
                for key in required
            })
        return diagnostics
