"""Encryption mode changes reach Mercury: it reads [crypto] only when it starts.

Dec 10 on the MSI: ENCRYPTED ONLY was set while Mercury ran with encryption off; two messages went
in the clear and the ENC tag stayed dim. Now the running mode is tracked, a mismatch shows RESTART,
picking a mode with Mercury running asks to restart it, ENCRYPTED ONLY is never set without that
restart, and the restart doesn't count as "HF stopped" (which would turn it straight back off)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import mercury_crypto as mcr
import process_manager as pm
import status_bar


def cfg(mode="off", hold="session"):
    return {"mercury": {"mycall": "AG7JC-2", "peers": ["AG7JC"], "crypto": {"mode": mode, "hold": hold},
                        "base_port": 8300, "outgoing_dir": "/tmp/ogc-cif-out", "incoming_dir": "/tmp/ogc-cif-in",
                        "startup_timeout": 2},
            "radios": {"TX-500": {}}}


class Pending(unittest.TestCase):
    def test_pending(self):
        self.assertFalse(mcr.pending(cfg("required"), None))           # Mercury not running
        self.assertFalse(mcr.pending(cfg("required"), "required"))
        self.assertTrue(mcr.pending(cfg("required"), "off"))
        self.assertTrue(mcr.pending(cfg("off"), "optional"))
        self.assertIn("still running with OFF", mcr.pending_text(cfg("required"), "off"))

    def test_status_bar(self):
        base = {"emcon": 1}
        m = status_bar.model(dict(base, crypto={"armed": True, "pending": True, "text": "t"}))
        self.assertEqual(m["enc"][:2], ("RESTART", "pending"))
        m = status_bar.model(dict(base, crypto={"armed": True, "pending": False, "link": None, "text": "t",
                                                "mode": "required"}))
        self.assertEqual(m["enc"][:2], ("ENC ONLY", "armed"))
        m = status_bar.model(dict(base, crypto={"armed": True, "pending": False, "link": None, "text": "t",
                                                "mode": "optional"}))
        self.assertEqual(m["enc"][:2], ("MIXED", "mixed"))           # may still come up clear (Dec 21)
        m = status_bar.model(dict(base, crypto={"armed": True, "link": "enc", "text": "t"}))
        self.assertEqual(m["enc"][:2], ("ENC", "live"))
        self.assertIsNone(status_bar.model(base)["enc"])


class Stack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        p = mock.patch("config.save_config")
        p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(mcr, "apply_ini", return_value=Path(self.tmp) / "mercury.ini")
        p2.start()
        self.addCleanup(p2.stop)

    def start(self, st):
        class Merc:
            is_running = True

            def start(self):
                return True

            def stop(self):
                pass
        with mock.patch.object(pm, "ManagedProcess", lambda *a, **k: Merc()), \
                mock.patch.object(st, "port_open", side_effect=[False, True, True, True]), \
                mock.patch.object(st, "mercury_cmd", return_value=["/usr/bin/mercury"]), \
                mock.patch.object(mcr, "check_start", return_value=None), \
                mock.patch.object(st, "_start_connector", return_value=True), \
                mock.patch.object(pm, "RIG_SETTLE_S", 0), mock.patch("time.sleep"):
            st.rigctld = mock.Mock(is_running=True)
            st.rigctld_radio = "TX-500"
            return st.start_mercury("TX-500")

    def test_start_records_the_mode_and_stop_clears_it(self):
        c = cfg("required", "always")
        st = pm.OffGridStack(c)
        ok, _ = self.start(st)
        self.assertTrue(ok)
        self.assertEqual(st.crypto_running, "required")
        st.stop_mercury()
        self.assertIsNone(st.crypto_running)

    def test_restart_keeps_until_hf_stops(self):
        c = cfg("required", "session")
        st = pm.OffGridStack(c)
        self.start(st)
        st.crypto_keep = True                        # restarting to put the mode in force
        st.stop_mercury()
        self.assertEqual(c["mercury"]["crypto"]["mode"], "required")
        self.assertFalse(st.crypto_keep)
        self.start(st)
        st.stop_mercury()                            # a real stop: "until HF stops" turns it off
        self.assertEqual(c["mercury"]["crypto"]["mode"], "off")


try:
    import gi  # noqa: F401
    gi.require_version("Gtk", "4.0")
    import radio_settings_gtk as rs
    HAVE_GTK = True
except (ImportError, ValueError):
    HAVE_GTK = False


@unittest.skipUnless(HAVE_GTK, "GTK not available")
class Picker(unittest.TestCase):
    def make(self, mode="off", running="off"):
        w = mock.Mock()
        w.cfg = cfg(mode, "always")
        w.stack.mercury_running = running is not None
        w.stack.crypto_running = running
        w.stack.crypto_keep = False
        self.asked = []
        w.ask.side_effect = lambda heading, body, cb, responses, default=None, **k: self.asked.append(
            (heading, body, cb, [r[0] for r in responses]))
        r = rs.RadioSettings.__new__(rs.RadioSettings)
        r.w = w
        r.fill_enc = mock.Mock()
        r._restart_mercury = mock.Mock()
        p = mock.patch("config.save_config")
        p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch.object(mcr, "apply_ini")
        p2.start()
        self.addCleanup(p2.stop)
        return r, w

    def test_mixed_clear_unless_needed_no_restart(self):
        r, w = self.make("off", running="off")
        r._pick_mode("optional")                 # default links: clear -- Mercury already runs as it should
        self.asked[0][2]("on")
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(w.cfg["mercury"]["crypto"]["mode"], "optional")
        r._restart_mercury.assert_not_called()
        self.assertFalse(mcr.pending(w.cfg, w.stack.crypto_running))

    def test_encrypted_only_needs_the_restart(self):
        r, w = self.make("off", running="off")
        r._pick_mode("required")
        self.assertEqual(self.asked[0][0], "Turn on encryption?")
        self.asked[0][2]("on")
        heading, body, cb, ids = self.asked[1]
        self.assertEqual(heading, "Restart Mercury for ENCRYPTED ONLY?")
        self.assertEqual(ids, ["cancel", "restart"])                 # no "Later" for ENCRYPTED ONLY
        cb("cancel")
        self.assertEqual(w.cfg["mercury"]["crypto"]["mode"], "off")  # not set without the restart
        r.fill_enc.assert_called()
        cb("restart")
        self.assertEqual(w.cfg["mercury"]["crypto"]["mode"], "required")
        r._restart_mercury.assert_called_once_with(keep_crypto=True)

    def test_mixed_can_wait(self):
        r, w = self.make("off", running="off")
        mcr.set_links(w.cfg, "always")           # encrypt every link: Mercury must restart for it
        r._pick_mode("optional")
        self.asked[0][2]("on")
        heading, _body, cb, ids = self.asked[1]
        self.assertEqual(ids, ["cancel", "later", "restart"])
        cb("later")
        self.assertEqual(w.cfg["mercury"]["crypto"]["mode"], "optional")
        r._restart_mercury.assert_not_called()
        self.assertTrue(mcr.pending(w.cfg, w.stack.crypto_running))  # the lamps say RESTART

    def test_hf_off_no_restart_question(self):
        r, w = self.make("off", running=None)
        r._pick_mode("required")
        self.asked[0][2]("on")
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(w.cfg["mercury"]["crypto"]["mode"], "required")
        r._restart_mercury.assert_not_called()

    def test_back_to_what_is_running(self):
        r, w = self.make("optional", running="off")                 # chose MIXED, Later; then back to OFF
        r._pick_mode("off")
        self.assertEqual(self.asked, [])
        self.assertEqual(w.cfg["mercury"]["crypto"]["mode"], "off")


if __name__ == "__main__":
    unittest.main()
