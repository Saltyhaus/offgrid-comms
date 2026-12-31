import os
import tempfile
import unittest
from datetime import datetime

import aprs
import hf_mail
import markers
import positions


class New(unittest.TestCase):
    def test_new_marker(self):
        m = markers.new("meet", "  Trailhead   lot ", "North end", 32.710001, -117.16, "ag7jc-2", 3600, now=1000)
        self.assertEqual((m["name"], m["lat"], m["by"], m["exp"]), ("Trailhead lot", 32.71, "AG7JC-2", 4600))
        self.assertTrue(m["id"].startswith("AG7JC-2-"))
        self.assertEqual(markers.new("camp", "", "", 1, 2, "X", None)["name"], "Camp")
        self.assertIsNone(markers.new("camp", "", "", 1, 2, "X", None)["exp"])

    def test_bad(self):
        with self.assertRaises(ValueError):
            markers.new("bunker", "x", "", 1, 2, "X")
        with self.assertRaises(ValueError):
            markers.new("meet", "x", "", 95, 2, "X")


class OnTheAir(unittest.TestCase):
    def roundtrip(self, m, sender="AG7JC-2"):
        text = hf_mail.build_message(sender, markers.body(m), to="AG7JC-3", extra=markers.headers(m))
        msg = hf_mail.parse_message(text)
        msg["time"] = datetime.fromtimestamp(m["t"])
        return text, msg

    def test_marker_survives_the_trip(self):
        m = markers.new("hazard", "Washout", "Road gone past the bridge", 32.5, -116.5, "AG7JC-2", 3600, now=10 ** 9)
        text, msg = self.roundtrip(m)
        self.assertIn("mark: hazard", text)
        self.assertNotIn("\nlat:", text)               # never mistaken for the sender's own position
        back = markers.from_message(msg)
        self.assertEqual((back["id"], back["kind"], back["name"], back["lat"], back["lon"], back["exp"]),
                         (m["id"], "hazard", "Washout", 32.5, -116.5, m["exp"]))
        self.assertEqual(back["note"], "Road gone past the bridge")
        self.assertEqual((back["from"], back["by"]), ("AG7JC-2", "AG7JC-2"))
        self.assertEqual(positions.from_hf([msg]), [])

    def test_header_values_stay_on_one_line(self):
        m = markers.new("note", "a\nb", "", 1, 2, "X", None)
        text = hf_mail.build_message("AG7JC-2", "x", extra={"mark-name": "two\nlines", "bad key!": "v"})
        self.assertIn("mark-name: two lines", text)
        self.assertIn("badkey: v", text)
        self.assertEqual(m["name"], "a b")

    def test_not_a_marker(self):
        self.assertIsNone(markers.from_message({"mark": "meet", "mark-lat": "x", "mark-lon": "1"}))
        self.assertIsNone(markers.from_message({"body": "hi"}))

    def test_forwarded_position(self):
        s = {"call": "AG7JC-3", "lat": 32.71, "lon": -117.16, "acc": 5, "t": 10 ** 9, "src": "hf"}
        text = hf_mail.build_message("AG7JC-2", markers.forward_body(s), extra=markers.forward_headers(s))
        msg = hf_mail.parse_message(text)
        msg["callsign"] = "AG7JC-2"
        f = markers.forwarded_from(msg)
        self.assertEqual((f["call"], f["lat"], f["acc"], f["t"], f["via"], f["by"]),
                         ("AG7JC-3", 32.71, 5.0, 10 ** 9, "hf", "AG7JC-2"))
        self.assertIn("not live", text)
        self.assertEqual(positions.from_hf([dict(msg, time=datetime.now())]), [])   # not AG7JC-2's position


class Store(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "markers.json")

    def test_save_load_and_expire(self):
        s = markers.Store(self.path)
        s.add(markers.new("meet", "A", "", 1, 2, "X", 60, now=100))
        s.add(markers.new("camp", "B", "", 1, 2, "Y", None, now=100))
        s.save()
        s2 = markers.Store(self.path)
        self.assertEqual(len(s2.items), 2)
        self.assertEqual([m["name"] for m in s2.active(now=1000)], ["B"])
        self.assertEqual(s2.prune(now=1000), 1)

    def test_take_in_once_and_not_my_own(self):
        m = markers.new("meet", "Lot", "", 32.0, -117.0, "AG7JC-3", None)
        msg = hf_mail.parse_message(hf_mail.build_message("AG7JC-3", markers.body(m), extra=markers.headers(m)))
        msg["time"] = datetime.now()
        s = markers.Store(self.path)
        self.assertEqual(len(s.take_in([msg], me="AG7JC-2")), 1)
        self.assertEqual(len(s.take_in([msg], me="AG7JC-2")), 0)
        s.remove(s.items[0]["id"])                       # hidden: doesn't come back
        self.assertEqual(len(s.take_in([msg], me="AG7JC-2")), 0)
        s2 = markers.Store(os.path.join(self.d, "other.json"))
        self.assertEqual(len(s2.take_in([msg], me="AG7JC-3")), 0)


class Aprs(unittest.TestCase):
    def test_object(self):
        info = aprs.object_info("Trailhead lot", 32.71, -117.16, "camp", "meet 15:00", now=0)
        self.assertTrue(info.startswith(";Trailhead*010000z3242.60N/11709.60W;"))
        self.assertTrue(info.endswith("meet 15:00"))
        self.assertEqual(len(info.split("*")[0]), 10)     # ; + 9-character name


class Destination(unittest.TestCase):
    def test_there_and_back(self):
        lat, lon = positions.destination(32.0, -117.0, 48, 32)
        self.assertAlmostEqual(positions.distance_km((32.0, -117.0), (lat, lon)), 32, delta=0.01)
        self.assertAlmostEqual(positions.bearing_deg((32.0, -117.0), (lat, lon)), 48, delta=0.05)


if __name__ == "__main__":
    unittest.main()
