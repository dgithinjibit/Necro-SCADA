import unittest

from plc import soft_plc


class SoftPlcTests(unittest.TestCase):
    def setUp(self):
        soft_plc.REG[:] = [0] * len(soft_plc.REG)
        soft_plc.REG[104] = 250
        soft_plc.REG[106] = 100
        soft_plc.REG[108] = 500
        soft_plc.REG[110] = 5
        soft_plc._last_heartbeat = 0
        soft_plc._heartbeat_age = 0
        soft_plc._temperature_c = 25.0
        soft_plc._last_temperature_register = 250

    def test_hard_clamp_limits_effective_current(self):
        soft_plc.REG[100] = 200
        soft_plc.REG[112] = 1

        soft_plc.scan_once()

        self.assertEqual(soft_plc.REG[202], 100)
        self.assertEqual(soft_plc.REG[200], 1)

    def test_watchdog_trips_after_heartbeat_stops(self):
        soft_plc.REG[100] = 50
        soft_plc.REG[112] = 1
        soft_plc.scan_once()
        for _ in range(soft_plc.HEARTBEAT_TIMEOUT_SCANS):
            soft_plc.scan_once()

        self.assertEqual(soft_plc.REG[203], 1)
        self.assertEqual(soft_plc.REG[202], 0)

    def test_steady_setpoint_is_not_a_heartbeat(self):
        soft_plc.REG[100] = 50
        for scan in range(soft_plc.HEARTBEAT_TIMEOUT_SCANS + 1):
            if scan % 20 == 0:
                soft_plc.REG[112] = (soft_plc.REG[112] + 1) % 65536
            soft_plc.scan_once()

        self.assertEqual(soft_plc.REG[203], 0)
        self.assertEqual(soft_plc.REG[202], 50)

    def test_simulated_heating_matches_optimizer_one_second_estimate(self):
        soft_plc.REG[102] = 100
        soft_plc.REG[100] = 100
        soft_plc.REG[112] = 1
        for _ in range(10):
            soft_plc.scan_once()

        self.assertAlmostEqual(soft_plc.REG[104] / 10.0, 30.0, delta=0.2)


if __name__ == "__main__":
    unittest.main()
