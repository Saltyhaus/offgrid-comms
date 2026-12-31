"""Who may answer as home on an encrypted link: home's own key, or a stand-in's (Dec 21)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import home_key
import mercury_crypto as mcr

HOME_PUB = bytes([1]) * 32
S4_PUB = bytes([4]) * 32
S3_PUB = bytes([3]) * 32
ODD_PUB = bytes([9]) * 32


def mc(me="AG7JC-2"):
    return {"mycall": me, "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-3", "AG7JC-4"]}


class Keys(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.mc = mc()
        mcr.add_peer("AG7JC", HOME_PUB, self.d)
        mcr.add_peer("AG7JC-4", S4_PUB, self.d)
        mcr.add_peer("AG7JC-3", S3_PUB, self.d)

    def home_file(self):
        return (Path(self.d) / "peers" / "AG7JC.pub").read_bytes()

    def test_candidates_home_first_then_standins(self):
        self.assertEqual([c for c, _p in home_key.candidates(self.mc, self.d)], ["AG7JC", "AG7JC-3", "AG7JC-4"])
        # home's own key was kept aside the first time
        self.assertEqual((Path(self.d) / "home" / "AG7JC.pub").read_bytes(), HOME_PUB)

    def test_only_allowed_standins(self):
        self.mc["standin_ok"] = ["AG7JC-4"]
        self.assertEqual([c for c, _p in home_key.candidates(self.mc, self.d)], ["AG7JC", "AG7JC-4"])

    def test_rotation_cycles_and_comes_back_to_home(self):
        self.mc["standin_ok"] = ["AG7JC-4"]
        self.assertEqual(home_key.current(self.mc, self.d), "AG7JC")
        self.assertEqual(home_key.try_next(self.mc, self.d), "AG7JC-4")
        self.assertEqual(self.home_file(), S4_PUB)
        self.assertEqual(home_key.current(self.mc, self.d), "AG7JC-4")
        # home's own key isn't lost to the rotation
        self.assertEqual(home_key.candidates(self.mc, self.d)[0], ("AG7JC", HOME_PUB))
        self.assertEqual(home_key.try_next(self.mc, self.d), "AG7JC")
        self.assertEqual(self.home_file(), HOME_PUB)

    def test_restore(self):
        home_key.try_next(self.mc, self.d)
        self.assertTrue(home_key.restore(self.mc, self.d))
        self.assertEqual(self.home_file(), HOME_PUB)
        self.assertFalse(home_key.restore(self.mc, self.d))

    def test_nothing_else_to_try(self):
        self.mc["standin_ok"] = []
        self.assertIsNone(home_key.try_next(self.mc, self.d))
        self.assertEqual(self.home_file(), HOME_PUB)

    def test_never_this_station_or_unknown_keys(self):
        me = mc("AG7JC-4")
        self.assertNotIn("AG7JC-4", [c for c, _p in home_key.candidates(me, self.d)])
        self.assertIsNone(home_key.answered_by(self.mc, mcr.fingerprint(ODD_PUB).replace(" ", ""), self.d))

    def test_answered_by_fingerprint(self):
        fp4 = mcr.fingerprint(S4_PUB).replace(" ", "")
        self.assertEqual(home_key.answered_by(self.mc, fp4, self.d), "AG7JC-4")
        self.assertEqual(home_key.answered_by(self.mc, mcr.fingerprint(HOME_PUB), self.d), "AG7JC")

    def test_key_owner_names_the_standin_not_home(self):
        home_key.try_next(self.mc, self.d)          # AG7JC.pub now holds AG7JC-3's key
        fp3 = mcr.fingerprint(S3_PUB).replace(" ", "")
        self.assertEqual(mcr.key_owner(fp3, self.d), "AG7JC-3")
        self.assertEqual(mcr.key_owner(mcr.fingerprint(HOME_PUB), self.d), "AG7JC")

    def test_new_home_key_by_hand_follows(self):
        home_key.candidates(self.mc, self.d)        # kept copy made
        mcr.add_peer("AG7JC", ODD_PUB, self.d)
        self.assertEqual((Path(self.d) / "home" / "AG7JC.pub").read_bytes(), ODD_PUB)
        mcr.remove_peer("AG7JC", self.d)
        self.assertFalse((Path(self.d) / "home" / "AG7JC.pub").exists())

    def test_home_unknown_when_file_holds_a_standin_key(self):
        mcr.add_peer("AG7JC", S4_PUB, self.d)       # no kept copy, and the file is -4's key
        self.assertIsNone(home_key.home_own(self.mc, self.d))

    def test_applies(self):
        cfg = {"mercury": self.mc}
        self.mc["crypto"] = {"mode": "optional"}
        self.assertTrue(home_key.applies(self.mc, cfg))
        self.mc["crypto"] = {"mode": "off"}
        self.assertFalse(home_key.applies(self.mc, cfg))
        self.mc["crypto"] = {"mode": "optional"}
        self.assertFalse(home_key.applies(dict(self.mc, acting_home="AG7JC"), cfg))
        self.assertFalse(home_key.applies(mc("AG7JC"), cfg))

    def test_events(self):
        self.assertEqual(mcr.event_from_line("[INF] [arq] Connected to AG7JC; encryption handshake started as "
                                             "initiator"), ("hs_start", ("AG7JC", "initiator")))
        self.assertEqual(mcr.event_from_line("[arq-fsm] The peer's application has hung up: ending the session")[0],
                         "hung_up")


class Order(unittest.TestCase):
    """A search tries each key once, likeliest first, and remembers who answered (Dec 21)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.mc = mc("AG7JC-3")
        for c, p in (("AG7JC", HOME_PUB), ("AG7JC-2", bytes([2]) * 32), ("AG7JC-4", S4_PUB)):
            mcr.add_peer(c, p, self.d)

    def test_plain_order_then_each_once_then_round_again(self):
        self.assertEqual(home_key.try_next(self.mc, self.d), "AG7JC-2")
        self.assertEqual(home_key.try_next(self.mc, self.d), "AG7JC-4")
        self.assertEqual(home_key.try_next(self.mc, self.d), "AG7JC")      # all tried: round again
        self.assertEqual(home_key.try_next(self.mc, self.d), "AG7JC-2")

    def test_preferred_standin_first(self):
        self.assertEqual(home_key.try_next(self.mc, self.d, prefer=["AG7JC-4"]), "AG7JC-4")

    def test_last_answered_first_and_remembered(self):
        home_key.try_next(self.mc, self.d, prefer=["AG7JC-4"])
        home_key.answered(self.mc, "AG7JC-4", self.d)
        self.assertEqual(home_key.last_answered(self.d), "AG7JC-4")
        # home came back and answered, then went down again: -4 is still tried first
        self.assertEqual(home_key.try_next(self.mc, self.d), "AG7JC")       # -4 failed: home next
        home_key.answered(self.mc, "AG7JC", self.d)
        self.assertEqual(home_key.try_next(self.mc, self.d), "AG7JC-4")

    def test_standin_fails_goes_home_first(self):
        home_key.try_next(self.mc, self.d, prefer=["AG7JC-4"])
        home_key.answered(self.mc, "AG7JC-4", self.d)
        self.assertEqual(home_key.try_next(self.mc, self.d, prefer=["AG7JC-2"]), "AG7JC")


    def test_restart_mid_search_keeps_going(self):
        """Dec 22: -4's key failed at home; HF restarting must not put -4's key back for the claim."""
        self.assertEqual(home_key.use_likeliest(self.mc, ["AG7JC-4"], self.d), "AG7JC-4")
        self.assertEqual(home_key.try_next(self.mc, self.d, prefer=["AG7JC-4"]), "AG7JC")   # -4 failed
        self.assertEqual(home_key.use_likeliest(self.mc, ["AG7JC-4"], self.d), "AG7JC")     # restart
        home_key.answered(self.mc, "AG7JC", self.d)                                         # good link
        self.assertEqual(home_key.use_likeliest(self.mc, ["AG7JC-4"], self.d), "AG7JC-4")  # a claim counts again

    def test_old_failure_forgotten(self):
        home_key.try_next(self.mc, self.d, prefer=["AG7JC-4"])            # home's key failed: -4 next
        home_key.try_next(self.mc, self.d, prefer=["AG7JC-4"])            # -4 failed too
        st = home_key._state(self.d)
        st["tried_at"] = 1
        home_key._save_state(st, self.d)
        self.assertEqual(home_key.recently_tried(self.d), [])
        self.assertEqual(home_key.use_likeliest(self.mc, ["AG7JC-4"], self.d), "AG7JC-4")


class AppFlow(unittest.TestCase):
    """The window: a failed handshake with home's callsign tries the next key; an encrypted one says who answered."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = mock.patch.object(mcr, "key_dir", lambda d=None: Path(d) if d else Path(self.d))
        self.p.start()
        self.addCleanup(self.p.stop)
        mcr.add_peer("AG7JC", HOME_PUB)
        mcr.add_peer("AG7JC-4", S4_PUB)

    def win(self):
        import gtk_app
        w = mock.Mock()
        m = mc()
        m["standin_ok"] = ["AG7JC-4"]
        m["crypto"] = {"mode": "optional"}
        w.cfg = {"mercury": m}
        for n in ("_crypto_event", "_home_key_applies", "_home_key_answered", "_home_key_link_end",
                  "_home_key_prefer"):
            setattr(w, n, getattr(gtk_app.OffGridWindow, n).__get__(w))
        w._hs = None
        w._home_answered = None
        w._inbox_msgs = []
        w.home_state = lambda: {"state": "unknown", "who": None}
        logs = []
        w._log = logs.append
        return w, logs

    def feed(self, w, *lines):
        out = []
        for ln in lines:
            ev = mcr.event_from_line(ln)
            if ev:
                w._crypto_event(ev, out)
        return out

    def test_hung_up_during_handshake_tries_standin_then_names_it(self):
        w, logs = self.win()
        self.feed(w, "Connected to AG7JC; encryption handshake started as initiator",
                  "The peer's application has hung up: ending the session")
        w._home_key_link_end()
        self.assertTrue(any("uses AG7JC-4's key" in ln for ln in logs))
        self.assertEqual((Path(self.d) / "peers" / "AG7JC.pub").read_bytes(), S4_PUB)
        # next call: AG7JC-4 answers with its own key
        out = self.feed(w, "Connected to AG7JC; encryption handshake started as initiator",
                        "Session encrypted; peer key fingerprint " + mcr.fingerprint(S4_PUB).replace(" ", ""))
        self.assertTrue(any("AG7JC-4 is answering as AG7JC" in ln for ln in out))
        self.assertTrue(any("(AG7JC-4)" in ln for ln in out))
        self.assertEqual(w._home_answered[0], "AG7JC-4")
        w._home_key_link_end()                                    # a good link changes nothing
        self.assertEqual((Path(self.d) / "peers" / "AG7JC.pub").read_bytes(), S4_PUB)

    def test_home_back_turns_the_key_back(self):
        w, logs = self.win()
        mcr.add_peer("AG7JC", HOME_PUB)
        import home_key
        home_key.try_next(w.cfg["mercury"])                      # trying -4's key
        # home calls in, with home's key: wrong key here as responder
        self.feed(w, "Connected to AG7JC; encryption handshake started as responder",
                  "[crypto] handshake failed: wrong key, tampered or replayed")
        w._home_key_link_end()
        self.assertEqual((Path(self.d) / "peers" / "AG7JC.pub").read_bytes(), HOME_PUB)
        self.assertTrue(any("home's own key" in ln for ln in logs))

    def test_relayed_mail_puts_that_standin_first(self):
        import time
        w, logs = self.win()
        mcr.add_peer("AG7JC-3", S3_PUB)
        w.cfg["mercury"]["standin_ok"] = ["AG7JC-3", "AG7JC-4"]
        w._inbox_msgs = [{"callsign": "AG7JC-2", "relayed_by": "AG7JC-4", "time": time.time() - 60}]
        self.feed(w, "Connected to AG7JC; encryption handshake started as initiator",
                  "The peer's application has hung up: ending the session")
        w._home_key_link_end()
        self.assertEqual((Path(self.d) / "peers" / "AG7JC.pub").read_bytes(), S4_PUB)

    def test_other_stations_and_clean_drops_left_alone(self):
        w, logs = self.win()
        self.feed(w, "Connected to AG7JC-3; encryption handshake started as initiator",
                  "The peer's application has hung up: ending the session")
        w._home_key_link_end()
        # a link with home that drops without a hang-up during the handshake (RF): no change
        self.feed(w, "Connected to AG7JC; encryption handshake started as initiator")
        w._home_key_link_end()
        self.assertEqual((Path(self.d) / "peers" / "AG7JC.pub").read_bytes(), HOME_PUB)
        self.assertEqual(logs, [])

    def test_encryption_off_left_alone(self):
        w, logs = self.win()
        w.cfg["mercury"]["crypto"] = {"mode": "off"}
        self.feed(w, "Connected to AG7JC; encryption handshake started as initiator",
                  "The peer's application has hung up: ending the session")
        w._home_key_link_end()
        self.assertEqual((Path(self.d) / "peers" / "AG7JC.pub").read_bytes(), HOME_PUB)



class HomeState(unittest.TestCase):
    """Proven by its key, a stand-in shows as standing in -- no notice needed."""

    def test_answered_shows_standin(self):
        import time
        import page_messages
        w = mock.Mock()
        w.cfg = {"mercury": mc()}
        w._notices = None
        w._inbox_msgs = []
        w._home_answered = None
        w.home_state = page_messages.MessagesMixin.home_state.__get__(w)
        self.assertEqual(w.home_state()["state"], "unknown")
        w._home_answered = ("AG7JC-4", time.time())
        st = w.home_state()
        self.assertEqual((st["state"], st["who"]), ("standin", "AG7JC-4"))
        w._home_answered = ("AG7JC-4", time.time() - 7 * 3600)          # long ago: not believed
        self.assertEqual(w.home_state()["state"], "unknown")


if __name__ == "__main__":
    unittest.main()
