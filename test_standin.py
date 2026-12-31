"""Shack in a box: standing in for home."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import hf_mail
import standin


class StandIn(unittest.TestCase):
    def setUp(self):
        r = Path(tempfile.mkdtemp())
        self.mc = {"incoming_dir": str(r / "incoming"), "outgoing_dir": str(r / "outgoing"),
                   "mycall": "AG7JC-3", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-4"]}
        Path(self.mc["incoming_dir"]).mkdir()
        Path(self.mc["outgoing_dir"]).mkdir()

    def arrive(self, name, text):
        (Path(self.mc["incoming_dir"]) / name).write_text(text)
        m = hf_mail.parse_message(text)
        m["file"] = name
        return m

    def test_connector_args(self):
        self.assertEqual(standin.connector_args(self.mc), [])
        self.assertEqual(standin.connector_peers(self.mc), ["AG7JC", "AG7JC-2", "AG7JC-4"])
        self.mc["acting_home"] = "AG7JC"
        self.assertEqual(standin.connector_args(self.mc), ["-A", "AG7JC"])
        self.assertEqual(standin.connector_peers(self.mc), ["AG7JC-2", "AG7JC-4"])

    def test_off_does_nothing(self):
        m = self.arrive("msg_1.txt", hf_mail.build_message("AG7JC-2", "hi home"))
        self.assertEqual(standin.pass_on([m], "AG7JC-3", self.mc, {}), [])

    def test_relays_and_holds(self):
        self.mc["acting_home"] = "AG7JC"
        a = self.arrive("msg_1.txt", hf_mail.build_message("AG7JC-2", "Meet at rally 2", to="AG7JC-4"))
        b = self.arrive("msg_2.txt", hf_mail.build_message("AG7JC-2", "for HF Desk", category="notice"))
        c = self.arrive("msg_3.txt", "type: poll\ncallsign: AG7JC-2\n\ncheck mail\n")
        d = self.arrive("msg_4.txt", hf_mail.build_message("AG7JC-2", "to me", to="AG7JC-3"))
        log = {}
        done = standin.pass_on([a, b, c, d], "AG7JC-3", self.mc, log)
        self.assertEqual([(to, p.parent.name, h) for _m, to, p, h in done],
                         [("AG7JC-4", "AG7JC-4", False), ("AG7JC", "AG7JC", True)])
        held = hf_mail.parse_message(done[1][2].read_text())
        self.assertEqual((held["callsign"], held["relayed_by"], held["body"]), ("AG7JC-2", "AG7JC-3", "for HF Desk"))
        self.assertEqual([p.name for p in standin.held(self.mc)], [done[1][2].name])
        self.assertTrue(log["msg_2.txt"]["held"])
        self.assertEqual(standin.pass_on([a, b], "AG7JC-3", self.mc, log), [])     # once

    def test_sweep_root(self):
        self.mc["acting_home"] = "AG7JC"
        (Path(self.mc["outgoing_dir"]) / "msg_old.txt").write_text("x")
        self.assertEqual(standin.sweep_root(self.mc), 1)
        self.assertEqual([p.name for p in standin.held(self.mc)], ["msg_old.txt"])

    def test_last_from_home(self):
        t1, t2 = datetime(2026, 11, 1, 10), datetime(2026, 11, 2, 10)
        msgs = [{"callsign": "AG7JC-2", "time": t2}, {"type": "reply", "callsign": "AG7JC-3", "time": t1}]
        self.assertEqual(standin.last_from_home(msgs, "AG7JC"), t1)
        self.assertIsNone(standin.last_from_home(msgs[:1], "AG7JC"))




class HomeState(unittest.TestCase):
    """Claim + 6-hour lease + home heard wins (Dec 6)."""
    MC = {"mycall": "AG7JC-3", "peers": ["AG7JC", "AG7JC-2", "AG7JC-4"],
          "field_stations": ["AG7JC-2", "AG7JC-3", "AG7JC-4"]}

    def msg(self, call, t, relayed_by=""):
        from datetime import datetime
        return {"callsign": call, "time": datetime.fromtimestamp(t), "relayed_by": relayed_by}

    def st(self, claims, msgs, now, mc=None):
        import standin as s
        return s.home_state(mc or self.MC, claims, msgs, now=now)

    def test_claim_holds_then_lapses_and_renews(self):
        claim = {"AG7JC": ("AG7JC-4", "station", False, 1000)}
        self.assertEqual(self.st(claim, [], 1000 + 3600)["state"], "standin")
        self.assertEqual(self.st(claim, [], 1000 + 7 * 3600)["state"], "lapsed")
        # mail from the stand-in renews it
        got = self.st(claim, [self.msg("AG7JC-4", 1000 + 5 * 3600)], 1000 + 9 * 3600)
        self.assertEqual((got["state"], got["who"]), ("standin", "AG7JC-4"))
        # so does mail it relayed for someone else
        got = self.st(claim, [self.msg("AG7JC-2", 1000 + 5 * 3600, relayed_by="AG7JC-4")], 1000 + 9 * 3600)
        self.assertEqual(got["state"], "standin")

    def test_home_heard_after_the_claim_wins(self):
        claim = {"AG7JC": ("AG7JC-4", "station", False, 1000)}
        self.assertEqual(self.st(claim, [self.msg("AG7JC", 1200)], 1300)["state"], "home")
        # home heard before the claim doesn't undo it; home passed on by someone isn't home heard
        self.assertEqual(self.st(claim, [self.msg("AG7JC", 900)], 1300)["state"], "standin")
        self.assertEqual(self.st(claim, [self.msg("AG7JC", 1200, relayed_by="AG7JC-4")], 1300)["state"], "standin")

    def test_only_trusted_and_allowed_stand_ins(self):
        self.assertEqual(self.st({"AG7JC": ("AG7JC-4", "unknown", False, 1000)}, [], 1100)["state"], "unknown")
        self.assertEqual(self.st({"AG7JC": ("N1TEST", "station", False, 1000)}, [], 1100)["state"], "unknown")
        mc = dict(self.MC, standin_ok=["AG7JC-2"])
        self.assertEqual(self.st({"AG7JC": ("AG7JC-4", "station", False, 1000)}, [], 1100, mc)["state"], "unknown")

    def test_self_and_text(self):
        import standin as s
        got = self.st({}, [], 10, dict(self.MC, acting_home="AG7JC", acting_since=5))
        self.assertEqual(got["state"], "self")
        st = self.st({"AG7JC": ("AG7JC-4", "station", False, 1000)}, [self.msg("AG7JC", 500)], 1000 + 7 * 3600)
        self.assertIn("AG7JC-4 was standing in", s.state_text(st))
        self.assertIn("home last heard", s.state_text(st))


if __name__ == "__main__":
    unittest.main()
