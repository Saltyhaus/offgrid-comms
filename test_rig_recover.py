"""Rig control through a sleep or a USB reset (Dec 11: the MSI slept, the Digirig came back as a new
device, and a rigctld hung on the dead port while CAT still looked up)."""
import os
import tempfile
import threading
import types
import unittest
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib  # noqa: E402

import rig_recover  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class RecoveryBook(unittest.TestCase):
    def test_waits_for_the_port_to_settle(self):
        c = Clock()
        r = rig_recover.Recovery(clock=c)
        r.note("TX-500", "mercury", False, "USB went away")
        self.assertIsNone(r.tick(False))
        self.assertIsNone(r.tick(True))
        c.t += 2
        self.assertIsNone(r.tick(True))
        c.t += 1
        self.assertIsNone(r.tick(False))                      # blipped away again: start over
        self.assertIsNone(r.tick(True))
        c.t += rig_recover.SETTLE_S
        back = r.tick(True)
        self.assertEqual((back["radio"], back["hf"]), ("TX-500", "mercury"))
        self.assertIsNone(r.lost)
        self.assertIsNone(r.tick(True))

    def test_after_waking_waits_longer(self):
        c = Clock()
        r = rig_recover.Recovery(clock=c)
        r.note("TX-500", "off", True, "sleep", wake=True)
        r.woke()
        r.tick(True)
        c.t += rig_recover.SETTLE_S
        self.assertIsNone(r.tick(True))
        c.t += rig_recover.WAKE_SETTLE_S
        self.assertTrue(r.tick(True)["reader"])

    def test_port_present(self):
        with tempfile.NamedTemporaryFile() as f:
            self.assertTrue(rig_recover.port_present({"device": f.name}))
        self.assertFalse(rig_recover.port_present({"device": "/dev/serial/by-id/gone"}))
        self.assertFalse(rig_recover.port_present({}))


def spin(cond, n=200):
    ctx = GLib.MainContext.default()
    for _ in range(n):
        while ctx.pending():
            ctx.iteration(False)
        if cond():
            return True
        threading.Event().wait(0.01)
    return False


class Window(unittest.TestCase):
    """The window's glue (gtk_app), on a stand-in window."""

    def make(self, hf="mercury", dev="/dev/serial/by-id/usb-Digirig-gone"):
        import gtk_app
        W = gtk_app.OffGridWindow
        w = types.SimpleNamespace()
        for m in ("_rig_watch", "_rig_lost", "_rig_restore", "_before_sleep", "_after_wake"):
            setattr(w, m, types.MethodType(getattr(W, m), w))
        rig = mock.Mock(is_running=True)
        w.stack = types.SimpleNamespace(rigctld=rig, rigctld_radio="TX-500")
        w.cfg = {"radios": {"TX-500": {"device": dev}}}
        w._recover = rig_recover.Recovery()
        w._rig_watch_at = 0.0
        w._radio = "TX-500"
        state = {"hf": hf}
        w._hf_state = lambda: state["hf"]
        w.hf_off = mock.Mock(side_effect=lambda: state.update(hf="off"))
        w._hf_clicked = mock.Mock()
        w.rig_display = types.SimpleNamespace(_reader=False)
        w.toast = mock.Mock()
        w._log = mock.Mock()
        return w, rig, state

    def test_usb_gone_then_back(self):
        w, rig, state = self.make()
        w._rig_watch()
        self.assertTrue(spin(lambda: w.hf_off.called))
        rig.stop.assert_called_once()                          # unkey + end it, even if it's hung
        self.assertEqual(w._recover.lost["hf"], "mercury")
        rig.is_running = False
        with tempfile.NamedTemporaryFile() as f:               # the port comes back
            w.cfg["radios"]["TX-500"]["device"] = f.name
            w._rig_watch_at = 0
            w._rig_watch()
            w._recover._back_since -= rig_recover.SETTLE_S + 1
            w._rig_watch_at = 0
            w._rig_watch()
        w._hf_clicked.assert_called_once_with("mercury")      # the usual way, EMCON included

    def test_you_started_it_yourself(self):
        w, rig, state = self.make()
        w._rig_watch()
        spin(lambda: w.hf_off.called)
        state["hf"] = "mercury"                                # pressed HF meanwhile
        w._rig_watch_at = 0
        w._rig_watch()
        self.assertIsNone(w._recover.lost)
        w._hf_clicked.assert_not_called()

    def test_before_sleep_unkeys_then_lets_it_sleep(self):
        with tempfile.NamedTemporaryFile() as f:
            w, rig, state = self.make(hf="off", dev=f.name)
            w.rig_display._reader = True
            done = mock.Mock()
            w._before_sleep(done)
            self.assertTrue(spin(lambda: done.called))
            rig.stop.assert_called_once()
            self.assertTrue(w._recover.lost["reader"])
            w.toast.assert_not_called()                        # nobody's watching a sleeping screen
            w._after_wake()
            self.assertEqual(w._recover._settle, rig_recover.WAKE_SETTLE_S)

    def test_nothing_running_sleeps_at_once(self):
        w, rig, state = self.make(hf="off")
        w.stack.rigctld = None
        done = mock.Mock()
        w._before_sleep(done)
        done.assert_called_once()
        self.assertIsNone(w._recover.lost)


class SleepSignal(unittest.TestCase):
    def test_lock_released_after_cleanup_and_on_error(self):
        seen = []
        sw = rig_recover.SleepWatch(lambda done: (seen.append("sleep"), done()), lambda: seen.append("wake"),
                                    log=lambda m: None)
        r, wfd = os.pipe()
        os.close(wfd)
        sw._fd = r
        sw._signal(None, None, None, None, None, GLib.Variant("(b)", (True,)))
        self.assertEqual(seen, ["sleep"])
        self.assertIsNone(sw._fd)
        with mock.patch.object(sw, "_take"):
            sw._signal(None, None, None, None, None, GLib.Variant("(b)", (False,)))
        self.assertEqual(seen, ["sleep", "wake"])

        def boom(done):
            raise RuntimeError("x")
        bad = rig_recover.SleepWatch(boom, lambda: None, log=lambda m: None)
        r, wfd = os.pipe()
        os.close(wfd)
        bad._fd = r
        bad._signal(None, None, None, None, None, GLib.Variant("(b)", (True,)))
        self.assertIsNone(bad._fd)                             # never hold the computer awake over our bug

    def test_no_logind_is_fine(self):
        logs = []
        sw = rig_recover.SleepWatch(lambda d: d(), lambda: None, log=logs.append)
        with mock.patch("gi.repository.Gio.bus_get_sync", side_effect=GLib.Error("no system bus")):
            self.assertFalse(sw.start())
        self.assertIn("sleep watch off", logs[0])
        sw.stop()


class RigctldNeedsItsPort(unittest.TestCase):
    def test_missing_port_not_started(self):
        import process_manager as pm
        st = pm.OffGridStack({"radios": {"TX-500": {"hamlib_model": 2050, "device": "/dev/serial/by-id/gone",
                                                    "baud": 9600, "rigctld_port": 4536}}, "mercury": {}})
        with mock.patch.object(pm, "RigctldProcess") as RP:
            self.assertFalse(st.start_rigctld("TX-500"))
        RP.assert_not_called()


if __name__ == "__main__":
    unittest.main()
