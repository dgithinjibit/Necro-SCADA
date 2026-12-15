import unittest

from demo.control_registers import validate_operator_write


class ControlRegisterTests(unittest.TestCase):
    def test_accepts_dashboard_register_values(self):
        self.assertEqual(validate_operator_write(100, 200), 200)
        self.assertEqual(validate_operator_write(104, 550), 550)

    def test_rejects_unknown_register_and_out_of_range_value(self):
        with self.assertRaises(ValueError):
            validate_operator_write(201, 1)
        with self.assertRaises(ValueError):
            validate_operator_write(110, 0)

    def test_rejects_boolean_values(self):
        with self.assertRaises(ValueError):
            validate_operator_write(100, True)


if __name__ == "__main__":
    unittest.main()
