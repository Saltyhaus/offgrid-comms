"""Security plans: presets and custom names, private files, levels, suggested EMCON, banner, nets by level."""

import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import comm_plans as cp
import emcon
import features
import fsp

PLAN = {
    "format": "offgrid-fsp/1", "name": "Test Plan", "version": 2, "author": "N0CALL",
    "scale": {"preset": "marsec", "title": "Family MARSEC"},
    "levels": [
        {"n": 1, "what": "All normal"},
        {"n": 2, "what": "Something is going on", "bring": "radios, water", "emcon": 2},
        {"n": 3, "what": "Get together", "where": "Rally 2", "rally": "r2", "emcon": 3, "my_emcon": 3,
         "checkins": "top of each hour, 5 min"},
    ],
    "rally": [{"id": "r1", "name": "Home"}, {"id": "r2", "name": "Second place", "details": "the corner park"}],
    "contacts": [{"name": "Someone", "role": "out of area", "phone": "555-0100"}],
    "nets": [{"name": "Daily", "freq_mhz": 7.2, "mode": "Voice", "windows": "daily 15:00-15:30"},
             {"name": "Activation", "freq_mhz": 146.52, "mode": "Voice", "windows": "daily 16:00-16:30",
              "min_level": 2}],
}


class Validate(unittest.TestCase):
    def test_preset_fills_names(self):
        p = fsp.validate(PLAN)
        self.assertEqual([lv["name"] for lv in p["levels"]], ["MARSEC 1", "MARSEC 2", "MARSEC 3"])
        self.assertEqual([lv["color"] for lv in p["levels"]], ["green", "amber", "red"])
        self.assertEqual(p["levels"][1]["bring"], ["radios", "water"])
        self.assertEqual(p["emcon_names"], ["Routine", "Essential", "Silence", "Blackout"])

    def test_ares_and_plain(self):
        a = fsp.validate(dict(PLAN, scale={"preset": "ares"}))
        self.assertEqual([lv["name"] for lv in a["levels"]], ["Standby", "Alert", "Activated"])
        self.assertEqual(fsp.level_label(a, 2), "Alert (2)")
        self.assertEqual(fsp.level_label(fsp.validate(PLAN), 2), "MARSEC 2")
        b = fsp.validate(dict(PLAN, scale={"preset": "plain"}))
        self.assertEqual(b["levels"][2]["name"], "High")

    def test_custom_needs_names_and_takes_colours(self):
        with self.assertRaises(ValueError):
            fsp.validate(dict(PLAN, scale={"preset": "custom"}))
        lv = [{"n": 1, "name": "Calm", "color": "blue"}, {"n": 2, "name": "Watch", "color": "orange"},
              {"n": 3, "name": "Go", "color": "purple"}]
        p = fsp.validate(dict(PLAN, scale={"preset": "custom", "title": "Condition"}, levels=lv))
        self.assertEqual([x["color"] for x in p["levels"]], ["blue", "orange", "purple"])
        with self.assertRaises(ValueError):
            fsp.validate(dict(PLAN, levels=[{"n": 1, "color": "pink"}]))

    def test_bad_things_are_readable_errors(self):
        for bad in ({}, {"name": ""}, dict(PLAN, levels=[{}, {}, {}, {}]), dict(PLAN, format="other/9"),
                    dict(PLAN, emcon_names=["a", "b"]), dict(PLAN, levels=[{"n": 3, "rally": "nowhere"}])):
            with self.assertRaises(ValueError):
                fsp.validate(bad)

    def test_custom_emcon_names(self):
        p = fsp.validate(dict(PLAN, emcon_names=["Open", "Quiet", "Silent", "Dark"]))
        emcon.set_names(p["emcon_names"])
        try:
            self.assertEqual(emcon.label(3), "EMCON 3 · Silent")
            self.assertTrue(emcon.allows(3, "mail_manual"))       # what a level does doesn't change
            self.assertFalse(emcon.allows(3, "mail_auto"))
        finally:
            emcon.set_names(None)
        self.assertEqual(emcon.label(3), "EMCON 3 · Silence")


class Files(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()) / "fsp"

    def test_saved_private(self):
        p = fsp.save(PLAN, self.d)
        self.assertTrue(fsp.is_private(p["_file"]))
        self.assertEqual(stat.S_IMODE(os.stat(self.d).st_mode), 0o700)
        self.assertEqual(fsp.load_all(self.d)[0]["name"], "Test Plan")

    def test_import_compare_use(self):
        src = Path(tempfile.mkdtemp()) / "usb-copy.json"
        src.write_text(json.dumps(PLAN))
        got, env = fsp.read_file(src)
        self.assertIsNone(env)
        self.assertEqual(fsp.compare(got, [])[0], "new")
        fsp.use(got, self.d)
        mine = fsp.load_all(self.d)
        self.assertEqual(fsp.compare(got, mine)[0], "same")
        newer = fsp.validate(dict(PLAN, version=3))
        self.assertEqual(fsp.compare(newer, mine)[0], "newer")
        fsp.use(newer, self.d)
        self.assertEqual([p["version"] for p in fsp.load_all(self.d)], [3])      # replaced, not added
        self.assertEqual(fsp.compare(fsp.validate(PLAN), fsp.load_all(self.d))[0], "older")

    def test_export_private(self):
        out = Path(tempfile.mkdtemp()) / "fsp.json"
        fsp.export(fsp.save(PLAN, self.d), out)
        self.assertTrue(fsp.is_private(out))
        self.assertNotIn("_file", json.loads(out.read_text()))

    def test_state_round_trip(self):
        path = Path(tempfile.mkdtemp()) / "state.json"
        s = fsp.load_state(path)
        self.assertEqual((s["level"], s["status"], s["drill"]), (1, 1, False))
        s = fsp.set_status(fsp.set_level(s, 2, by="AG7JC"), 3)
        fsp.save_state(s, path)
        again = fsp.load_state(path)
        self.assertEqual((again["level"], again["level_by"], again["status"]), (2, "AG7JC", 3))
        self.assertTrue(fsp.is_private(path))

    def test_active(self):
        a = fsp.save(PLAN, self.d)
        b = fsp.save(dict(PLAN, name="Other"), self.d)
        plans = fsp.load_all(self.d)
        self.assertIsNone(fsp.active(plans, {"active": ""}))
        self.assertEqual(fsp.active(plans, {"active": b["_id"]})["name"], "Other")
        self.assertEqual(fsp.active([a], {"active": ""})["name"], "Test Plan")   # the only one


class Levels(unittest.TestCase):
    def setUp(self):
        self.p = fsp.validate(PLAN)
        self.s = fsp.load_state(Path(tempfile.mkdtemp()) / "none.json")

    def test_suggest_tighter_of_level_and_status(self):
        self.assertEqual(fsp.suggest_emcon(self.p, 1, 1), 1)
        self.assertEqual(fsp.suggest_emcon(self.p, 2, 1), 2)
        self.assertEqual(fsp.suggest_emcon(self.p, 1, 3), 3)          # hot zone here, family normal
        self.assertEqual(fsp.suggest_emcon(self.p, 3, 2), 3)

    def test_suggestion_up_and_down(self):
        up = fsp.set_level(self.s, 2)
        self.assertEqual(fsp.suggestion(self.p, up, 1, self.s), (2, "MARSEC 2"))
        self.assertIsNone(fsp.suggestion(self.p, up, 2, self.s))     # already there
        self.assertIsNone(fsp.suggestion(self.p, up, 3, self.s))     # tighter by choice: leave it
        down = fsp.set_level(up, 1)
        self.assertEqual(fsp.suggestion(self.p, down, 2, up), (1, "MARSEC 1"))
        self.assertIsNone(fsp.suggestion(self.p, down, 2, None))
        hot = fsp.set_status(self.s, 3)
        self.assertEqual(fsp.suggestion(self.p, hot, 1, self.s), (3, "MARSEC 1 + your status MARSEC 3"))

    def test_banner(self):
        self.assertFalse(fsp.banner(self.p, self.s)["show"])
        self.assertFalse(fsp.banner(None, self.s)["show"])
        b = fsp.banner(self.p, fsp.set_level(self.s, 2))
        self.assertEqual((b["show"], b["color"]), (True, "amber"))
        self.assertIn("MARSEC 2", b["title"])
        self.assertTrue(b["title"].startswith("Family MARSEC 2 · Heightened"), b["title"])
        a = fsp.validate(dict(PLAN, scale={"preset": "ares"}))
        self.assertEqual(fsp.display_name(a, 2), "Activation: Alert")
        b = fsp.banner(self.p, dict(fsp.set_status(self.s, 3), drill=True))
        self.assertEqual(b["color"], "red")
        self.assertTrue(b["title"].startswith("DRILL"))
        self.assertEqual(b["sub"], "You: MARSEC 3")

    def test_level_text(self):
        t = dict(fsp.level_text(self.p, 3))
        self.assertEqual(t["Rally point"], "Second place -- the corner park")
        self.assertEqual(t["EMCON"], "3 · Silence suggested")
        self.assertIn("Check-ins", t)

    def test_nets_by_level(self):
        plan = fsp.as_comm_plan(self.p)
        now = datetime(2026, 11, 21, 14, 0, tzinfo=timezone.utc)
        self.assertEqual(cp.next_window([plan], now)["net"]["name"], "Daily")
        now = datetime(2026, 11, 21, 15, 45, tzinfo=timezone.utc)
        self.assertEqual(cp.next_window([plan], now)["net"]["name"], "Daily")       # tomorrow's; Activation skipped
        self.assertEqual(cp.next_window([plan], now, level=2)["net"]["name"], "Activation")

    def test_comm_plan_keeps_min_level(self):
        p = cp.validate({"name": "x", "nets": [{"name": "a", "min_level": 3}, {"name": "b", "min_level": "junk"}]})
        self.assertEqual([n["min_level"] for n in p["nets"]], [3, 1])

    def test_template(self):
        t = fsp.template("ares", name="Club plan")
        self.assertEqual(t["levels"][0]["name"], "Standby")
        self.assertEqual(t["rally"][0]["name"], "Home")


class TemplateParts(unittest.TestCase):
    FULL = dict(PLAN,
                how_heard="Voice on the repeater", lowering="Back to 1.",
                levels=[{"n": 1}, {"n": 2, "triggers": "Red flag", "family": ["Radios on"], "operator": ["Watch nets"]},
                        {"n": 3}],
                pace=[{"level": "p", "title": "Repeater", "note": "the club repeater"}, {"level": "A", "title": "Simplex"}],
                phases=[{"name": "Muster", "items": ["Everyone accounted for", "Injuries checked"]}],
                standing_orders=[{"text": "Battery below 25% -> EMCON 3",
                                  "rule": {"kind": "battery_below", "value": 25, "suggest_emcon": 3}},
                                 {"text": "Home silent 2 h", "rule": {"kind": "home_silent_min", "value": 120}}],
                caches=[{"where": "Home", "what": "radios", "checked": "2026-11-01"},
                        {"where": "Boat", "what": "water", "checked": ""}],
                kit={"name": "MARSEC 3 kit", "order": ["Router", "Zima"], "items": [{"item": "Router"}]},
                disaster={"enter": ["Life at risk"], "script": "EMERGENCY x3"},
                drills=[{"every": "Monthly", "what": "Radio check", "last": "2026-11-01"}])

    def test_round_trip_and_defaults(self):
        p = fsp.validate(self.FULL)
        self.assertEqual(p["pace"][0]["level"], "P")
        self.assertEqual(p["phases"][0]["from_level"], 3)
        self.assertEqual(fsp.battery_order(p)["rule"], {"kind": "battery_below", "value": 25, "suggest_emcon": 3})
        self.assertEqual(fsp.validate(json.loads(json.dumps(p))), p)      # saved file reads back the same
        bare = fsp.validate(PLAN)                                          # a phase-1 file: nothing extra
        self.assertEqual((bare["pace"], bare["phases"], bare["kit"], bare["disaster"]), ([], [], None, None))
        self.assertIsNone(fsp.battery_order(bare))

    def test_short_level_text(self):
        p = fsp.validate(dict(PLAN, pace=self.FULL["pace"]))
        heads = [h for h, _t in fsp.level_text(p, 3, short=True)]
        self.assertEqual(heads, ["What's happening", "Where to go", "Check-ins", "EMCON"])
        self.assertNotIn("PACE", heads)

    def test_level_text_shows_split_and_pace(self):
        p = fsp.validate(self.FULL)
        t = dict(fsp.level_text(p, 2))
        self.assertEqual((t["Set off by"], t["Family does"], t["Operators do"]), ("Red flag", "Radios on", "Watch nets"))
        self.assertEqual(t["PACE"], "P: Repeater → A: Simplex")
        self.assertEqual(dict(fsp.level_text(p, 1))["Lowering"], "Back to 1.")

    def test_bad_parts(self):
        for bad in (dict(PLAN, standing_orders=[{"text": "x", "rule": {"kind": "moon_phase"}}]),
                    dict(PLAN, caches=[{"where": "Home", "checked": "Nov 1"}])):
            with self.assertRaises(ValueError):
                fsp.validate(bad)

    def test_stale_checks_and_ticks_reset(self):
        import datetime as dt
        p = fsp.validate(self.FULL)
        self.assertEqual(fsp.stale_checks(p, today=dt.date(2026, 12, 1)), ["Boat: never checked"])
        self.assertEqual(len(fsp.stale_checks(p, today=dt.date(2028, 1, 1))), 2)
        s = dict(fsp.load_state(Path(tempfile.mkdtemp()) / "x.json"), checks={"muster-x": 1.0})
        self.assertEqual(fsp.set_level(s, 3)["checks"], {"muster-x": 1.0})
        self.assertEqual(fsp.set_level(s, 1)["checks"], {})


class CheckinMinutes(unittest.TestCase):
    def test_number_wins_then_wording(self):
        lv = [{"n": 1, "checkins": "None"}, {"n": 2, "checkins": "Every 4 hours."},
              {"n": 3, "checkins": "On arrival, then every hour on the hour.", "checkin_min": 0}]
        p = fsp.validate(dict(PLAN, levels=lv))
        self.assertEqual([fsp.checkin_minutes(p, n) for n in (1, 2, 3)], [0, 240, 60])
        lv[1]["checkin_min"] = 180                      # the number is what apps act on
        p = fsp.validate(dict(PLAN, levels=lv))
        self.assertEqual(fsp.checkin_minutes(p, 2), 180)

    def test_wording_forms(self):
        for text, mins in (("every 30 min", 30), ("Every 2 hrs", 120), ("hourly", 60),
                           ("top of each hour, 5 min", 60), ("on arrival", 0), ("", 0)):
            p = fsp.validate(dict(PLAN, levels=[{"n": 1, "checkins": text}]))
            self.assertEqual(fsp.checkin_minutes(p, 1), mins, text)

    def test_bad_number_clamped(self):
        p = fsp.validate(dict(PLAN, levels=[{"n": 1, "checkin_min": "lots"}, {"n": 2, "checkin_min": 99999}]))
        self.assertEqual((p["levels"][0]["checkin_min"], p["levels"][1]["checkin_min"]), (0, 1440))


class Features(unittest.TestCase):
    def test_defaults_on_and_switch(self):
        cfg = {}
        self.assertTrue(features.on(cfg, "attachments"))
        features.set_on(cfg, "attachments", False)
        self.assertFalse(features.on(cfg, "attachments"))
        self.assertTrue(features.on(cfg, "mesh"))




class PlanLevels(unittest.TestCase):
    def test_each_plan_keeps_its_own_level(self):
        import tempfile
        from pathlib import Path
        sp = Path(tempfile.mkdtemp()) / "state.json"
        st = fsp.load_state(sp)
        st = fsp.switch_active(st, "family")
        st = fsp.set_level(st, 2, by="AG7JC")
        st = fsp.set_status(st, 2)
        st = fsp.switch_active(st, "ares")                    # an activation
        self.assertEqual((st["active"], st["level"], st["status"]), ("ares", 1, 2))   # status is yours: stays
        st = fsp.set_level(st, 3, by="EC")
        st = fsp.set_level_of(st, "boat", 2, by="AG7JC")      # a notice for a plan that isn't active
        fsp.save_state(st, sp)
        st = fsp.load_state(sp)
        self.assertEqual(fsp.plan_level(st, "family")[:2], (2, "AG7JC"))
        self.assertEqual(fsp.plan_level(st, "ares")[0], 3)
        self.assertEqual(fsp.plan_level(st, "boat")[0], 2)
        st = fsp.switch_active(st, "family")
        self.assertEqual((st["level"], st["level_by"]), (2, "AG7JC"))
        self.assertEqual(fsp.plan_level(st, "ares")[:2], (3, "EC"))
        self.assertIs(fsp.switch_active(st, "family")["level"], 2)                   # same plan: nothing changes


if __name__ == "__main__":
    unittest.main()
