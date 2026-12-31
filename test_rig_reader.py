import os
import tempfile
import time
import types
import unittest

import gi
gi.require_version("Gtk", "4.0")

import rig_display_gtk as rd


class FakeProc:
    def __init__(self, running=True):
        self.is_running = running
        self.stopped = False

    def stop(self):
        self.stopped = True
        self.is_running = False


def make(**kw):
    dev = tempfile.NamedTemporaryFile(delete=False).name
    stack = types.SimpleNamespace(mercury_running=False, modem73_running=False, rigctld=None, rigctld_radio=None)
    w = types.SimpleNamespace(_radio="KX3", _lent=False, _hf_busy=None, stack=stack,
                              cfg={"radios": {"KX3": {"device": dev, "hamlib_model": 2045, "rigctld_port": 45991}}},
                              _log=lambda *_a: None)
    for k, v in kw.items():
        setattr(w, k, v)
    d = rd.RigDisplay.__new__(rd.RigDisplay)          # just the reading logic, no widgets
    d.w = w
    d._reader, d._reader_busy, d._reader_tried, d._page_seen, d._last = False, False, -1e9, time.monotonic(), {}
    return d, w, dev


class MayRead(unittest.TestCase):
    def test_hf_off_radio_plugged_in(self):
        d, w, _dev = make()
        self.assertTrue(d._may_read())

    def test_not_when_something_else_has_it(self):
        for change in ({"stack_mercury": True}, {"_lent": True}, {"_hf_busy": "mercury"}):
            d, w, _dev = make()
            if "stack_mercury" in change:
                w.stack.mercury_running = True
            else:
                for k, v in change.items():
                    setattr(w, k, v)
            self.assertFalse(d._may_read(), change)

    def test_not_when_switched_off_or_unplugged(self):
        d, w, dev = make()
        w.cfg["rig_display"] = {"read_when_off": False}
        self.assertFalse(d._may_read())
        d, w, dev = make()
        os.unlink(dev)
        self.assertFalse(d._may_read())


class StopReader(unittest.TestCase):
    def test_gives_the_port_back(self):
        d, w, _dev = make()
        p = FakeProc()
        w.stack.rigctld, w.stack.rigctld_radio, d._reader, d._reader_proc = p, "KX3", True, p
        d.stop_reader()
        time.sleep(0.05)
        self.assertTrue(p.stopped)
        self.assertFalse(d._reader)

    def test_never_takes_it_from_hf(self):
        d, w, _dev = make()
        p = FakeProc()
        w.stack.rigctld, w.stack.mercury_running, d._reader = p, True, True
        d.stop_reader()
        time.sleep(0.05)
        self.assertFalse(p.stopped)                       # Mercury reuses it now: leave it

    def test_never_stops_one_hf_started(self):
        # Dec 21 on -3: Mercury restarted (clear again) with its own rigctld, and the page's linger ran out
        # while the DATA check ran (Mercury not running yet) -- it stopped HF's rigctld, rig_open failed
        d, w, _dev = make()
        mine, hfs = FakeProc(), FakeProc()
        w.stack.rigctld, d._reader, d._reader_proc = hfs, True, mine
        d.stop_reader()
        time.sleep(0.05)
        self.assertFalse(hfs.stopped)
        self.assertFalse(d._reader)

    def test_never_while_hf_is_starting(self):
        # Dec 21 on -2: HF restarted on the rigctld the page had started; the DATA check runs before
        # Mercury counts as running -- the linger must not stop it then either
        d, w, _dev = make()
        p = FakeProc()
        w.stack.rigctld, d._reader, d._reader_proc, w._hf_busy = p, True, p, "mercury"
        d.stop_reader()
        time.sleep(0.05)
        self.assertFalse(p.stopped)


class EncLamp(unittest.TestCase):
    def test_on_demand_restart_isnt_a_warning(self):
        import status_bar
        import mercury_crypto as mcr
        cfg = {"mercury": {"crypto": {"mode": "optional", "links": "clear", "needed": True}}}
        self.assertIn("by itself", mcr.pending_text(cfg, "off"))
        m = status_bar.model({"emcon": 1, "crypto": {"armed": True, "pending": True, "auto": True, "on": True,
                                                      "text": "t"}})
        self.assertEqual(m["enc"][:2], ("ENC NEXT", "mixed"))
        cfg["mercury"]["crypto"]["links"] = "always"
        self.assertIn("Restart Mercury", mcr.pending_text(cfg, "off"))


if __name__ == "__main__":
    unittest.main()
