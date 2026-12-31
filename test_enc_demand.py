"""MIXED, links clear unless a message needs it (Dec 21)."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import enc_hold
import hf_mail
import home_key
import mercury_crypto as mcr
import page_messages as pmod


class Setting(unittest.TestCase):
    def test_run_mode(self):
        cfg = {}
        self.assertEqual(mcr.run_mode(cfg), "off")
        mcr.set_mode(cfg, "optional")
        self.assertEqual(mcr.settings(cfg)["links"], "clear")      # the default
        self.assertEqual(mcr.run_mode(cfg), "off")
        self.assertTrue(mcr.on_demand(cfg))
        mcr.set_needed(cfg, True)
        self.assertEqual(mcr.run_mode(cfg), "optional")
        mcr.set_needed(cfg, False)
        mcr.set_links(cfg, "always")
        self.assertEqual(mcr.run_mode(cfg), "optional")
        self.assertFalse(mcr.on_demand(cfg))
        mcr.set_mode(cfg, "required")
        self.assertEqual(mcr.run_mode(cfg), "required")

    def test_pending_uses_run_mode(self):
        cfg = {}
        mcr.set_mode(cfg, "optional")
        self.assertFalse(mcr.pending(cfg, "off"))
        mcr.set_needed(cfg, True)
        self.assertTrue(mcr.pending(cfg, "off"))

    def test_session_end_clears_needed_quietly(self):
        cfg = {}
        mcr.set_mode(cfg, "optional")
        mcr.set_hold(cfg, "always")
        mcr.set_needed(cfg, True)
        self.assertFalse(mcr.end_of_session(cfg))                # mode unchanged: nothing to say
        self.assertFalse(mcr.settings(cfg)["needed"])


def win(tmp, running=True, crypto_running="off", link=None):
    w = mock.Mock()
    mc = {"mycall": "AG7JC-2", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-3", "AG7JC-4"],
          "outgoing_dir": str(Path(tmp) / "out"), "sent_dir": str(Path(tmp) / "sent"),
          "crypto": {"mode": "optional", "hold": "always"}}
    w.cfg = {"mercury": mc}
    w.stack.mercury_running = running
    w.stack.crypto_running = crypto_running
    w.stack.mercury_cmd = lambda r: ["/usr/bin/mercury"]
    w._link_state = link
    w._enc_pulls = {}
    w._enc_restart_until = 0
    w._enc_nosodium_said = False
    w._enc_call_due = False
    w._hangup_since = None
    w._hangup_check_set = False
    w.ENC_PULL_S = pmod.MessagesMixin.ENC_PULL_S
    for n in ("_enc_need_check", "_enc_wanted", "_enc_can_encrypt", "_enc_call", "_enc_pull_done", "_hanging_up",
              "_home_key_likeliest"):
        setattr(w, n, getattr(pmod.MessagesMixin, n).__get__(w))
    w._home_key_prefer = lambda: []
    logs = []
    w._log = logs.append
    return w, logs


class Demand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for p in (mock.patch("config.save_config"), mock.patch.object(mcr, "apply_ini"),
                  mock.patch.object(mcr, "has_crypto", return_value=True),
                  mock.patch.object(pmod, "GLib")):
            p.start()
            self.addCleanup(p.stop)
        self.glib = pmod.GLib

    def hold(self, w, peer="AG7JC"):
        enc_hold.hold(w.cfg["mercury"], peer, enc_hold.mark("from: AG7JC-2\n\nhi"), w.cfg["mercury"]["sent_dir"])

    def test_locked_mail_turns_it_on_restarts_and_calls(self):
        w, logs = win(self.tmp)
        self.hold(w)
        w._enc_need_check(call_after=True)
        self.assertTrue(mcr.settings(w.cfg)["needed"])
        w.stop_mercury.assert_called_once()
        self.assertTrue(w.stack.crypto_keep)
        delays = [c.args[0] for c in self.glib.timeout_add.call_args_list]
        self.assertIn(9000, delays)                                # the call, once Mercury is back
        self.assertTrue(any("encryption on for now" in ln for ln in logs))

    def test_not_mid_link(self):
        w, logs = win(self.tmp, link="connected")
        self.hold(w)
        w._enc_need_check()
        self.assertTrue(mcr.settings(w.cfg)["needed"])
        w.stop_mercury.assert_not_called()                        # after the link
        w._link_state = "idle"
        w._enc_need_check()
        w.stop_mercury.assert_called_once()

    def test_note_mid_link_still_calls_after(self):
        w, logs = win(self.tmp, link="connected")
        w._enc_need_check(pull="AG7JC-2")                       # the note arrives during a link
        w.stop_mercury.assert_not_called()
        w._link_state = "idle"
        w._enc_need_check()                                     # the link's end: restart -- and the call
        w.stop_mercury.assert_called_once()
        delays = [c.args[0] for c in self.glib.timeout_add.call_args_list]
        self.assertIn(9000, delays)
        self.assertFalse(w._enc_call_due)

    def test_waits_for_mercury_to_hang_up(self):
        """Dec 22: the session ended, the restart came 1 s later and cut Mercury's hang-up short."""
        w, logs = win(self.tmp, crypto_running="optional")
        mcr.set_needed(w.cfg, True)
        w._hangup_since = time.time()                           # DISCONNECTING seen, TNC: DISCONNECTED not yet
        w._enc_need_check()
        w.stop_mercury.assert_not_called()
        self.glib.timeout_add_seconds.assert_called_once()      # a check anyway, at the most
        w._hangup_since = None                                  # TNC: DISCONNECTED
        w._enc_need_check()
        w.stop_mercury.assert_called_once()

    def test_hang_up_never_waits_forever(self):
        w, logs = win(self.tmp, crypto_running="optional")
        mcr.set_needed(w.cfg, True)
        w._hangup_since = time.time() - hf_mail.HANGUP_MAX - 1
        w._enc_need_check()
        w.stop_mercury.assert_called_once()

    def test_hangup_lines(self):
        self.assertEqual(hf_mail.hangup_from_line("DISCONNECTING BY TIMEOUT..."), "start")
        self.assertEqual(hf_mail.hangup_from_line("[INF] [arq-fsm] Teardown starts (caller), 0 ms"), "start")
        self.assertEqual(hf_mail.hangup_from_line("TNC: DISCONNECTED"), "end")
        self.assertEqual(hf_mail.hangup_from_line("[INF] [arq] Disconnected (the host was told)"), "end")
        self.assertIsNone(hf_mail.hangup_from_line("[tcp-ctl] Control client disconnected"))

    def test_nothing_left_back_to_clear(self):
        w, logs = win(self.tmp, crypto_running="optional")
        mcr.set_needed(w.cfg, True)
        w._enc_need_check()
        self.assertFalse(mcr.settings(w.cfg)["needed"])
        w.stop_mercury.assert_called_once()
        self.assertTrue(any("back in the clear" in ln for ln in logs))

    def test_pull_from_a_flag_then_done(self):
        w, logs = win(self.tmp)
        w._enc_need_check(pull="AG7JC")
        self.assertTrue(mcr.settings(w.cfg)["needed"])
        self.assertIn("AG7JC", w._enc_pulls)
        w._enc_pull_done("ag7jc")
        self.assertEqual(w._enc_pulls, {})

    def test_hf_off_just_sets_it(self):
        w, logs = win(self.tmp, running=False)
        self.hold(w)
        w._enc_need_check()
        self.assertTrue(mcr.settings(w.cfg)["needed"])
        w.stop_mercury.assert_not_called()

    def test_encrypt_always_leaves_it(self):
        w, logs = win(self.tmp)
        mcr.set_links(w.cfg, "always")
        self.hold(w)
        w._enc_need_check()
        self.assertFalse(mcr.settings(w.cfg)["needed"])
        w.stop_mercury.assert_not_called()

    def test_no_libsodium(self):
        w, logs = win(self.tmp)
        self.hold(w)
        with mock.patch.object(mcr, "has_crypto", return_value=False):
            w._enc_need_check()
        self.assertFalse(mcr.settings(w.cfg)["needed"])
        w.alert.assert_called_once()

    def test_call_uses_the_standin_that_said_so(self):
        d = tempfile.mkdtemp()
        with mock.patch.object(mcr, "key_dir", lambda dd=None: Path(dd) if dd else Path(d)):
            mcr.add_peer("AG7JC", bytes([1]) * 32)
            mcr.add_peer("AG7JC-4", bytes([4]) * 32)
            w, logs = win(self.tmp)
            w._home_key_prefer = lambda: ["AG7JC-4"]
            w._enc_call(["AG7JC"])
            self.assertEqual((Path(d) / "peers" / "AG7JC.pub").read_bytes(), bytes([4]) * 32)
            self.assertTrue(any("with AG7JC-4's key" in ln for ln in logs))
            self.assertTrue((Path(self.tmp) / "out" / "AG7JC").is_dir())

    def test_encrypted_only_tries_the_standins_key(self):
        """Dec 22: in ENCRYPTED ONLY every call to AG7JC went with home's key while -4 stood in."""
        d = tempfile.mkdtemp()
        with mock.patch.object(mcr, "key_dir", lambda dd=None: Path(dd) if dd else Path(d)):
            mcr.add_peer("AG7JC", bytes([1]) * 32)
            mcr.add_peer("AG7JC-4", bytes([4]) * 32)
            for mode, links in (("required", "clear"), ("optional", "always")):
                (Path(d) / "peers" / "AG7JC.pub").write_bytes(bytes([1]) * 32)
                w, logs = win(self.tmp, crypto_running=mode)
                mcr.set_mode(w.cfg, mode)
                mcr.set_links(w.cfg, links)
                w._home_key_prefer = lambda: ["AG7JC-4"]
                w._link_state = "connected"
                w._enc_need_check()
                self.assertEqual((Path(d) / "peers" / "AG7JC.pub").read_bytes(), bytes([1]) * 32)  # not mid-call
                w._link_state = "idle"
                w._enc_need_check()
                self.assertEqual((Path(d) / "peers" / "AG7JC.pub").read_bytes(), bytes([4]) * 32, mode)
                self.assertTrue(any("use AG7JC-4's key" in ln for ln in logs))


class UseLikeliest(unittest.TestCase):
    def test_only_a_claimant_moves_it(self):
        d = tempfile.mkdtemp()
        mcr.add_peer("AG7JC", bytes([1]) * 32, d)
        mcr.add_peer("AG7JC-4", bytes([4]) * 32, d)
        mc = {"mycall": "AG7JC-2", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-4"]}
        self.assertEqual(home_key.use_likeliest(mc, [], d), "AG7JC")
        self.assertEqual(home_key.use_likeliest(mc, ["AG7JC-9", "AG7JC-4"], d), "AG7JC-4")
        self.assertEqual((Path(d) / "peers" / "AG7JC.pub").read_bytes(), bytes([4]) * 32)


class StandinTell(unittest.TestCase):
    def test_once_per_takeover(self):
        w = mock.Mock()
        w.cfg = {"mercury": {"mycall": "AG7JC-4", "peers": ["AG7JC"], "acting_home": "AG7JC", "acting_since": 100,
                             "field_stations": ["AG7JC-2", "AG7JC-3", "AG7JC-4"]}}
        w._standin_told = None
        w._my_key.return_value = b"k"
        w._send_notice.return_value = {"kind": "home"}
        tell = pmod.MessagesMixin._standin_tell.__get__(w)
        tell("AG7JC-2")
        tell("AG7JC-2")
        tell("AG7JC")                                     # home's callsign: never
        tell("N0FAKE")                                    # not ours: never
        w._send_notice.assert_called_once_with("home", ["AG7JC-2"], to_home=False, routes={"AG7JC-2": "direct"},
                                               home="AG7JC", acting=True)
        w.cfg["mercury"]["acting_since"] = 200            # a new take-over: told again
        tell("AG7JC-2")
        self.assertEqual(w._send_notice.call_count, 2)

    def test_not_acting(self):
        w = mock.Mock()
        w.cfg = {"mercury": {"mycall": "AG7JC-4", "peers": ["AG7JC"], "field_stations": ["AG7JC-2"]}}
        pmod.MessagesMixin._standin_tell(w, "AG7JC-2")
        w._send_notice.assert_not_called()


class Peer(unittest.TestCase):
    def test_acting_peer_isnt_home(self):
        import page_plan
        w = mock.Mock()
        w.cfg = {"mercury": {"mycall": "AG7JC-4", "peers": ["AG7JC"], "acting_home": "AG7JC"}}
        w.lights = {"link": mock.Mock(), "tx": mock.Mock()}
        page_plan.PlanMixin._set_mail_link(w, "connected", "TNC: CONNECTED AG7JC-2 AG7JC 2300")
        self.assertEqual(w._link_peer, "AG7JC-2")


if __name__ == "__main__":
    unittest.main()


class StandinRelease(unittest.TestCase):
    def test_release_to_standin_and_back(self):
        tmp = tempfile.mkdtemp()
        mc = {"mycall": "AG7JC-2", "outgoing_dir": str(Path(tmp) / "out"), "sent_dir": str(Path(tmp) / "sent")}
        enc_hold.hold(mc, "AG7JC", enc_hold.mark("from: AG7JC-2\nto: AG7JC-3\n\nhi"), mc["sent_dir"])
        moved = enc_hold.release_to_standin(mc, "AG7JC", "AG7JC-4")
        self.assertEqual(list(moved.values()), ["AG7JC"])
        name = next(iter(moved))
        self.assertTrue((Path(tmp) / "out" / "AG7JC-4" / name).exists())
        back = enc_hold.take_back(mc, set(moved), moved)
        self.assertEqual(back, [name])
        self.assertIn(name, [p.name for p in enc_hold.held(mc)["AG7JC"]])        # under home again

    def test_window_only_for_the_proven_standin(self):
        import gtk_app
        d = tempfile.mkdtemp()
        with mock.patch.object(mcr, "key_dir", lambda dd=None: Path(dd) if dd else Path(d)):
            mcr.add_peer("AG7JC", bytes([1]) * 32)
            mcr.add_peer("AG7JC-4", bytes([4]) * 32)
            w = mock.Mock()
            w.cfg = {"mercury": {"mycall": "AG7JC-2", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-4"]}}
            w.home_state = lambda: {"state": "standin", "who": "AG7JC-4"}
            w._home_answered = None
            w._link_fp = mcr.fingerprint(bytes([4]) * 32).replace(" ", "")
            f = gtk_app.OffGridWindow._standin_link_home.__get__(w)
            self.assertEqual(f("AG7JC-4"), "AG7JC")
            w._link_fp = mcr.fingerprint(bytes([1]) * 32).replace(" ", "")      # someone else's key
            self.assertIsNone(f("AG7JC-4"))
            w._link_fp = mcr.fingerprint(bytes([4]) * 32).replace(" ", "")
            w.home_state = lambda: {"state": "home", "who": None}                # nobody said so
            self.assertIsNone(f("AG7JC-4"))
            w.cfg["mercury"]["standin_ok"] = []                                   # not allowed
            w._home_answered = ("AG7JC-4", time.time())
            self.assertIsNone(f("AG7JC-4"))
