import unittest
import math

from brain.charging_optimizer import ChargingOptimizer


class ChargingOptimizerTests(unittest.TestCase):
    def test_safe_search_progresses_without_crossing_derate_threshold(self):
        optimizer = ChargingOptimizer(generations=12, seed=3)

        result = optimizer.optimize(
            temperature_c=44.0,
            derate_temp_c=45.0,
            max_temp_c=60.0,
            current_limit_a=10.0,
        )

        self.assertGreater(result.target_current_a, 0)
        self.assertLessEqual(result.target_current_a, 10.0)
        self.assertLess(result.predicted_temperature_c, 45.0)
        self.assertTrue(
            all(
                earlier <= later
                for earlier, later in zip(
                    result.fitness_history, result.fitness_history[1:]
                )
            )
        )
        self.assertTrue(all(math.isfinite(score) for score in result.fitness_history))

    def test_thermal_derate_and_critical_limits(self):
        optimizer = ChargingOptimizer()

        derated = optimizer.optimize(50.0, 45.0, 60.0, 1.0)
        critical = optimizer.optimize(60.0, 45.0, 60.0, 10.0)
        no_solar_surplus = optimizer.optimize(25.0, 45.0, 60.0, 0.0)

        self.assertEqual(derated.target_current_a, 1.0)
        self.assertLess(derated.predicted_temperature_c, 60.0)
        self.assertEqual(critical.target_current_a, 0.0)
        self.assertEqual(no_solar_surplus.target_current_a, 0.0)

    def test_rejects_invalid_limits(self):
        optimizer = ChargingOptimizer()
        with self.assertRaises(ValueError):
            optimizer.optimize(25.0, 60.0, 45.0, 10.0)


if __name__ == "__main__":
    unittest.main()
