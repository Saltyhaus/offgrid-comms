"""The 'held' flag: on a clear link, tell the other station encrypted-only mail waits for it (Dec 20)."""
import tempfile
import unittest
from pathlib import Path

import enc_hold
import hf_mail
import standin


class Flag(unittest.TestCase):
    def setUp(self):
        r = Path(tempfile.mkdtemp())
        self.mc = {"incoming_dir": str(r / "in"), "outgoing_dir": str(r / "out"), "sent_dir": str(r / "sent"),
                   "mycall": "AG7JC-3", "peers": ["AG7JC"]}
        for k in ("incoming_dir", "outgoing_dir", "sent_dir"):
            Path(self.mc[k]).mkdir()

    def test_flag_is_count_only_and_plain(self):
        t = enc_hold.build_flag("ag7jc-3", 2)
        m = hf_mail.parse_message(t)
        self.assertEqual((m["type"], m["callsign"], m["held"]), ("held", "AG7JC-3", "2"))
        self.assertNotIn("to", m)                         # never relayed
        self.assertTrue(enc_hold.is_flag(m))
        self.assertIn("1 message here", enc_hold.build_flag("AG7JC-3", 1))

    def test_one_flag_waiting_and_dropped_at_link_end(self):
        enc_hold.send_flag(self.mc, "AG7JC-4", 1)
        enc_hold.send_flag(self.mc, "AG7JC-4", 2)
        hf_mail.queue_message(self.mc["outgoing_dir"], "AG7JC-4", hf_mail.build_message("AG7JC-3", "hi"))
        files = list((Path(self.mc["outgoing_dir"]) / "AG7JC-4").iterdir())
        flags = [p for p in files if "type: held" in p.read_text()]
        self.assertEqual(len(flags), 1)
        self.assertIn("held: 2", flags[0].read_text())
        self.assertEqual(enc_hold.drop_flags(self.mc), 1)
        self.assertEqual(len(list((Path(self.mc["outgoing_dir"]) / "AG7JC-4").iterdir())), 1)   # the message stays

    def test_receiver_files_it_quietly(self):
        (Path(self.mc["incoming_dir"]) / "msg_1.txt").write_text(enc_hold.build_flag("AG7JC-4", 2))
        self.assertEqual(hf_mail.conversation(self.mc["incoming_dir"], self.mc["sent_dir"], set()), [])
        m = hf_mail.parse_message(enc_hold.build_flag("AG7JC-4", 2))
        self.assertFalse(standin.holds_for_home(m, "AG7JC-3", "AG7JC"))

    def test_advice(self):
        self.assertIn("OFF", enc_hold.flag_advice("off", "AG7JC-4", ["AG7JC-4"]))
        self.assertIn("no key for AG7JC-4", enc_hold.flag_advice("optional", "AG7JC-4", ["AG7JC-2"]))
        self.assertIn("doesn't have this station's key", enc_hold.flag_advice("optional", "AG7JC-4", ["ag7jc-4"]))


class Receiver(unittest.TestCase):
    def test_new_flag_asks_once_and_call_back_polls(self):
        import types
        import page_messages as pm
        r = Path(tempfile.mkdtemp())
        mc = {"incoming_dir": str(r / "in"), "outgoing_dir": str(r / "out"), "mycall": "AG7JC-4"}
        Path(mc["incoming_dir"]).mkdir()
        asked, logs = [], []
        w = types.SimpleNamespace(cfg={"mercury": mc}, _log=logs.append, toast=lambda *_: None,
                                  ask=lambda title, body, cb, *a, **k: asked.append((title, body, cb)))
        go = lambda quiet=False: pm.MessagesMixin._note_held_flags(w, quiet)
        (Path(mc["incoming_dir"]) / "msg_0.txt").write_text(enc_hold.build_flag("AG7JC-3", 1))
        go(quiet=True)                                   # at start: old ones say nothing
        go()
        self.assertEqual(asked, [])
        (Path(mc["incoming_dir"]) / "msg_1.txt").write_text(enc_hold.build_flag("AG7JC-3", 2))
        go()
        go()
        self.assertEqual(len(asked), 1)
        title, body, cb = asked[0]
        self.assertEqual(title, "AG7JC-3 holds 2 messages for you")
        self.assertIn("OFF", body)                       # no crypto settings: encryption is off here
        self.assertIn("97.113", body)                    # turning it on shows the rule first
        self.assertLess(len(body), 200)                  # fits the tablet
        # home writes its flag under one name each time: a newer one still asks (Dec 21)
        import os
        f = Path(mc["incoming_dir"]) / "held_flag.txt"
        f.write_text(enc_hold.build_flag("AG7JC", 1))
        os.utime(f, (1_800_000_000, 1_800_000_000))
        go()
        f.write_text(enc_hold.build_flag("AG7JC", 2))
        os.utime(f, (1_800_000_100, 1_800_000_100))
        go()
        self.assertEqual([t for t, _b, _c in asked][1:], ["AG7JC holds 1 message for you", "AG7JC holds 2 messages for you"])
        # Turn on MIXED and call: mode set, Mercury not running -> the call goes in now
        import mercury_crypto
        w.cfg["mercury"]["outgoing_dir"] = mc["outgoing_dir"]
        w.stack = types.SimpleNamespace(mercury_running=False, mercury_cmd=lambda r: ["/usr/bin/mercury"])
        w._radio = "TX-500"
        w.alert = lambda *a: self.fail(a)
        has, mercury_crypto.has_crypto = mercury_crypto.has_crypto, lambda b: None
        w._update_status_line = lambda: None
        w._show_compose = lambda: None
        import config as cfgmod
        cfgmod_save, cfgmod.save_config = cfgmod.save_config, lambda *a, **k: None
        apply_ini, mercury_crypto.apply_ini = mercury_crypto.apply_ini, lambda *a: None
        w.cfg["mercury"].setdefault("crypto", {})["links"] = "always"   # encrypt every link: the call goes now
        try:
            pm.MessagesMixin._enc_on_and_call(w, "AG7JC")
        finally:
            cfgmod.save_config, mercury_crypto.apply_ini, mercury_crypto.has_crypto = cfgmod_save, apply_ini, has
        self.assertEqual(mercury_crypto.settings(w.cfg)["mode"], "optional")
        self.assertIn("type: poll", next((Path(mc["outgoing_dir"]) / "AG7JC").iterdir()).read_text())
        # a Mercury built without libsodium: says so, changes nothing
        mercury_crypto.set_mode(w.cfg, "off")
        alerts = []
        w.alert = lambda *a: alerts.append(a)
        mercury_crypto.has_crypto = lambda b: False
        try:
            pm.MessagesMixin._enc_on_and_call(w, "AG7JC")
        finally:
            mercury_crypto.has_crypto = has
        self.assertEqual(mercury_crypto.settings(w.cfg)["mode"], "off")
        self.assertIn("libsodium", alerts[0][1])


if __name__ == "__main__":
    unittest.main()
