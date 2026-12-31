"""While Mercury (or modem73) connects to rigctld, nothing else in OffGrid opens rigctld.

rigctld up to Hamlib 4.7 can close a new client's socket while it is still tearing down the last
one; with the Radio page reading the KX3 every 2.5 s, Mercury's rig_open() then waited until
rigctld was stopped and OffGrid said "Mercury never opened port 8300"."""
import unittest
from unittest import mock

import process_manager as pm


def stack():
    cfg = {"mercury": {"mycall": "AG7JC-4", "peers": ["AG7JC"], "base_port": 8300,
                       "outgoing_dir": "/tmp/ogc-rq-out", "incoming_dir": "/tmp/ogc-rq-in",
                       "startup_timeout": 2},
           "radios": {"KX3": {}}}
    s = pm.OffGridStack(cfg)
    s.rigctld = mock.Mock(is_running=True)
    s.rigctld_radio = "KX3"
    return s


class RigQuiet(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(pm, "RIG_SETTLE_S", 0)
        p.start()
        self.addCleanup(p.stop)

    def test_quiet_from_data_check_until_mercury_is_listening(self):
        s = stack()
        seen = []
        s.prepare_radio.append(lambda radio, why: seen.append(("prepare", s.rig_quiet)))
        settle = s.rig_settle
        s.rig_settle = lambda: (seen.append(("settle", s.rig_quiet)), settle())

        class Merc:
            is_running = True

            def start(self_):
                seen.append(("mercury", s.rig_quiet))
                return True
        with mock.patch.object(pm, "ManagedProcess", lambda *a, **k: Merc()), \
                mock.patch.object(s, "port_open", side_effect=lambda port, **k: next(listening)), \
                mock.patch.object(s, "mercury_cmd", return_value=["/usr/bin/mercury"]), \
                mock.patch("mercury_crypto.check_start", return_value=None), \
                mock.patch.object(s, "_start_connector", return_value=True), \
                mock.patch("time.sleep"):
            listening = iter([False, False, True])   # 8300 free before start, then Mercury listening
            ok, _msg = s.start_mercury("KX3")
        self.assertTrue(ok)
        self.assertEqual([k for k, _ in seen], ["prepare", "settle", "mercury"])
        self.assertTrue(all(q for _, q in seen))
        self.assertFalse(s.rig_quiet)

    def test_quiet_cleared_when_mercury_fails(self):
        s = stack()
        with mock.patch.object(s, "port_open", return_value=False), \
                mock.patch.object(s, "mercury_cmd", return_value=["/usr/bin/mercury"]), \
                mock.patch("mercury_crypto.check_start", return_value="built without encryption"):
            ok, _msg = s.start_mercury("KX3")
        self.assertFalse(ok)
        self.assertFalse(s.rig_quiet)

    def test_quiet_cleared_on_exception(self):
        s = stack()
        s.prepare_radio.append(lambda r, w: None)
        with mock.patch.object(s, "port_open", return_value=False), \
                mock.patch.object(s, "mercury_cmd", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                s.start_mercury("KX3")
        self.assertFalse(s.rig_quiet)


class RadioPageKeepsOff(unittest.TestCase):
    def test_tick_does_not_poll_while_quiet(self):
        try:
            import rig_display_gtk as rd
        except (ImportError, ValueError) as e:
            self.skipTest(f"GTK not available: {e}")
        obj = rd.RigDisplay.__new__(rd.RigDisplay) if hasattr(rd, "RigDisplay") else None
        if obj is None:
            self.skipTest("no RigDisplay class")
        w = mock.Mock(_console=True, _radio="KX3")
        w.stack = mock.Mock(rig_quiet=True)
        obj.w = w
        obj.box = mock.Mock(get_mapped=lambda: True)
        obj.strips = []
        obj._reader = False
        obj._page_seen = 0
        obj._busy = False
        obj._last = {}
        obj._polled_at = 0.0
        obj._want_caps = lambda: None
        obj.caps = lambda: None
        with mock.patch.object(rd, "ask_rigctld") as ask, \
                mock.patch.object(obj, "_rigctld_port", return_value=4534, create=True):
            self.assertTrue(obj._tick())
            ask.assert_not_called()
            w.stack.rig_quiet = False                # and it does read once HF is in
            with mock.patch.object(rd.threading, "Thread") as th:
                obj._tick()
            th.assert_called_once()


if __name__ == "__main__":
    unittest.main()
