"""
Rig control that outlives a sleep or a USB reset.

When the computer sleeps, or a USB cable is pulled or reset, the radio's serial
port goes away and comes back as a new device. A rigctld that had it open is
left on a port that no longer exists -- Hamlib hangs there (it ignored SIGTERM on
the MSI, 11 Dec 2026), CAT still looks "up", and nothing reaches the radio.

So: when the radio's port disappears, or the computer is about to sleep, OffGrid
notes what was running (HF with Mercury, Reticulum on HF, the radio lent to
other apps, or just the Radios page reading it), unkeys and stops it. When the
port has been back for a few seconds (or the computer has woken and the port is
there), it starts the same thing again.

Recovery is the bookkeeping; the window does the stopping and starting.
SleepWatch listens to logind (PrepareForSleep) and holds a "delay" lock so the
radio is unkeyed and rig control stopped before the computer actually sleeps.
"""

import os
import time

SETTLE_S = 4.0          # the port must be back this long before anything starts on it again
WAKE_SETTLE_S = 6.0     # after waking: USB devices come and go for a few seconds


class Recovery:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lost = None            # {"radio", "hf", "reader", "why", "since"}
        self._back_since = None
        self._settle = SETTLE_S

    def note(self, radio, hf, reader, why, wake=False):
        """Something on this radio's port is being stopped because the port is going away."""
        if self.lost and self.lost["radio"] == radio:
            if wake:
                self._settle = WAKE_SETTLE_S
            return self.lost
        self.lost = {"radio": radio, "hf": hf or "off", "reader": bool(reader), "why": why,
                     "since": self.clock()}
        self._back_since = None
        self._settle = WAKE_SETTLE_S if wake else SETTLE_S
        return self.lost

    def woke(self):
        """The computer is awake again: give USB time to settle before trusting the port."""
        if self.lost:
            self._back_since = None
            self._settle = WAKE_SETTLE_S

    def clear(self):
        self.lost = None
        self._back_since = None

    def tick(self, port_exists):
        """Called about once a second while something is lost. Returns the record when it's time to
        start it again (and forgets it), else None."""
        if not self.lost:
            return None
        now = self.clock()
        if not port_exists:
            self._back_since = None
            return None
        if self._back_since is None:
            self._back_since = now
        if now - self._back_since >= self._settle:
            lost, self.lost = self.lost, None
            self._back_since = None
            return lost
        return None


def port_present(rc):
    dev = (rc or {}).get("device") or ""
    return bool(dev) and os.path.exists(dev)


class SleepWatch:
    """logind's PrepareForSleep(True/False), with a "delay" inhibitor so the radio can be unkeyed
    before the computer sleeps. on_sleep(done) must call done() when it's safe to sleep (logind
    waits at most InhibitDelayMaxSec, 5 s by default). on_wake() after waking."""

    def __init__(self, on_sleep, on_wake, log=print):
        self.on_sleep, self.on_wake, self.log = on_sleep, on_wake, log
        self._bus = None
        self._fd = None
        self._sub = None

    def start(self):
        try:
            from gi.repository import Gio
            self._bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._sub = self._bus.signal_subscribe(
                "org.freedesktop.login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                "/org/freedesktop/login1", None, Gio.DBusSignalFlags.NONE, self._signal)
        except Exception as e:      # noqa: BLE001 -- no logind (container, other init): just no sleep handling
            self.log(f"[radio] sleep watch off: {e}")
            self._bus = None
            return False
        self._take()
        return True

    def _take(self):
        if self._bus is None or self._fd is not None:
            return
        try:
            from gi.repository import Gio, GLib
            res, fds = self._bus.call_with_unix_fd_list_sync(
                "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                "Inhibit", GLib.Variant("(ssss)", ("sleep", "OffGrid Comms",
                                                   "Unkey the radio and stop rig control before sleeping",
                                                   "delay")),
                GLib.VariantType("(h)"), Gio.DBusCallFlags.NONE, -1, None, None)
            self._fd = fds.get(res.unpack()[0])
        except Exception as e:      # noqa: BLE001
            self.log(f"[radio] no sleep delay lock ({e}) -- rig control is still put right after waking")
            self._fd = None

    def _release(self):
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
        return False

    def _signal(self, _conn, _sender, _path, _iface, _name, params):
        going = bool(params.unpack()[0])
        if going:
            try:
                self.on_sleep(self._release)
            except Exception as e:  # noqa: BLE001 -- never hold the computer awake over our own error
                self.log(f"[radio] before sleep: {e}")
                self._release()
        else:
            self._take()
            try:
                self.on_wake()
            except Exception as e:  # noqa: BLE001
                self.log(f"[radio] after waking: {e}")

    def stop(self):
        if self._bus is not None and self._sub is not None:
            self._bus.signal_unsubscribe(self._sub)
        self._sub = None
        self._release()
