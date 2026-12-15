import json
import importlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch


class ModbusResult:
    def __init__(self, registers=None, is_error=False):
        self.registers = registers or []
        self._is_error = is_error

    def isError(self):
        return self._is_error


class FakeModbus:
    def __init__(self):
        self.registers = {112: 4}
        self.writes = []

    def connect(self):
        return True

    def read_holding_registers(self, address, count):
        return ModbusResult([self.registers.get(address, 0)] * count)

    def write_register(self, address, value):
        self.writes.append((address, value))
        self.registers[address] = value
        return ModbusResult()


class DashboardIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modbus = FakeModbus()
        cls.patcher = patch(
            "pymodbus.client.ModbusTcpClient",
            return_value=cls.modbus,
        )
        cls.patcher.start()
        sys.modules.pop("demo.dashboard", None)
        cls.dashboard = importlib.import_module("demo.dashboard")
        cls.dashboard.plc = cls.modbus

    @classmethod
    def tearDownClass(cls):
        cls.patcher.stop()
        sys.modules.pop("demo.dashboard", None)

    def test_dashboard_schema_writes_setpoint_and_heartbeat(self):
        request = self.dashboard.WriteRequest(register=100, value=200)

        result = self.dashboard.write_register(request)

        self.assertEqual(result, {"status": "ok", "register": 100, "value": 200})
        self.assertEqual(self.modbus.writes[-2:], [(100, 200), (112, 5)])

    def test_dashboard_rejects_non_operator_registers(self):
        request = self.dashboard.WriteRequest(register=201, value=1)

        with self.assertRaises(self.dashboard.HTTPException) as raised:
            self.dashboard.write_register(request)

        self.assertEqual(raised.exception.status_code, 422)

    def test_dashboard_data_exposes_ai_waiting_status(self):
        self.dashboard.ai_status = self.dashboard.AIDecisionStore()
        data = self.dashboard.get_data()

        self.assertEqual(data["ai_decision"]["mode"], "OFFLINE")
        self.assertIn("reason", data["ai_decision"])

    def test_dashboard_exposes_mqtt_ai_decision(self):
        self.dashboard.ai_status = self.dashboard.AIDecisionStore()
        self.dashboard.ai_status.set_connection(True)
        payload = {
            "mode": "ACTIVE",
            "reason": "EVOLVED",
            "battery_id": "battery_001",
            "policy_state": "SAFE",
            "policy_engine": "PYTHON_FALLBACK",
            "generation": 1,
            "proposed_current_a": 4.0,
            "approved_current_a": 4.0,
            "predicted_temperature_c": 30.0,
            "telemetry_timestamp": 1_800_000_000.0,
            "timestamp": 1_800_000_000.0,
        }

        self.dashboard._on_ai_status_message(
            None,
            None,
            SimpleNamespace(payload=json.dumps(payload).encode("utf-8")),
        )

        data = self.dashboard.get_data()
        self.assertEqual(data["ai_decision"]["mode"], "ACTIVE")
        self.assertEqual(
            data["ai_decision"]["decision"]["approved_current_a"],
            4.0,
        )

    def test_dashboard_exposes_bms_sensor_quality_and_faults(self):
        self.dashboard.ai_status = self.dashboard.AIDecisionStore()
        self.dashboard.ai_status.set_connection(True)
        payload = {
            "mode": "SAFE_HOLD",
            "reason": "SENSOR_DATA_DEGRADED",
            "battery_id": "pack_01",
            "policy_state": "SENSOR_DATA_UNTRUSTED",
            "policy_engine": "DATA_QUALITY",
            "telemetry_source": "bms",
            "telemetry_source_id": "gateway_01",
            "data_quality": "DEGRADED",
            "sensor_readings": [{
                "sensor_id": "temp_a",
                "temperature_c": None,
                "unit": "C",
                "quality": "BAD",
                "fault_codes": ["OPEN_CIRCUIT"],
                "timestamp": 1_800_000_000.0,
            }],
            "sensor_faults": [{
                "sensor_id": "temp_a",
                "code": "OPEN_CIRCUIT",
                "detail": "Sensor is disconnected",
            }],
            "quality_issues": [],
            "generation": 2,
            "proposed_current_a": None,
            "approved_current_a": 0.0,
            "predicted_temperature_c": None,
            "telemetry_timestamp": 1_800_000_000.0,
            "timestamp": 1_800_000_000.0,
        }

        self.dashboard._on_ai_status_message(
            None,
            None,
            SimpleNamespace(payload=json.dumps(payload).encode("utf-8")),
        )

        with patch.object(self.dashboard, "BATTERY_ID", "pack_01"):
            decision = self.dashboard.get_data()["ai_decision"]["decision"]
        self.assertEqual(decision["data_quality"], "DEGRADED")
        self.assertEqual(decision["telemetry_source_id"], "gateway_01")
        self.assertEqual(decision["sensor_faults"][0]["code"], "OPEN_CIRCUIT")


if __name__ == "__main__":
    unittest.main()
