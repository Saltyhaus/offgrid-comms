"""Notices: build/parse, signatures and trust, replay, replies, statuses."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import fsp
import hf_mail
import keys
import notices as nt
from test_fsp import PLAN

HAVE = importlib.util.find_spec("cryptography") is not None


@unittest.skipUnless(HAVE, "python3-cryptography isn't installed")
class Notices(unittest.TestCase):
    def setUp(self):
        r = Path(tempfile.mkdtemp())
        self.mk, self.sk = r / "mk", r / "sk"                       # master's and a station's key folders
        self.mpub, self.spub = keys.station_pub(self.mk), keys.station_pub(self.sk)
        self.plan = fsp.validate(PLAN)
        self.mstore, self.sstore = nt.load(r / "m.json"), nt.load(r / "s.json")
        keys.trust("AG7JC-2", self.mpub, "master", "test", d=self.sk)     # the station trusts the master
        keys.trust("AG7JC-4", self.spub, "station", "test", d=self.mk)

    def send(self, kind, store=None, d=None, call="AG7JC-2", role="master", **f):
        return nt.build(kind, call, store or self.mstore, plan=self.plan, role=role, d=d or self.mk, **f)

    def test_level_round_trip_over_hf(self):
        body, n = self.send("level", level=2, drill=True, note="Storm coming in")
        self.assertTrue(body.startswith("DRILL: Family MARSEC 2 (Heightened) -- set by AG7JC-2. Storm coming in"))
        msg = hf_mail.parse_message(hf_mail.build_message("AG7JC-2", body, category="notice", to="AG7JC-4"))
        got, sig = nt.parse(msg["body"])
        self.assertEqual(got, n)
        self.assertEqual(nt.verify(got, sig, d=self.sk), "verified")
        it = nt.note(self.sstore, got, sig, d=self.sk)
        self.assertEqual(it["trust"], "verified")
        self.assertEqual([p["id"] for p in nt.pending(self.sstore)], ["AG7JC-2#1"])
        self.assertIsNone(nt.note(self.sstore, got, sig, d=self.sk))          # same one again: ignored

    def test_rewrapped_by_home_still_parses(self):
        body, n = self.send("level", level=3)
        got, sig = nt.parse(body.replace("\n", " "))
        self.assertEqual(nt.verify(got, sig, d=self.sk), "verified")

    def test_tampered_or_unknown(self):
        body, n = self.send("level", level=2)
        self.assertEqual(nt.verify(*nt.parse(body.replace('"level":2', '"level":3')), d=self.sk), "changed")
        other = Path(tempfile.mkdtemp())
        self.assertEqual(nt.verify(*nt.parse(body), d=other), "unknown")
        self.assertEqual(nt.verify(n, "", d=self.sk), "unsigned")
        self.assertIsNone(nt.parse(body.replace('"v":1', '"v":1,"extra":1')))   # nothing unsigned rides along

    def test_replay_set_aside(self):
        b1, _ = self.send("level", level=2)
        b2, _ = self.send("level", level=3)
        nt.note(self.sstore, *nt.parse(b2), d=self.sk)
        old = nt.note(self.sstore, *nt.parse(b1), d=self.sk)                     # older seq arrives later
        self.assertEqual(old["answer"], "old")
        self.assertEqual(len(nt.pending(self.sstore)), 1)

    def test_status_and_reply(self):
        body, n = self.send("status", store=self.sstore, d=self.sk, call="AG7JC-4", role="station",
                            status=3, recommend=2, grid="dm12ab", note="Fire on the ridge")
        self.assertEqual(body.splitlines()[0], "REAL: AG7JC-4 is at Family MARSEC 3 (Incident). At DM12ab. "
                                               "Recommends Family MARSEC 2 (Heightened). Fire on the ridge")
        nt.sent(self.sstore, n, ["AG7JC-2"])
        got, sig = nt.parse(body)
        it = nt.note(self.mstore, got, sig, d=self.mk)
        self.assertEqual(it["trust"], "station")
        self.assertEqual(nt.station_status(self.mstore), {"AG7JC-4": (3, "station", False)})
        nt.answer(self.mstore, it["id"], "accepted")
        self.assertEqual(nt.pending(self.mstore), [])
        rb, rn = self.send("reply", answer="accepted", ref=it["id"], about="Family MARSEC 3 from AG7JC-4")
        self.assertEqual(rb.splitlines()[0], "AG7JC-2 accepted: Family MARSEC 3 from AG7JC-4.")
        nt.note(self.sstore, *nt.parse(rb), d=self.sk)
        self.assertEqual(self.sstore["items"][0]["answers"], {"AG7JC-2": "accepted"})
        # all clear drops the station from the board
        cb, _ = self.send("status", store=self.sstore, d=self.sk, call="AG7JC-4", role="station", status=1)
        self.assertIn("all clear", cb.splitlines()[0])
        nt.note(self.mstore, *nt.parse(cb), d=self.mk)
        self.assertEqual(nt.station_status(self.mstore), {})

    def test_checkin(self):
        body, n = self.send("checkin", store=self.sstore, d=self.sk, call="AG7JC-4", role="station", grid="DM12ab")
        self.assertEqual(body.splitlines()[0], "REAL: AG7JC-4 checked in · OK. At DM12ab.")
        it = nt.note(self.mstore, *nt.parse(body), d=self.mk)
        self.assertEqual(it["answer"], "-")                       # OK needs no answer
        self.assertEqual(nt.pending(self.mstore), [])
        self.assertEqual(list(nt.last_checkins(self.mstore)), ["AG7JC-4"])
        hb, _ = self.send("checkin", store=self.sstore, d=self.sk, call="AG7JC-4", role="station", help=True,
                          status=3)
        self.assertIn("NEEDS HELP", hb.splitlines()[0])
        nt.note(self.mstore, *nt.parse(hb), d=self.mk)
        self.assertEqual(len(nt.pending(self.mstore)), 1)          # help is put in front of you
        self.assertEqual(nt.station_status(self.mstore), {"AG7JC-4": (3, "station", False)})
        self.assertTrue(nt.last_checkins(self.mstore)["AG7JC-4"][1])

    def test_plan_version_and_drill_report(self):
        body, n = self.send("level", level=2, drill=True)
        nt.sent(self.mstore, n, ["AG7JC-4", "AG7JC-3"])
        got = nt.note(self.sstore, *nt.parse(body), d=self.sk)
        self.assertFalse(nt.plan_behind(got["n"], 2, "Test Plan"))
        self.assertTrue(nt.plan_behind(got["n"], 5, "Test Plan"))
        self.assertIsNone(nt.plan_behind(got["n"], 5, "Other plan"))
        rb, _ = self.send("reply", store=self.sstore, d=self.sk, call="AG7JC-4", role="station",
                          answer="accepted", ref=n["from"] + "#" + str(n["seq"]))
        nt.note(self.mstore, *nt.parse(rb), d=self.mk)
        self.assertEqual(nt.plan_versions(self.mstore), {"AG7JC-4": 2})
        r = nt.report(self.mstore, f"{n['from']}#{n['seq']}", plan=self.plan)
        self.assertEqual(([x["call"] for x in r["rows"]], r["missing"], r["done"]), (["AG7JC-4"], ["AG7JC-3"], False))
        txt = nt.report_text(r)
        self.assertTrue(txt.startswith("DRILL report: DRILL: Family MARSEC 2"))
        self.assertIn("AG7JC-3: no answer yet", txt)

    def test_home_stand_in(self):
        body, n = self.send("home", store=self.sstore, d=self.sk, call="AG7JC-4", role="station",
                            home="ag7jc", acting=True)
        self.assertEqual(body.splitlines()[0], "REAL: AG7JC-4 is answering as AG7JC -- home is off the air. "
                                               "Calls to AG7JC reach AG7JC-4; mail for home waits until it's back.")
        it = nt.note(self.mstore, *nt.parse(body), d=self.mk, now=n["t"] + 1)
        self.assertEqual(it["answer"], "-")
        self.assertEqual(nt.pending(self.mstore), [])
        self.assertEqual(nt.standing_in(self.mstore, now=n["t"] + 1), {"AG7JC": ("AG7JC-4", "station", False)})
        back, n2 = self.send("home", store=self.sstore, d=self.sk, call="AG7JC-4", role="station",
                             home="AG7JC", acting=False, now=n["t"] + 60)
        self.assertIn("handed AG7JC back", back.splitlines()[0])
        nt.note(self.mstore, *nt.parse(back), d=self.mk, now=n2["t"] + 1)
        self.assertEqual(nt.standing_in(self.mstore, now=n2["t"] + 1), {})
        with self.assertRaises(nt.Bad):
            self.send("home", home="not a call", acting=True)

    def test_bad_fields(self):
        for kind, f in (("level", {"level": 5}), ("status", {"status": 2, "grid": "nowhere"}),
                        ("reply", {"answer": "maybe"}), ("other", {})):
            with self.assertRaises(nt.Bad):
                self.send(kind, **f)

    def test_store_private(self):
        p = Path(tempfile.mkdtemp()) / "n" / "notices.json"
        _b, n = self.send("level", level=2)
        nt.sent(self.mstore, n, ["AG7JC-4"])
        nt.save(self.mstore, p)
        self.assertTrue(fsp.is_private(p))
        self.assertEqual(nt.load(p)["seq"], 1)
        self.assertEqual(json.loads(p.read_text())["items"][0]["to"], ["AG7JC-4"])


if __name__ == "__main__":
    unittest.main()
