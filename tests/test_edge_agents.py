import math
import unittest

from agents.battery_agent import normalize_battery_telemetry
from agents.solar_agent import normalize_solar_telemetry


class EdgeAgentTests(unittest.TestCase):
    def test_battery_agent_enriches_valid_plc_telemetry(self):
        result = normalize_battery_telemetry(
            {
                "temperature_c": 31.5,
                "actual_current_a": 3.2,
                "effective_target_a": 4.0,
                "max_current_a": 5.0,
                "clamp_alarm": False,
            },
            "battery_001",
            "NMC",
            10.0,
        )

        self.assertEqual(result["battery_id"], "battery_001")
        self.assertEqual(result["temperature_c"], 31.5)
        self.assertEqual(result["max_current_a"], 5.0)
        self.assertEqual(result["data_quality"], "GOOD")
        self.assertEqual(
            result["sensor_readings"][0]["sensor_id"],
            "simulated-plc-temperature",
        )

    def test_battery_agent_rejects_non_finite_temperature(self):
        with self.assertRaises(ValueError):
            normalize_battery_telemetry(
                {"temperature_c": math.nan},
                "battery_001",
                "NMC",
                10.0,
            )

    def test_solar_agent_caps_charging_current_to_measured_surplus(self):
        result = normalize_solar_telemetry(
            {
                "pv_power_w": 900,
                "site_load_w": 300,
                "battery_voltage_v": 48,
                "max_charge_current_a": 20,
            },
            "solar_001",
        )

        self.assertEqual(result["available_charge_power_w"], 600.0)
        self.assertEqual(result["max_charge_current_a"], 12.5)

    def test_solar_agent_reports_zero_current_without_surplus(self):
        result = normalize_solar_telemetry(
            {
                "pv_power_w": 100,
                "site_load_w": 150,
                "battery_voltage_v": 48,
            },
            "solar_001",
        )
        self.assertEqual(result["max_charge_current_a"], 0.0)


if __name__ == "__main__":
    unittest.main()
