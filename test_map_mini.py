import unittest

import gi
gi.require_version("Gtk", "4.0")

import map_mini_gtk as mm


def st(call, src, km=None, brg=None, ago=60, now=10_000):
    return {"call": call, "src": src, "km": km, "brg": brg, "t": now - ago, "grid": "DM12lr", "lat": 0, "lon": 0}


class Summary(unittest.TestCase):
    def test_nothing(self):
        self.assertEqual(mm.summary([], None), "Nothing heard in this time · no GPS fix")
        me = st("AG7JC-2", "me")
        self.assertEqual(mm.summary([me], me), "Nothing heard in this time")

    def test_nearest(self):
        me = st("AG7JC-2", "me")
        got = mm.summary([me, st("N6CALL-9", "aprs", 17.2, 58), st("N6FAKE", "aprs", 39, 339)], me)
        self.assertEqual(got, "2 stations · nearest N6CALL-9 17 km 058°")

    def test_no_fix(self):
        self.assertEqual(mm.summary([st("N6CALL-9", "aprs")], None), "1 station · no GPS fix here")


class Rows(unittest.TestCase):
    def test_rows_skip_me_and_stop_at_n(self):
        now = 10_000
        ss = [st("AG7JC-2", "me")] + [st(f"K{i}", "aprs", 2.5, 90, ago=120 * i, now=now) for i in range(1, 9)]
        got = mm.rows(ss, 6, now=now)
        self.assertEqual(len(got), 6)
        self.assertEqual(got[0], ("K1", "2.5 km 090°", "2 min"))
        self.assertEqual(mm.rows([st("K1", "aprs")], 6, now=now)[0][1], "DM12lr")      # no fix: the grid


if __name__ == "__main__":
    unittest.main()
