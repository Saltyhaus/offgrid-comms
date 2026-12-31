import unittest
from datetime import datetime

import gps_clock
import hf_mail
import positions


class HfFormat(unittest.TestCase):
    def test_five_decimals_and_accuracy(self):
        m = hf_mail.build_message("AG7JC-3", "hi", lat=32.123456, lon=-116.987654, acc=4.4)
        self.assertIn("lat: 32.12346", m)
        self.assertIn("lon: -116.98765", m)
        self.assertIn("acc: 4", m)
        p = hf_mail.parse_message(m)
        self.assertEqual((p["lat"], p["lon"], p["acc"]), ("32.12346", "-116.98765", "4"))

    def test_no_accuracy_line_without_one(self):
        self.assertNotIn("acc:", hf_mail.build_message("AG7JC-3", "hi", lat=1.5, lon=2.5))

    def test_gpsd_accuracy(self):
        self.assertEqual(gps_clock.fix_accuracy({"eph": 3.6}), 4)
        self.assertEqual(gps_clock.fix_accuracy({"epx": 2.0, "epy": 7.2}), 7)
        self.assertEqual(gps_clock.fix_accuracy({"eph": 0.2}), 1)
        self.assertIsNone(gps_clock.fix_accuracy({}))


class Gather(unittest.TestCase):
    def test_hf_newest_per_call(self):
        msgs = [{"callsign": "ag7jc-3", "lat": "32.1", "lon": "-116.9", "acc": "5", "time": datetime.fromtimestamp(200)},
                {"callsign": "AG7JC-3", "lat": "32.0", "lon": "-116.8", "time": datetime.fromtimestamp(100)},
                {"callsign": "AG7JC-4", "body": "no position"},
                {"callsign": "AG7JC-5", "lat": "junk", "lon": "1"}]
        out = positions.from_hf(msgs)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["call"], out[0]["lat"], out[0]["acc"]), ("AG7JC-3", 32.1, 5.0))

    def test_aprs(self):
        out = positions.from_aprs({"n6call-9": {"pos": [32.5, -117.0], "t": 50}, "N5CALL": {"t": 9}})
        self.assertEqual([(s["call"], s["src"]) for s in out], [("N6CALL-9", "aprs")])

    def test_me_needs_a_fix(self):
        self.assertIsNone(positions.me_from_gps("AG7JC-2", {"fix": 0, "lat": 1, "lon": 2}))
        me = positions.me_from_gps("ag7jc-2", {"fix": 3, "lat": 32.0, "lon": -117.0, "acc": 4}, now=10)
        self.assertEqual((me["call"], me["src"], me["acc"]), ("AG7JC-2", "me", 4.0))

    def test_merge_newest_wins_and_keeps_sources(self):
        hf = [{"call": "X", "lat": 1, "lon": 1, "acc": None, "t": 100, "src": "hf"}]
        ap = [{"call": "X", "lat": 2, "lon": 2, "acc": None, "t": 200, "src": "aprs"}]
        m = positions.merge(hf, ap)
        self.assertEqual((m[0]["lat"], m[0]["src"], m[0]["heard"]), (2, "aprs", ["hf", "aprs"]))
        m = positions.merge(ap, hf)
        self.assertEqual((m[0]["lat"], sorted(m[0]["heard"])), (2, ["aprs", "hf"]))

    def test_me_always_wins(self):
        me = [{"call": "X", "lat": 3, "lon": 3, "acc": 4, "t": 1, "src": "me"}]
        hf = [{"call": "X", "lat": 1, "lon": 1, "acc": None, "t": 999, "src": "hf"}]
        self.assertEqual(positions.merge(me, hf)[0]["src"], "me")


class Measure(unittest.TestCase):
    def test_distance_and_bearing(self):
        here = (32.0, -117.0)
        s = positions.measure([{"call": "N", "lat": 33.0, "lon": -117.0, "t": 1, "src": "hf"}], here)[0]
        self.assertAlmostEqual(s["km"], 111.2, delta=0.5)
        self.assertAlmostEqual(s["brg"], 0.0, delta=0.5)
        self.assertEqual(s["grid"][:4], "DM13")
        e = positions.measure([{"call": "E", "lat": 32.0, "lon": -116.0, "t": 1, "src": "hf"}], here)[0]
        self.assertAlmostEqual(e["brg"], 90, delta=1)

    def test_no_fix_no_distance(self):
        s = positions.measure([{"call": "N", "lat": 33.0, "lon": -117.0, "t": 1, "src": "hf"}], None)[0]
        self.assertIsNone(s["km"])


class Shown(unittest.TestCase):
    def test_age_and_source(self):
        now = 10000
        st = [{"call": "OLD", "t": now - 7200, "src": "hf", "heard": ["hf"]},
              {"call": "NEW", "t": now - 60, "src": "aprs", "heard": ["aprs"]},
              {"call": "BOTH", "t": now - 30, "src": "aprs", "heard": ["hf", "aprs"]},
              {"call": "ME", "t": 0, "src": "me", "heard": ["me"]}]
        self.assertEqual([s["call"] for s in positions.shown(st, 3600, now=now)], ["ME", "BOTH", "NEW"])
        self.assertEqual([s["call"] for s in positions.shown(st, 3600, "hf", now=now)], ["ME", "BOTH"])
        self.assertEqual(len(positions.shown(st, 24 * 3600, now=now)), 4)


class Rings(unittest.TestCase):
    def test_scale_takes_in_the_farthest(self):
        self.assertEqual(positions.fit_scale(109), 150)
        self.assertEqual(positions.fit_scale(38), 50)
        self.assertEqual(positions.fit_scale(0), 0.25)
        self.assertEqual(positions.fit_scale(10 ** 6), positions.RINGS_KM[-1])

    def test_rings(self):
        self.assertEqual(positions.rings_for(50), [5, 10, 25, 50])
        self.assertEqual(positions.rings_for(150), [25, 50, 100, 150])
        self.assertEqual(positions.rings_for(20), [2, 5, 10, 20])

    def test_zoom(self):
        self.assertEqual(positions.zoom(50, -1), 25)
        self.assertEqual(positions.zoom(50, +1), 75)
        self.assertEqual(positions.zoom(0.25, -1), 0.25)
        self.assertEqual(positions.zoom(30, +1), 75)

    def test_text(self):
        self.assertEqual(positions.dist_text(0.4), "400 m")
        self.assertEqual(positions.dist_text(3.24), "3.2 km")
        self.assertEqual(positions.dist_text(88.4), "88 km")
        self.assertEqual(positions.age_text(30), "now")
        self.assertEqual(positions.age_text(720), "12 min")
        self.assertEqual(positions.compass(48), "NE")


if __name__ == "__main__":
    unittest.main()
