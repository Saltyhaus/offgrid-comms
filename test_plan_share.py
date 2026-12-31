"""Sharing comm plans and PACE: payload, detection, received items, Use."""

import json
import tempfile
import unittest
from pathlib import Path

import comm_plans as cp
import hf_mail
import plan_share as ps

PLAN = {"name": "Family nets", "author": "AG7JC", "license": "mine", "version": 3, "enabled": True,
        "nets": [{"name": "Evening", "freq_mhz": 7.107, "mode": "JS8", "windows": "daily 03:00-03:30"}],
        "templates": [{"name": "OK", "text": "{call} OK {grid}"}]}


class Payload(unittest.TestCase):
    def test_hf_message_round_trip(self):
        body = ps.share_body("plan", PLAN)
        self.assertTrue(body.startswith('Comm plan "Family nets" v3 -- 1 net. Open it in OffGrid'))
        msg = hf_mail.parse_message(hf_mail.build_message("AG7JC-3", body, category="plan", to="AG7JC-4"))
        self.assertEqual((msg["category"], msg["to"]), ("plan", "AG7JC-4"))
        kind, p = ps.detect(msg["body"])
        self.assertEqual(kind, "plan")
        self.assertEqual(p["name"], "Family nets")
        self.assertEqual(p["version"], 3)
        self.assertFalse(p["enabled"])                       # never arrives switched on
        self.assertEqual(p["nets"][0]["windows"], [{"day": "daily", "start": "03:00", "end": "03:30"}])

    def test_plain_on_the_air(self):
        body = ps.share_body("plan", PLAN)
        self.assertTrue(body.isprintable() or "\n" in body)
        self.assertIn('"freq_mhz":7.107', body)              # readable JSON, no compression

    def test_survives_home_rewrapping(self):
        body = ps.share_body("plan", PLAN).replace("\n", " ")
        self.assertEqual(ps.detect(body)[1]["name"], "Family nets")

    def test_pace_round_trip(self):
        steps = [cp.clean_step(s) for s in cp.example_pace()]
        kind, d = ps.detect(ps.share_body("pace", steps, owner="AG7JC-3"))
        self.assertEqual(kind, "pace")
        self.assertEqual(d["owner"], "AG7JC-3")
        self.assertEqual([s["level"] for s in d["steps"]], ["P", "A", "C", "E"])

    def test_marker_text_and_bare_file(self):
        self.assertEqual(ps.detect(ps.plan_text(PLAN))[0], "plan")
        self.assertEqual(ps.detect(json.dumps(PLAN))[1]["name"], "Family nets")
        self.assertEqual(ps.detect(json.dumps({"steps": cp.example_pace()}))[0], "pace")

    def test_junk_is_none(self):
        for t in ("", "hello", "OFFGRID-PLAN 1 no json", "OFFGRID-PLAN 1\n{broken", '{"no": "name"}',
                  "OFFGRID-PACE 1\n{\"steps\": []}", 'OFFGRID-PLAN 1\n{"name": "x", "nets": [{"name": ""}]}'):
            self.assertIsNone(ps.detect(t), t)


class Received(unittest.TestCase):
    def setUp(self):
        self.rx = Path(tempfile.mkdtemp())
        self.plans = Path(tempfile.mkdtemp())

    def test_noted_once_per_message(self):
        _k, p = ps.detect(ps.plan_text(PLAN))
        self.assertIsNotNone(ps.note_received("plan", p, "AG7JC-3", "msg_1.txt", d=self.rx))
        self.assertIsNone(ps.note_received("plan", p, "AG7JC-3", "msg_1.txt", d=self.rx))
        self.assertEqual(len(ps.received(d=self.rx)), 1)
        ps.mark("msg_1.txt", "ignored", d=self.rx)
        self.assertEqual(ps.received(d=self.rx), [])
        self.assertIsNone(ps.note_received("plan", p, "AG7JC-3", "msg_1.txt", d=self.rx))   # stays ignored

    def test_compare_and_use(self):
        _k, p = ps.detect(ps.plan_text(PLAN))
        self.assertEqual(ps.compare(p, [])[0], "new")
        saved = ps.use_plan(p, self.plans)
        self.assertFalse(saved["enabled"])
        saved["enabled"] = True
        cp.save(saved, self.plans)
        mine = cp.load_all(self.plans)
        self.assertEqual(ps.compare(p, mine)[0], "same")
        newer = dict(p, version=4, notes="new times")
        self.assertEqual(ps.compare(newer, mine)[0], "newer")
        self.assertEqual(ps.compare(dict(p, version=2), mine)[0], "older")
        self.assertEqual(ps.compare(dict(p, notes="changed"), mine)[0], "newer")   # same number, new content
        ps.use_plan(newer, self.plans)
        after = cp.load_all(self.plans)
        self.assertEqual(len(after), 1)                       # replaced, not added
        self.assertEqual((after[0]["version"], after[0]["notes"], after[0]["enabled"]), (4, "new times", True))


class Versions(unittest.TestCase):
    def test_default_version(self):
        self.assertEqual(cp.validate({"name": "x"})["version"], 1)


if __name__ == "__main__":
    unittest.main()
