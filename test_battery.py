import os
import tempfile
import unittest

import battery


def supply(base, name, **files):
    d = os.path.join(base, name)
    os.makedirs(d)
    for k, v in files.items():
        with open(os.path.join(d, k), "w") as f:
            f.write(v + "\n")


class Battery(unittest.TestCase):
    def test_no_battery(self):
        base = tempfile.mkdtemp()
        supply(base, "AC", type="Mains", online="1")
        self.assertIsNone(battery.read(base))
        self.assertIsNone(battery.read("/nonexistent"))
        self.assertIsNone(battery.describe(None))

    def test_levels(self):
        base = tempfile.mkdtemp()
        supply(base, "AC", type="Mains", online="0")
        supply(base, "BAT0", type="Battery", capacity="18", status="Discharging")
        supply(base, "hidpp_battery_0", type="Battery", scope="Device", capacity="5", status="Discharging")
        self.assertEqual(battery.read(base), (18, False))
        self.assertEqual(battery.describe((18, False)), ("orange", "18%"))
        self.assertEqual(battery.describe((9, False)), ("red", "9%"))
        self.assertEqual(battery.describe((64, False)), ("green", "64%"))
        self.assertEqual(battery.describe((9, True)), ("green", "9% ⚡"))

    def test_on_charger(self):
        base = tempfile.mkdtemp()
        supply(base, "ADP1", type="Mains", online="1")
        supply(base, "BAT0", type="Battery", capacity="80", status="Not charging")
        supply(base, "BAT1", type="Battery", capacity="60", status="Discharging")
        self.assertEqual(battery.read(base), (70, True))


if __name__ == "__main__":
    unittest.main()
