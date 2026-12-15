"""MQTT edge adapter that turns PLC telemetry into a battery state message."""
import json
import logging
import math
import os
import re
import time

from agents.mqtt_support import start_mqtt_client

log = logging.getLogger("battery-agent")
CHEMISTRIES = {"NMC", "LFP", "LeadAcid"}
IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DATA_QUALITIES = {"GOOD", "DEGRADED", "BAD", "STALE"}
SENSOR_QUALITIES = {"GOOD", "UNCERTAIN", "BAD", "NOT_AVAILABLE", "STALE"}


def _number(payload, key, *, minimum=None, maximum=None, default=None):
    value = payload.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} must be a number")
    if not math.isfinite(value):
        raise ValueError(f"{key} must be finite")
    if minimum is not None and value < minimum:
        raise ValueError(f"{key} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{key} must be at most {maximum}")
    return float(value)


def _boolean(payload, key):
    value = payload.get(key, False)
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be a boolean")
    return value


def normalize_battery_telemetry(
    payload,
    battery_id,
    chemistry,
    max_current_a,
    source_type="sim",
):
    if not isinstance(payload, dict):
        raise ValueError("telemetry must be a JSON object")
    if not isinstance(battery_id, str) or not IDENTIFIER_PATTERN.fullmatch(battery_id):
        raise ValueError("battery_id must contain only letters, digits, '_' or '-'")
    if not isinstance(chemistry, str) or chemistry not in CHEMISTRIES:
        raise ValueError(f"unsupported battery chemistry: {chemistry}")
    if source_type not in {"sim", "bms"}:
        raise ValueError("source_type must be 'sim' or 'bms'")

    quality_issues = []
    sensor_faults = []
    if source_type == "bms":
        data_quality = payload.get("data_quality")
        if not isinstance(data_quality, str) or data_quality not in DATA_QUALITIES:
            data_quality = "BAD"
            quality_issues.append({
                "code": "INVALID_DATA_QUALITY",
                "field": "data_quality",
                "detail": "BMS data quality is missing or unsupported",
            })

        sensor_readings = payload.get("sensor_readings")
        if not isinstance(sensor_readings, list) or len(sensor_readings) > 64:
            sensor_readings = []
            data_quality = "BAD"
            quality_issues.append({
                "code": "INVALID_SENSOR_READINGS",
                "field": "sensor_readings",
                "detail": "Expected a list of at most 64 sensor readings",
            })

        normalized_readings = []
        for reading in sensor_readings:
            if not isinstance(reading, dict):
                data_quality = "BAD"
                quality_issues.append({
                    "code": "INVALID_SENSOR_RECORD",
                    "field": "sensor_readings",
                    "detail": "Sensor reading must be an object",
                })
                continue
            sensor_id = reading.get("sensor_id")
            quality = reading.get("quality")
            temperature_value = reading.get("temperature_c")
            codes = reading.get("fault_codes", [])
            if (
                not isinstance(sensor_id, str)
                or not IDENTIFIER_PATTERN.fullmatch(sensor_id)
                or not isinstance(quality, str)
                or quality not in SENSOR_QUALITIES
                or not isinstance(codes, list)
                or any(not isinstance(code, str) for code in codes)
            ):
                data_quality = "BAD"
                quality_issues.append({
                    "code": "INVALID_SENSOR_RECORD",
                    "field": "sensor_readings",
                    "detail": "Sensor identity, quality, or fault codes are invalid",
                })
                continue
            unit = reading.get("unit")
            if not isinstance(unit, str) or unit not in {"C", "°C"}:
                quality = "BAD"
                codes = [*codes, "INVALID_UNIT"]
            sensor_timestamp = reading.get("timestamp")
            if sensor_timestamp is None:
                sensor_timestamp = 0.0
                quality = "BAD"
                codes = [*codes, "MISSING_SENSOR_TIMESTAMP"]
            else:
                try:
                    sensor_timestamp = _number(
                        {"timestamp": sensor_timestamp},
                        "timestamp",
                        minimum=0,
                    )
                except ValueError:
                    sensor_timestamp = 0.0
                    quality = "BAD"
                    codes = [*codes, "INVALID_SENSOR_TIMESTAMP"]
            if temperature_value is not None:
                try:
                    temperature_value = _number(
                        {"temperature_c": temperature_value},
                        "temperature_c",
                        minimum=-50,
                        maximum=150,
                    )
                except ValueError:
                    temperature_value = None
                    quality = "BAD"
                    codes = [*codes, "INVALID_VALUE"]
                    data_quality = "BAD"
            if quality == "GOOD" and (temperature_value is None or codes):
                quality = "BAD"
                data_quality = "DEGRADED" if any(
                    item.get("quality") == "GOOD"
                    for item in normalized_readings
                ) else "BAD"
            normalized_readings.append({
                "sensor_id": sensor_id,
                "temperature_c": temperature_value,
                "unit": "C",
                "quality": quality,
                "fault_codes": list(dict.fromkeys(codes))[:16],
                "timestamp": sensor_timestamp,
            })
            for code in normalized_readings[-1]["fault_codes"]:
                sensor_faults.append({
                    "sensor_id": sensor_id,
                    "code": code,
                    "detail": "BMS or adapter reported a sensor fault",
                })

        raw_faults = payload.get("sensor_faults", [])
        if not isinstance(raw_faults, list):
            raw_faults = []
            data_quality = "BAD"
            quality_issues.append({
                "code": "INVALID_SENSOR_FAULTS",
                "field": "sensor_faults",
                "detail": "Sensor faults must be a list",
            })
        for fault in raw_faults[:128]:
            if (
                isinstance(fault, dict)
                and isinstance(fault.get("sensor_id"), str)
                and isinstance(fault.get("code"), str)
                and isinstance(fault.get("detail", ""), str)
            ):
                sensor_faults.append({
                    "sensor_id": fault["sensor_id"][:64],
                    "code": fault["code"][:64],
                    "detail": fault.get("detail", "")[:240],
                })
            else:
                data_quality = "BAD"
                quality_issues.append({
                    "code": "INVALID_SENSOR_FAULT",
                    "field": "sensor_faults",
                    "detail": "Fault entries must contain sensor_id and code strings",
                })

        raw_issues = payload.get("quality_issues", [])
        if not isinstance(raw_issues, list):
            raw_issues = []
            data_quality = "BAD"
            quality_issues.append({
                "code": "INVALID_QUALITY_ISSUES",
                "field": "quality_issues",
                "detail": "Quality issues must be a list",
            })
        for issue in raw_issues[:128]:
            if (
                isinstance(issue, dict)
                and isinstance(issue.get("code"), str)
                and isinstance(issue.get("field"), str)
                and isinstance(issue.get("detail", ""), str)
            ):
                quality_issues.append({
                    "code": issue["code"][:64],
                    "field": issue["field"][:64],
                    "detail": issue.get("detail", "")[:240],
                })
            else:
                data_quality = "BAD"
                quality_issues.append({
                    "code": "INVALID_QUALITY_ISSUE",
                    "field": "quality_issues",
                    "detail": "Quality issue entries must contain code, field, and detail strings",
                })

        good_temperatures = [
            reading["temperature_c"]
            for reading in normalized_readings
            if reading["quality"] == "GOOD"
            and reading["temperature_c"] is not None
            and not reading["fault_codes"]
        ]
        temperature = payload.get("temperature_c")
        if temperature is not None:
            try:
                temperature = _number(
                    {"temperature_c": temperature},
                    "temperature_c",
                    minimum=-50,
                    maximum=150,
                )
            except ValueError:
                temperature = None
                data_quality = "BAD"
                quality_issues.append({
                    "code": "INVALID_AGGREGATE_TEMPERATURE",
                    "field": "temperature_c",
                    "detail": "Aggregate temperature must be a finite value in Celsius",
                })
        if not good_temperatures:
            temperature = None
            if data_quality == "GOOD":
                data_quality = "BAD"
                quality_issues.append({
                    "code": "NO_USABLE_TEMPERATURE",
                    "field": "sensor_readings",
                    "detail": "No good temperature sensors are available",
                })
        elif temperature is None:
            temperature = max(good_temperatures)
        elif temperature != max(good_temperatures):
            data_quality = "BAD"
            quality_issues.append({
                "code": "AGGREGATE_MISMATCH",
                "field": "temperature_c",
                "detail": "Aggregate temperature did not match the hottest good sensor",
            })
        if data_quality == "GOOD" and (
            sensor_faults
            or quality_issues
            or any(reading["quality"] != "GOOD" for reading in normalized_readings)
        ):
            data_quality = "DEGRADED" if good_temperatures else "BAD"

        actual_current = payload.get("actual_current_a")
        if actual_current is not None:
            actual_current = _number(
                {"actual_current_a": actual_current},
                "actual_current_a",
                minimum=0,
            )
        effective_target = payload.get("effective_target_a")
        if effective_target is not None:
            effective_target = _number(
                {"effective_target_a": effective_target},
                "effective_target_a",
                minimum=0,
            )
        temperature_sensors = normalized_readings
        source_id = payload.get("source_id", "bms-gateway")
        if not isinstance(source_id, str) or not source_id:
            source_id = "unknown"
            data_quality = "BAD"
            quality_issues.append({
                "code": "INVALID_SOURCE_ID",
                "field": "source_id",
                "detail": "BMS source ID must be a non-empty string",
            })
        critical_temp = payload.get("critical_temp_c")
        if critical_temp is None:
            critical_temp = 150.0
            data_quality = "BAD"
            quality_issues.append({
                "code": "MISSING_CRITICAL_TEMPERATURE",
                "field": "critical_temp_c",
                "detail": "Configured BMS critical temperature is required",
            })
        else:
            critical_temp = _number(
                {"critical_temp_c": critical_temp},
                "critical_temp_c",
                minimum=1,
                maximum=150,
            )
    else:
        temperature = _number(payload, "temperature_c", minimum=-50, maximum=150)
        actual_current = _number(payload, "actual_current_a", minimum=0, default=0.0)
        effective_target = _number(payload, "effective_target_a", minimum=0, default=0.0)
        data_quality = "GOOD"
        temperature_sensors = [{
            "sensor_id": "simulated-plc-temperature",
            "temperature_c": temperature,
            "unit": "C",
            "quality": "GOOD",
            "fault_codes": [],
            "timestamp": payload.get("timestamp", time.time()),
        }]
        source_id = "soft-plc"
        critical_temp = None

    timestamp = _number(payload, "timestamp", minimum=0, default=time.time())
    plc_max_current = _number(
        payload,
        "max_current_a",
        minimum=0,
        default=max_current_a,
    )
    plc_critical_temp = _number(
        payload,
        "plc_critical_temp_c",
        minimum=1,
        maximum=150,
        default=150.0,
    )
    max_current_a = _number(
        {"max_current_a": max_current_a},
        "max_current_a",
        minimum=0,
    )
    result = {
        "battery_id": battery_id,
        "chemistry": chemistry,
        "temperature_c": temperature,
        "actual_current_a": actual_current,
        "effective_target_a": effective_target,
        "max_current_a": min(max_current_a, plc_max_current),
        "plc_critical_temp_c": plc_critical_temp,
        "clamp_alarm": _boolean(payload, "clamp_alarm"),
        "overtemp_alarm": _boolean(payload, "overtemp_alarm"),
        "comm_lost": _boolean(payload, "comm_lost"),
        "timestamp": timestamp,
        "source_type": source_type,
        "source_id": source_id,
        "data_quality": data_quality,
        "sensor_readings": temperature_sensors,
        "sensor_faults": sensor_faults,
        "quality_issues": quality_issues,
    }
    if source_type == "bms":
        result["critical_temp_c"] = min(critical_temp, plc_critical_temp)
    else:
        result["critical_temp_c"] = plc_critical_temp
    return result


class BatteryAgent:
    def __init__(
        self,
        battery_id="battery_001",
        chemistry="NMC",
        max_current_a=10.0,
        source_type="sim",
    ):
        if not isinstance(battery_id, str) or not IDENTIFIER_PATTERN.fullmatch(battery_id):
            raise ValueError("battery_id must contain only letters, digits, '_' or '-'")
        if source_type not in {"sim", "bms"}:
            raise ValueError("source_type must be 'sim' or 'bms'")
        self.battery_id = battery_id
        self.chemistry = chemistry
        self.source_type = source_type
        self.max_current_a = float(max_current_a)
        if not math.isfinite(self.max_current_a) or self.max_current_a <= 0:
            raise ValueError("max_current_a must be a positive finite number")
        self.input_topic = (
            f"necro-grid/sources/bms/{battery_id}/telemetry"
            if source_type == "bms"
            else "necro-grid/telemetry"
        )
        self.output_topic = f"necro-grid/agents/battery/{battery_id}/telemetry"

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("MQTT connection failed: %s", reason_code)
            return
        client.subscribe(self.input_topic, qos=1)
        log.info("Listening for %s telemetry on %s", self.source_type, self.input_topic)

    def on_message(self, client, userdata, message):
        try:
            source = json.loads(message.payload.decode("utf-8"))
            state = normalize_battery_telemetry(
                source,
                self.battery_id,
                self.chemistry,
                self.max_current_a,
                source_type=self.source_type,
            )
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            log.error("Invalid %s telemetry: %s", self.source_type, exc)
            if self.source_type != "bms":
                return
            now = time.time()
            state = {
                "battery_id": self.battery_id,
                "chemistry": self.chemistry,
                "temperature_c": None,
                "actual_current_a": None,
                "effective_target_a": None,
                "max_current_a": 0.0,
                "plc_critical_temp_c": 150.0,
                "critical_temp_c": 150.0,
                "clamp_alarm": False,
                "overtemp_alarm": False,
                "comm_lost": False,
                "timestamp": now,
                "source_type": "bms",
                "source_id": "unknown",
                "data_quality": "BAD",
                "sensor_readings": [],
                "sensor_faults": [{
                    "sensor_id": "unknown",
                    "code": "INVALID_BMS_TELEMETRY",
                    "detail": str(exc)[:240],
                }],
                "quality_issues": [{
                    "code": "INVALID_BMS_TELEMETRY",
                    "field": "payload",
                    "detail": str(exc)[:240],
                }],
            }
        info = client.publish(self.output_topic, json.dumps(state, allow_nan=False), qos=1)
        if info.rc != 0:
            log.error("Unable to publish normalized battery telemetry: %s", info.rc)
            return
        log.info("Published battery state for %s", self.battery_id)


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    source_type = os.getenv("NECRO_TELEMETRY_SOURCE", "sim").lower()
    agent = BatteryAgent(
        battery_id=os.getenv("NECRO_BATTERY_ID", "battery_001"),
        chemistry=os.getenv("NECRO_BATTERY_CHEMISTRY", "NMC"),
        max_current_a=float(os.getenv("NECRO_BATTERY_MAX_CURRENT_A", "10")),
        source_type=source_type,
    )
    start_mqtt_client(
        f"necro-battery-{agent.battery_id}",
        agent.on_connect,
        agent.on_message,
    )


if __name__ == "__main__":
    main()