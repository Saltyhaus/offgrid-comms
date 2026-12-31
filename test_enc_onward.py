"""Relay and stand-in pass 'encrypt: only' mail on only over an encrypted link (Dec 20)."""
import tempfile
import unittest
from pathlib import Path

import enc_hold
import hf_mail
import relay
import standin


class Onward(unittest.TestCase):
    def setUp(self):
        r = Path(tempfile.mkdtemp())
        self.mc = {"incoming_dir": str(r / "incoming"), "outgoing_dir": str(r / "outgoing"),
                   "mycall": "AG7JC-4", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-3"]}
        Path(self.mc["incoming_dir"]).mkdir()
        Path(self.mc["outgoing_dir"]).mkdir()

    def arrive(self, name, text):
        (Path(self.mc["incoming_dir"]) / name).write_text(text)
        m = hf_mail.parse_message(text)
        m["file"] = name
        return m

    def secret(self, name, **kw):
        return self.arrive(name, enc_hold.mark(hf_mail.build_message("AG7JC-2", "rally 2 at 1800", **kw)))

    def outbox(self, peer):
        d = Path(self.mc["outgoing_dir"]) / peer
        return [p for p in d.iterdir() if "poll" not in p.read_text()] if d.exists() else []

    def test_relay_holds_marked(self):
        m = self.secret("msg_1.txt", to="AG7JC-3", relay="AG7JC-4")
        plain = self.arrive("msg_2.txt", hf_mail.build_message("AG7JC-2", "hi", to="AG7JC-3", relay="AG7JC-4"))
        log = {}
        done = relay.relay_all([m, plain], "AG7JC-4", self.mc, log, crypto_mode="optional")
        self.assertEqual(len(done), 2)
        self.assertTrue(log["msg_1.txt"]["enc_only"])
        self.assertNotIn("enc_only", log["msg_2.txt"])
        held = enc_hold.held(self.mc, "AG7JC-3")
        self.assertEqual(len(held), 1)
        self.assertIn("encrypt: only", held[0].read_text())
        self.assertEqual(len(self.outbox("AG7JC-3")), 1)            # only the plain one; plus a poll to call
        self.assertTrue(any("poll" in p.read_text() for p in (Path(self.mc["outgoing_dir"]) / "AG7JC-3").iterdir()))
        # encrypted link with AG7JC-3: it moves in
        self.assertEqual(enc_hold.release(self.mc, "AG7JC-3"), [held[0].name])

    def test_required_needs_no_hold_off_holds(self):
        m = self.secret("msg_1.txt", to="AG7JC-3", relay="AG7JC-4")
        relay.relay_all([m], "AG7JC-4", self.mc, {}, crypto_mode="required")
        self.assertEqual(enc_hold.held(self.mc), {})
        m2 = self.secret("msg_2.txt", to="AG7JC-3", relay="AG7JC-4")
        relay.relay_all([m2], "AG7JC-4", self.mc, {}, crypto_mode="off")
        self.assertEqual(len(enc_hold.held(self.mc, "AG7JC-3")), 1)    # never in the clear without a choice

    def test_standin_holds_station_and_home_mail(self):
        self.mc["acting_home"] = "AG7JC"
        a = self.secret("msg_1.txt", to="AG7JC-3")
        b = self.arrive("msg_2.txt", enc_hold.mark(hf_mail.build_message("AG7JC-2", "for home", category="notice")))
        log = {}
        done = standin.pass_on([a, b], "AG7JC-4", self.mc, log, crypto_mode="optional")
        self.assertEqual([(to, h) for _m, to, _p, h in done], [("AG7JC-3", False), ("AG7JC", True)])
        self.assertTrue(log["msg_1.txt"]["enc_only"] and log["msg_2.txt"]["enc_only"])
        self.assertEqual(sorted(enc_hold.held(self.mc)), ["AG7JC", "AG7JC-3"])

    def test_old_callers_unchanged(self):
        m = self.secret("msg_1.txt", to="AG7JC-3", relay="AG7JC-4")
        done = relay.relay_all([m], "AG7JC-4", self.mc, {})
        self.assertEqual(done[0][2].parent.name, "AG7JC-3")


if __name__ == "__main__":
    unittest.main()
