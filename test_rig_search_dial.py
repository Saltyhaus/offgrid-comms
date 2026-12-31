"""Rig search matches any part of the name; the tuning dial's digits and steps; the panel's mode buttons."""
import unittest

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")

RIGS = [(1035, "Yaesu FT-991"), (1036, "Yaesu FT-891"), (2045, "Elecraft KX3"), (2050, "Lab599 TX-500"),
        (3073, "Icom IC-7300"), (1, "Hamlib Dummy")]


class RigSearch(unittest.TestCase):
    def test_any_part(self):
        import rig_search as rs
        self.assertEqual(rs.matches(RIGS, "991"), [(1035, "Yaesu FT-991")])
        self.assertEqual(rs.matches(RIGS, "yaesu 991"), [(1035, "Yaesu FT-991")])
        self.assertEqual(rs.matches(RIGS, "ft991"), [(1035, "Yaesu FT-991")])     # dash or not
        self.assertEqual(rs.matches(RIGS, "TX-500"), [(2050, "Lab599 TX-500")])
        self.assertEqual(rs.matches(RIGS, "tx500"), [(2050, "Lab599 TX-500")])
        self.assertEqual(rs.matches(RIGS, "2050"), [(2050, "Lab599 TX-500")])
        self.assertEqual(len(rs.matches(RIGS, "yaesu")), 2)
        self.assertEqual(len(rs.matches(RIGS, "")), len(RIGS))
        self.assertEqual(rs.matches(RIGS, "nothing like it"), [])

    def test_number_first(self):
        import rig_search as rs
        self.assertEqual(rs.matches(RIGS, "1")[0], (1, "Hamlib Dummy"))


class Dial(unittest.TestCase):
    def test_digits(self):
        import freq_dial as fd
        txt = lambda hz, n: "".join(c for c, _p in fd.group(hz, n))
        self.assertEqual(txt(7074000, 8), " 7.074.000")
        self.assertEqual(txt(14074000, 8), "14.074.000")
        self.assertEqual(txt(146520000, 9), "146.520.000")
        self.assertEqual(txt(7074000, 9), "  7.074.000")
        self.assertEqual(txt(475000, 8), " 0.475.000")
        places = [p for _c, p in fd.group(14074000, 8) if p]
        self.assertEqual(places[0], 10_000_000)
        self.assertEqual(places[-1], 1)

    def test_step_and_limits(self):
        import freq_dial as fd
        self.assertEqual(fd.step(7074000, 1000, 3, 500000, 56000000), 7077000)
        self.assertEqual(fd.step(7074000, 1_000_000, -10, 500000, 56000000), 500000)
        self.assertEqual(fd.step(55000000, 10_000_000, 1, 500000, 56000000), 56000000)


class Modes(unittest.TestCase):
    def test_mode_buttons_are_tx500_modes(self):
        import radio_panel as rp
        import tx500
        for name, code in rp.MODE_BUTTONS:
            self.assertEqual(tx500.MODES[code], name)


if __name__ == "__main__":
    unittest.main()
