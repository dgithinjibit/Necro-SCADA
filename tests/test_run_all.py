import unittest

import run_all


class RunAllTests(unittest.TestCase):
    def test_default_services_use_only_the_python_demo(self):
        services = run_all.build_services({})
        names = [name for name, _ in services]
        commands = [command for _, command in services]

        self.assertIn("Python MQTT/Modbus Bridge", names)
        self.assertNotIn("Rust Middleware", names)
        self.assertTrue(all(command[0] for command in commands))
        self.assertFalse(any("cargo" in " ".join(command) for command in commands))

    def test_bms_telemetry_requires_its_adapter(self):
        with self.assertRaisesRegex(RuntimeError, "requires NECRO_BMS_ADAPTER_ENABLED"):
            run_all.build_services({"NECRO_TELEMETRY_SOURCE": "bms"})

    def test_simulation_readiness_requires_an_ai_decision(self):
        response = {
            "ai": 0.0,
            "eff": 0.0,
            "actual": 0.0,
            "temp": 25.0,
            "ai_decision": {
                "mode": "ACTIVE",
                "decision": {"approved_current_a": 1.0},
            },
        }

        self.assertTrue(run_all.dashboard_health_ready(response, True))
        response["ai_decision"]["decision"] = None
        self.assertFalse(run_all.dashboard_health_ready(response, True))

    def test_optional_bms_readiness_needs_hmi_and_plc_data(self):
        response = {
            "ai": 0.0,
            "eff": 0.0,
            "actual": 0.0,
            "temp": 25.0,
            "ai_decision": None,
        }

        self.assertTrue(run_all.dashboard_health_ready(response, False))
        response.pop("temp")
        self.assertFalse(run_all.dashboard_health_ready(response, False))


if __name__ == "__main__":
    unittest.main()
