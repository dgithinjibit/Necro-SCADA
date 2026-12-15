"""Read-only MQTT adapter for telemetry supplied by a BMS gateway."""
import json
import logging
import math
import os
import re
import time

from agents.mqtt_support import start_mqtt_client

log = logging.getLogger("bms-adapter")

IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SENSOR_QUALITIES = {"GOOD", "UNCERTAIN", "BAD", "NOT_AVAILABLE", "STALE"}
MAX_SENSOR_READINGS = 64
MAX_FAULTS = 128


def _finite_number(value):
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def _issue(code, field, detail):
    return {"code": code, "field": field, "detail": detail[:240]}


def _sensor_fault(sensor_id, code, detail):
    return {
        "sensor_id": sensor_id,
        "code": code,
        "detail": detail[:240],
    }


def _fault_telemetry(
    battery_id,
    chemistry,
    max_current_a,
    critical_temp_c,
    code,
    detail,
    *,
    timestamp=None,
):
    timestamp = time.time() if timestamp is None else timestamp
    return {
        "battery_id": battery_id,
        "source_type": "bms",
        "source_id": "bms-gateway",
        "chemistry": chemistry,
        "timestamp": timestamp,
        "temperature_c": None,
        "actual_current_a": None,
        "effective_target_a": None,
        "max_current_a": max_current_a,
        "critical_temp_c": critical_temp_c,
        "overtemp_alarm": False,
        "comm_lost": False,
        "data_quality": "BAD",
        "sensor_readings": [],
        "sensor_faults": [_sensor_fault("unknown", code, detail)],
        "quality_issues": [_issue(code, "payload", detail)],
    }


def normalize_bms_telemetry(
    payload,
    battery_id,
    chemistry,
    max_current_a,
    critical_temp_c,
    required_sensor_ids,
    *,
    now=None,
    freshness_seconds=10.0,
):
    """Validate a gateway sample and derive conservative battery telemetry.

    Gateway payload temperatures must already be converted to degrees Celsius.
    """
    now = time.time() if now is None else now
    if not isinstance(payload, dict):
        return _fault_telemetry(
            battery_id, chemistry, max_current_a, critical_temp_c,
            "INVALID_PAYLOAD", "BMS payload must be a JSON object", timestamp=now,
        )

    issues = []
    faults = []
    if payload.get("battery_id") != battery_id:
        issues.append(
            _issue("BATTERY_ID_MISMATCH", "battery_id", "Payload identity did not match the configured pack")
        )
    if payload.get("chemistry", chemistry) != chemistry:
        issues.append(
            _issue("CHEMISTRY_MISMATCH", "chemistry", "Payload chemistry did not match configured chemistry")
        )
    source_id = payload.get("source_id", "bms-gateway")
    if not isinstance(source_id, str) or not IDENTIFIER_PATTERN.fullmatch(source_id):
        source_id = "unknown"
        issues.append(
            _issue("INVALID_SOURCE_ID", "source_id", "Gateway ID is missing or invalid")
        )

    timestamp = payload.get("timestamp")
    if not _finite_number(timestamp) or timestamp <= 0:
        timestamp = now
        issues.append(
            _issue("INVALID_TIMESTAMP", "timestamp", "A finite Unix timestamp is required")
        )
    sample_stale = False
    if timestamp > now + 5.0:
        issues.append(
            _issue("FUTURE_TIMESTAMP", "timestamp", "Sample timestamp is in the future")
        )
    elif now - timestamp > freshness_seconds:
        sample_stale = True
        issues.append(
            _issue("STALE_SAMPLE", "timestamp", "BMS sample exceeded the freshness limit")
        )

    raw_readings = payload.get("temperature_sensors")
    if not isinstance(raw_readings, list):
        raw_readings = []
        issues.append(
            _issue("MISSING_SENSOR_READINGS", "temperature_sensors", "Expected a list of temperature readings")
        )
    elif len(raw_readings) > MAX_SENSOR_READINGS:
        raw_readings = raw_readings[:MAX_SENSOR_READINGS]
        issues.append(
            _issue("TOO_MANY_SENSORS", "temperature_sensors", "Sensor list exceeded the configured limit")
        )

    required_sensor_ids = set(required_sensor_ids)
    seen_sensor_ids = set()
    readings = []
    usable_temperatures = []
    for index, raw in enumerate(raw_readings):
        if not isinstance(raw, dict):
            faults.append(
                _sensor_fault("unknown", "INVALID_SENSOR_RECORD", f"Sensor record {index} is not an object")
            )
            continue

        sensor_id = raw.get("sensor_id")
        if not isinstance(sensor_id, str) or not IDENTIFIER_PATTERN.fullmatch(sensor_id):
            sensor_id = f"unknown-{index}"
            faults.append(
                _sensor_fault(sensor_id, "INVALID_SENSOR_ID", "Sensor identifier is missing or invalid")
            )
        elif sensor_id in seen_sensor_ids:
            faults.append(
                _sensor_fault(sensor_id, "DUPLICATE_SENSOR_ID", "Sensor identifier appeared more than once")
            )
        seen_sensor_ids.add(sensor_id)

        sensor_fault_codes = []
        raw_codes = raw.get("fault_codes", [])
        if not isinstance(raw_codes, list) or any(
            not isinstance(code, str) or not code or len(code) > 64
            for code in raw_codes
        ):
            sensor_fault_codes.append("INVALID_FAULT_CODES")
        else:
            sensor_fault_codes.extend(raw_codes[:16])

        quality = raw.get("quality")
        if not isinstance(quality, str) or quality not in SENSOR_QUALITIES:
            quality = "BAD"
            sensor_fault_codes.append("INVALID_QUALITY")

        temperature = raw.get("temperature_c")
        if not _finite_number(temperature):
            temperature = None
            quality = "BAD"
            sensor_fault_codes.append("INVALID_VALUE")
        elif temperature < -50.0 or temperature > 150.0:
            temperature = None
            quality = "BAD"
            sensor_fault_codes.append("OUT_OF_RANGE")
        else:
            temperature = float(temperature)

        unit = raw.get("unit")
        if not isinstance(unit, str) or unit not in {"C", "°C"}:
            quality = "BAD"
            temperature = None
            sensor_fault_codes.append("INVALID_UNIT")

        sensor_timestamp = raw.get("timestamp", timestamp)
        if not _finite_number(sensor_timestamp) or sensor_timestamp <= 0:
            sensor_timestamp = timestamp
            quality = "BAD"
            sensor_fault_codes.append("INVALID_SENSOR_TIMESTAMP")
        elif sensor_timestamp > now + 5.0:
            quality = "BAD"
            sensor_fault_codes.append("FUTURE_SENSOR_TIMESTAMP")
        elif now - sensor_timestamp > freshness_seconds:
            quality = "STALE"
            sensor_fault_codes.append("STALE_SENSOR")

        if sensor_fault_codes and quality == "GOOD":
            quality = "BAD"
        reading = {
            "sensor_id": sensor_id,
            "temperature_c": temperature,
            "unit": "C",
            "quality": quality,
            "fault_codes": list(dict.fromkeys(sensor_fault_codes))[:16],
            "timestamp": sensor_timestamp,
        }
        readings.append(reading)
        for code in reading["fault_codes"]:
            faults.append(
                _sensor_fault(sensor_id, code, "Sensor reading failed validation or reported a fault")
            )
        if quality == "GOOD" and temperature is not None:
            usable_temperatures.append(temperature)

    for missing_sensor_id in sorted(required_sensor_ids - seen_sensor_ids):
        faults.append(
            _sensor_fault(missing_sensor_id, "MISSING_SENSOR", "Required temperature sensor was not reported")
        )

    actual_current = payload.get("actual_current_a")
    if actual_current is not None and (
        not _finite_number(actual_current) or actual_current < 0
    ):
        actual_current = None
        issues.append(
            _issue("INVALID_ACTUAL_CURRENT", "actual_current_a", "Current must be a finite non-negative number")
        )
    elif actual_current is not None:
        actual_current = float(actual_current)

    bms_max_current = payload.get("max_current_a", max_current_a)
    if not _finite_number(bms_max_current) or bms_max_current < 0:
        bms_max_current = max_current_a
        issues.append(
            _issue("INVALID_CURRENT_LIMIT", "max_current_a", "BMS current limit was invalid")
        )
    effective_max_current = min(float(max_current_a), float(bms_max_current))

    bms_critical_temp = payload.get("critical_temp_c", critical_temp_c)
    if (
        not _finite_number(bms_critical_temp)
        or bms_critical_temp <= 0
        or bms_critical_temp > 150
    ):
        bms_critical_temp = critical_temp_c
        issues.append(
            _issue("INVALID_CRITICAL_TEMPERATURE", "critical_temp_c", "Critical temperature limit was invalid")
        )
    effective_critical_temp = min(float(critical_temp_c), float(bms_critical_temp))

    overtemp_alarm = payload.get("overtemp_alarm", False)
    if not isinstance(overtemp_alarm, bool):
        overtemp_alarm = True
        issues.append(
            _issue("INVALID_ALARM_STATE", "overtemp_alarm", "Overtemperature alarm was not boolean")
        )
    comm_lost = payload.get("comm_lost", False)
    if not isinstance(comm_lost, bool):
        comm_lost = True
        issues.append(
            _issue("INVALID_CONNECTION_STATE", "comm_lost", "Communication state was not boolean")
        )

    if sample_stale:
        data_quality = "STALE"
    elif issues or faults or any(reading["quality"] != "GOOD" for reading in readings):
        data_quality = "DEGRADED" if usable_temperatures else "BAD"
    elif not readings or not usable_temperatures:
        data_quality = "BAD"
        issues.append(
            _issue("NO_USABLE_TEMPERATURE", "temperature_sensors", "No good temperature readings were available")
        )
    else:
        data_quality = "GOOD"

    faults = faults[:MAX_FAULTS]
    return {
        "battery_id": battery_id,
        "source_type": "bms",
        "source_id": source_id,
        "chemistry": chemistry,
        "timestamp": timestamp,
        "temperature_c": max(usable_temperatures) if usable_temperatures else None,
        "actual_current_a": actual_current,
        "effective_target_a": None,
        "max_current_a": effective_max_current,
        "critical_temp_c": effective_critical_temp,
        "overtemp_alarm": overtemp_alarm,
        "comm_lost": comm_lost,
        "data_quality": data_quality,
        "sensor_readings": readings,
        "sensor_faults": faults,
        "quality_issues": issues[:MAX_FAULTS],
    }


class BmsTelemetryAdapter:
    """Validate telemetry from a separate gateway; never writes to the BMS."""

    def __init__(
        self,
        battery_id,
        chemistry,
        max_current_a,
        critical_temp_c,
        required_sensor_ids,
    ):
        if not isinstance(battery_id, str) or not IDENTIFIER_PATTERN.fullmatch(battery_id):
            raise ValueError("battery_id must contain only letters, digits, '_' or '-'")
        if not isinstance(chemistry, str) or chemistry not in {"NMC", "LFP", "LeadAcid"}:
            raise ValueError(f"unsupported battery chemistry: {chemistry}")
        if not _finite_number(max_current_a) or max_current_a <= 0:
            raise ValueError("max_current_a must be positive and finite")
        if not _finite_number(critical_temp_c) or not 1 <= critical_temp_c <= 150:
            raise ValueError("critical_temp_c must be between 1 and 150")
        if isinstance(required_sensor_ids, str):
            raise ValueError("required_sensor_ids must be a sequence of IDs")
        ids = tuple(required_sensor_ids)
        if not ids or any(
            not isinstance(sensor_id, str)
            or not IDENTIFIER_PATTERN.fullmatch(sensor_id)
            for sensor_id in ids
        ):
            raise ValueError("at least one valid required sensor ID must be configured")

        self.battery_id = battery_id
        self.chemistry = chemistry
        self.max_current_a = float(max_current_a)
        self.critical_temp_c = float(critical_temp_c)
        self.required_sensor_ids = ids
        self.input_topic = f"necro-grid/sources/bms/{battery_id}/raw"
        self.output_topic = f"necro-grid/sources/bms/{battery_id}/telemetry"

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("MQTT connection failed: %s", reason_code)
            return
        result, _ = client.subscribe(self.input_topic, qos=1)
        if result != 0:
            log.error("Unable to subscribe to %s: %s", self.input_topic, result)
            return
        log.info("Read-only BMS adapter subscribed to %s", self.input_topic)

    def on_message(self, client, userdata, message):
        try:
            payload = json.loads(message.payload.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            payload = _fault_telemetry(
                self.battery_id,
                self.chemistry,
                self.max_current_a,
                self.critical_temp_c,
                "INVALID_PAYLOAD",
                f"Unable to decode BMS gateway sample: {exc}",
            )
            payload["source_type"] = "bms"
        else:
            payload = normalize_bms_telemetry(
                payload,
                self.battery_id,
                self.chemistry,
                self.max_current_a,
                self.critical_temp_c,
                self.required_sensor_ids,
            )

        info = client.publish(
            self.output_topic,
            json.dumps(payload, allow_nan=False),
            qos=1,
        )
        if info.rc != 0:
            log.error("BMS telemetry publish failed: %s", info.rc)
        elif payload["data_quality"] != "GOOD":
            log.warning(
                "BMS sample for %s has quality %s: %s",
                self.battery_id,
                payload["data_quality"],
                payload["sensor_faults"] or payload["quality_issues"],
            )


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    required = [
        item.strip()
        for item in os.getenv("NECRO_BMS_REQUIRED_SENSOR_IDS", "").split(",")
        if item.strip()
    ]
    adapter = BmsTelemetryAdapter(
        battery_id=os.getenv("NECRO_BATTERY_ID", ""),
        chemistry=os.getenv("NECRO_BATTERY_CHEMISTRY", ""),
        max_current_a=float(os.getenv("NECRO_BATTERY_MAX_CURRENT_A", "0")),
        critical_temp_c=float(os.getenv("NECRO_BMS_CRITICAL_TEMP_C", "0")),
        required_sensor_ids=required,
    )
    start_mqtt_client(
        f"necro-bms-adapter-{adapter.battery_id}",
        adapter.on_connect,
        adapter.on_message,
    )


if __name__ == "__main__":
    main()
