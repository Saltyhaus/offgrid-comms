"""Comm plans and PACE."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import comm_plans as cp
import gps_clock

PLAN = {"name": "Regional Net (sample)", "author": "Net coordinator", "license": "CC BY-SA 4.0",
        "enabled": True, "remind_min": 15, "monitor_tail_min": 5,
        "nets": [{"name": "NA regional", "freq_mhz": "7.107", "mode": "JS8", "windows": "fri 01:00-03:00",
                  "groups": "@REGIONAL @FLASH"},
                 {"name": "NA-EUR bridge", "freq_mhz": 14.107, "mode": "JS8",
                  "windows": [{"day": "sat", "start": "18:00", "end": "19:00"}]}],
        "templates": [{"name": "Check-in", "text": "{call} QRV {grid}"}]}


class Windows(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(cp.parse_windows("thu 01:00-03:00, daily 1200-1230"),
                         [{"day": "thu", "start": "01:00", "end": "03:00"},
                          {"day": "daily", "start": "12:00", "end": "12:30"}])
        with self.assertRaises(ValueError):
            cp.parse_windows("thursday night")
        with self.assertRaises(ValueError):
            cp.parse_windows("mon 25:00-26:00")

    def test_next_and_live(self):
        p = cp.validate(PLAN)
        thu = datetime(2026, 11, 19, 20, 0, tzinfo=timezone.utc)          # Thursday 20:00 UTC
        nw = cp.next_window([p], thu)
        self.assertEqual((nw["net"]["name"], nw["live"], nw["start"].hour), ("NA regional", False, 1))
        self.assertEqual(nw["start"].weekday(), 4)                       # Friday 01:00 UTC
        live = cp.next_window([p], datetime(2026, 11, 20, 2, 57, tzinfo=timezone.utc))
        self.assertTrue(live["live"])
        self.assertIn("monitor to the end", cp.describe_window(live, datetime(2026, 11, 20, 2, 57,
                                                                             tzinfo=timezone.utc)))

    def test_off_plans_ignored(self):
        p = cp.validate(dict(PLAN, enabled=False))
        self.assertIsNone(cp.next_window([p]))

    def test_window_past_midnight(self):
        p = cp.validate(dict(PLAN, nets=[{"name": "late", "windows": "sun 23:30-00:30"}]))
        nw = cp.next_window([p], datetime(2026, 11, 22, 23, 50, tzinfo=timezone.utc))
        self.assertTrue(nw["live"])


class Files(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_save_load_import_export(self):
        p = cp.save(PLAN, self.d)
        self.assertEqual(p["nets"][0]["freq_mhz"], 7.107)
        self.assertEqual(p["nets"][0]["groups"], ["@REGIONAL", "@FLASH"])
        out = Path(tempfile.mkdtemp()) / "x.json"
        cp.export(p, out)
        self.assertFalse(json.loads(out.read_text())["enabled"])
        q = cp.import_file(out, self.d)
        self.assertFalse(q["enabled"])                    # imported plans start off
        self.assertEqual(len(cp.load_all(self.d)), 2)     # no overwrite of the first
        cp.delete(q)
        self.assertEqual(len(cp.load_all(self.d)), 1)

    def test_bad_plans(self):
        for bad in ({}, {"name": "x", "nets": [{"name": ""}]},
                    {"name": "x", "nets": [{"name": "n", "freq_mhz": "abc"}]}):
            with self.assertRaises(ValueError):
                cp.validate(bad)
        (self.d / "junk.json").write_text("not json")
        self.assertEqual(cp.load_all(self.d), [])

    def test_templates_and_fill(self):
        p = cp.validate(PLAN)
        names = [t["name"] for t in cp.templates([p])]
        self.assertEqual(names[:4], ["Check-in", "POSREP", "5 W's", "2-minute drill"])
        self.assertIn("Check-in", names[4:])
        self.assertEqual(cp.fill("{call} {time}Z {grid} {other}", call="AG7JC-3", time="0130", grid=""),
                         "AG7JC-3 0130Z ? {other}")

    def test_pace(self):
        f = self.d / "pace.json"
        cp.save_pace(cp.example_pace("AG7JC"), f)
        steps = cp.load_pace(f)
        self.assertEqual([s["level"] for s in steps], ["P", "A", "C", "E"])
        self.assertEqual(steps[0]["action"], {"type": "thread", "target": "AG7JC"})
        self.assertEqual(cp.clean_step({"level": "x", "action": {"type": "rm -rf"}})["action"]["type"], "none")


class Location(unittest.TestCase):
    G = {"grid": "DM12kr", "lat": 32.7157, "lon": -117.1611}

    def test_levels(self):
        self.assertIsNone(gps_clock.location_line("off", self.G))
        self.assertIsNone(gps_clock.location_line("exact", {}))
        self.assertEqual(gps_clock.location_line("grid", self.G), "Location: DM12kr")
        line = gps_clock.location_line("exact", self.G)
        self.assertIn("32.71570, -117.16110 (DM12kr)", line)
        self.assertIn("openstreetmap.org/?mlat=32.71570&mlon=-117.16110", line)


import comm_plans  # noqa: E402


class Overlap(unittest.TestCase):
    """Two nets at once (Dec 2026): both show, the security plan's first, each gets its reminder."""
    def plans(self):
        from datetime import datetime, timezone
        gn = comm_plans.validate({"name": "Regional Net", "enabled": True, "remind_min": 15,
                                  "nets": [{"name": "GN regional", "freq_mhz": 7.107, "mode": "JS8",
                                            "windows": "daily 19:00-20:00"}]})
        fam = comm_plans.validate({"name": "Family", "enabled": True, "remind_min": 10,
                                   "nets": [{"name": "Family check-in", "freq_mhz": 146.52, "mode": "Voice",
                                             "windows": "daily 19:30-19:45"}]})
        fam["_fsp"] = True
        return [gn, fam], datetime(2026, 12, 7, 18, 55, tzinfo=timezone.utc)

    def test_group_security_plan_first(self):
        plans, now = self.plans()
        g = comm_plans.next_windows(plans, now=now)
        self.assertEqual([x["net"]["name"] for x in g], ["Family check-in", "GN regional"])
        self.assertEqual(comm_plans.next_window(plans, now=now)["net"]["name"], "Family check-in")

    def test_every_net_gets_its_reminder(self):
        from datetime import timedelta
        plans, now = self.plans()
        due = comm_plans.due_reminders(plans, now=now)
        self.assertEqual([[x["net"]["name"] for x in grp] for grp in due], [["GN regional"]])
        due = comm_plans.due_reminders(plans, now=now + timedelta(minutes=25))
        self.assertEqual([[x["net"]["name"] for x in grp] for grp in due], [["Family check-in"]])

    def test_today_marks_overlaps(self):
        plans, now = self.plans()
        rows = comm_plans.today_windows(plans, now=now)
        self.assertTrue(all(r["overlaps"] for r in rows))


class EveryDayAndAlways(unittest.TestCase):
    """Dec 17: no day means every day; 'always' means around the clock (times are UTC)."""

    def test_parse(self):
        self.assertEqual(cp.parse_windows("00:00-23:59"), [{"day": "daily", "start": "00:00", "end": "23:59"}])
        self.assertEqual(cp.parse_windows("always"), [cp.ALWAYS])
        self.assertEqual(cp.parse_windows("24/7"), [cp.ALWAYS])
        self.assertEqual(cp.format_windows([cp.ALWAYS]), "always")
        self.assertEqual(cp.parse_windows(cp.format_windows(cp.parse_windows("always, sat 18:00-19:00"))),
                         [cp.ALWAYS, {"day": "sat", "start": "18:00", "end": "19:00"}])

    def test_always_is_live_through_midnight(self):
        from datetime import datetime, timezone
        p = cp.validate({"name": "T", "enabled": True,
                         "nets": [{"name": "n", "freq_mhz": 144.75, "mode": "Voice", "windows": "always"}]})
        for t in (datetime(2026, 12, 18, 5, 21, tzinfo=timezone.utc), datetime(2026, 12, 18, 23, 59, 59, tzinfo=timezone.utc),
                  datetime(2026, 12, 19, 0, 0, 0, tzinfo=timezone.utc)):
            self.assertTrue(cp.next_window([p], now=t)["live"], t)
