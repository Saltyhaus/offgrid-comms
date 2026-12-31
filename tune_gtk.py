"""
Set drive window: Mercury holds a 1000 Hz tone at a level you pick, you watch
the radio's ALC, and OffGrid suggests the TX gain that puts Mercury's data
peaks there (mercury_tune.py, Dec 26).

Mail pauses while the window is open and resumes when it closes. The tone
stops by itself after 60 s; closing the window always stops it.

On a TX-500MP the window also reads the radio's power, SWR and battery every 0.3 s
while the tone runs, and says whether the power is steady (power_watch.py, Dec 28).
"""
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

import emcon  # noqa: E402
import mercury_status  # noqa: E402
import mercury_tune  # noqa: E402
import power_watch  # noqa: E402
import tx500  # noqa: E402

HOW = ("Mercury keys the radio and holds a steady 1000 Hz tone at the level below -- straight to the "
       "sound card, not through TX gain, so it's a fixed reference. Raise it a step at a time until the "
       "radio's ALC just starts to move, then press \"That's where ALC starts\". Into the antenna or a "
       "dummy load: it transmits. It stops by itself after 60 s.")


def why_not(w, radio):
    """Why the tone can't run now, or None."""
    st = w.stack
    if not emcon.allows(getattr(w, "_emcon", 1), "hf"):
        return emcon.blocked_text(w._emcon, "hf")
    if not st.mercury_running:
        return "Start HF first: the tone comes from Mercury."
    if getattr(st, "rigctld_radio", None) not in (None, radio):
        return f"Mercury is running on the {st.rigctld_radio}, not the {radio}."
    if getattr(st, "pat_running", False):
        return "Pat is using Mercury -- turn it off first."
    return None


class SetDriveWindow:
    def __init__(self, w, radio, on_gain=None):
        self.w, self.radio, self.on_gain = w, radio, on_gain
        self.tuner = mercury_tune.Tuner(int(w.cfg["mercury"]["base_port"]))
        self.we_paused = False
        self.busy = False
        self.alc_level = None
        self._tick = None
        self._relevel_src = None
        st = getattr(w, "_merc_st", None)
        self.peak = mercury_status.tx_peak(st)                       # the last DATA frame, before any tone
        self.gain_now = mercury_status.num((st or {}).get("tx_gain_db"))

        self.win = Adw.Window(transient_for=w.win, modal=True, title=f"Set drive -- {radio}",
                              default_width=520, default_height=560)
        self.win.connect("close-request", self._closing)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=14, margin_bottom=14,
                      margin_start=16, margin_end=16)
        box.append(Gtk.Label(label=HOW, wrap=True, xalign=0, css_classes=["dim-label"]))

        row = Gtk.Box(spacing=10)
        row.append(Gtk.Label(label="Tone", width_chars=6, xalign=0))
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, mercury_tune.LEVEL_MIN,
                                              mercury_tune.LEVEL_MAX, 1)
        self.scale.set_value(mercury_tune.DEFAULT_LEVEL)
        self.scale.set_hexpand(True)
        self.scale.set_draw_value(False)
        self.scale.connect("value-changed", self._level_changed)
        row.append(self.scale)
        self.level_lab = Gtk.Label(label=f"{mercury_tune.DEFAULT_LEVEL} dBFS", width_chars=9, xalign=1,
                                   css_classes=["rs-value"])
        row.append(self.level_lab)
        box.append(row)

        btns = Gtk.Box(spacing=8, homogeneous=True)
        self.b_go = Gtk.Button(label="Start tone", css_classes=["suggested-action"])
        self.b_go.connect("clicked", lambda _b: self._toggle())
        btns.append(self.b_go)
        self.b_alc = Gtk.Button(label="That's where ALC starts", sensitive=False)
        self.b_alc.connect("clicked", lambda _b: self._mark_alc())
        btns.append(self.b_alc)
        box.append(btns)

        self.state = Gtk.Label(label="Not transmitting", xalign=0, css_classes=["rig-info"])
        box.append(self.state)

        rc = (w.cfg.get("radios") or {}).get(radio) or {}
        self.rc = rc
        self.watch = power_watch.Steadiness()
        self.watching = False
        self.r_live = self.r_stats = None
        if tx500.is_mp(rc):
            pg = Adw.PreferencesGroup(title="Power while the tone runs",
                                      description="Read from the radio every 0.3 s. The tone is steady, so "
                                                  "the power should be too -- Mercury's data rises and falls "
                                                  "on its own, so this only judges the tone.")
            self.r_live = Adw.ActionRow(title="Now", subtitle="Start the tone")
            pg.add(self.r_live)
            self.r_stats = Adw.ActionRow(title="This level", subtitle="--", subtitle_lines=3)
            pg.add(self.r_stats)
            box.append(pg)

        g = Adw.PreferencesGroup(title="TX gain")
        self.r_now = Adw.ActionRow(title="Mercury's data peak", subtitle=self._peak_text())
        g.add(self.r_now)
        self.r_sug = Adw.ActionRow(title="Suggested TX gain", subtitle="Find where ALC starts first")
        self.b_use = Gtk.Button(label="Use it", valign=Gtk.Align.CENTER, sensitive=False)
        self.b_use.connect("clicked", lambda _b: self._use())
        self.r_sug.add_suffix(self.b_use)
        g.add(self.r_sug)
        box.append(g)

        tv.set_content(Gtk.ScrolledWindow(child=box, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.win.set_content(tv)
        self.win.present()
        why = why_not(w, radio)
        if why:
            self.state.set_label(why)
            self.b_go.set_sensitive(False)

    # ------------------------------------------------------------ text

    def _peak_text(self):
        if self.peak is None:
            return ("Not measured yet: Mercury reports it after it sends data. Send or check mail once, "
                    "then open this again for a suggestion.")
        g = "default 0" if self.gain_now is None else f"{self.gain_now:+.1f}"
        return f"{self.peak:.1f} dBFS on its last frame, at TX gain {g} dB"

    # ------------------------------------------------------------ the tone

    def _level(self):
        return mercury_tune.clamp_level(self.scale.get_value())

    def _level_changed(self, _s):
        self.level_lab.set_label(f"{self._level()} dBFS")
        if self.watching:
            self._report()                         # what the old level did, into the log
            import time
            self.watch.reset(time.monotonic())
        # Dragging the slider gave Mercury ~20 commands a second (Dec 28): send the level once
        # it has rested 350 ms, and only one at a time.
        if self._relevel_src:
            GLib.source_remove(self._relevel_src)
        self._relevel_src = GLib.timeout_add(350, self._relevel_now)

    def _relevel_now(self):
        self._relevel_src = None
        if self.tuner.started is None:
            return False
        if self.busy:
            self._relevel_src = GLib.timeout_add(350, self._relevel_now)
            return False
        if self.tuner.level != self._level():
            self._run(lambda: self.tuner.relevel(self._level()))
        return False

    def _toggle(self):
        if self.busy:
            return
        if self.tuner.started is None:
            why = why_not(self.w, self.radio)
            if why:
                self.state.set_label(why)
                return
            self._run(self._start)
        else:
            self._run(self._stop)

    def _start(self):
        st = self.w.stack
        if not st.mail_paused:
            ok, msg = st.pause_mail()
            if not ok:
                return False, msg
            self.we_paused = True
        import time
        for _ in range(40):                  # Mercury notices the connector has gone (restart_connector)
            if not st.mercury_clients():
                break
            time.sleep(0.2)
        else:
            return False, "Another program still has Mercury's control port -- close it and try again."
        return self.tuner.start(self._level())

    def _stop(self):
        return self.tuner.stop()

    def _run(self, fn):
        self.busy = True
        self.b_go.set_sensitive(False)

        def work():
            try:
                res = fn()
            except Exception as e:          # noqa: BLE001 -- the window must always come back
                res = (False, str(e))
            GLib.idle_add(self._done, res)
        threading.Thread(target=work, daemon=True).start()

    def _done(self, res):
        ok, msg = res
        self.busy = False
        self.b_go.set_sensitive(True)
        on = self.tuner.started is not None
        self.b_go.set_label("Stop tone" if on else "Start tone")
        self.b_go.set_css_classes(["destructive-action"] if on else ["suggested-action"])
        self.b_alc.set_sensitive(on)
        self.w._log(f"[mercury] set drive ({self.radio}): {msg}")
        if not ok:
            self.state.set_label(msg)
            self.w.toast(msg)
        if on and self._tick is None:
            self._tick = GLib.timeout_add(500, self._ticking)
        if on and self.r_live is not None and not self.watching:
            self._watch_start()
        elif not on and self.watching:
            self._watch_stop()
        self._ticking()
        return False

    def _ticking(self):
        left = self.tuner.left_s()
        if self.tuner.started is not None and left > 0:
            self.state.set_label(f"TRANSMITTING · tone at {self.tuner.level} dBFS · stops in {left} s")
            return True
        if self.tuner.started is not None and not self.busy:   # Mercury's 60 s ran out: make sure
            self.tuner.started = None
            self._run(self._stop)
            return False
        self._tick = None
        if not self.busy:
            self.state.set_label("Not transmitting")
        return False

    # ------------------------------------------------------------ power while the tone runs (MP)

    def _watch_start(self):
        import time
        self.watching = True
        self.watch.reset(time.monotonic())
        addr = f"127.0.0.1:{self.rc.get('rigctld_port', 4532)}"
        cal = self.rc.get("pwr_cal")

        def work():
            try:
                with tx500.TX500(addr, timeout=2) as r:
                    while self.watching:
                        t = time.monotonic()
                        keyed = (r._try("PT;") or "")[:1] == "1"
                        raw = tx500.num(r._try("SM0;"))
                        rm = r._try("RM;") or ""
                        v = tx500.volts(r._try("VL;"))
                        dots = int(rm[1:5]) if rm[:1] == "1" and rm[1:5].isdigit() else None
                        watts = tx500.watts_estimate(raw, cal) if raw is not None else None
                        GLib.idle_add(self._sample, t, watts, dots, v, keyed)
                        time.sleep(max(0.0, 0.3 - (time.monotonic() - t)))
            except Exception as e:          # noqa: BLE001 -- reading is a help, never a reason to fail
                GLib.idle_add(self._watch_err, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _watch_stop(self):
        self._report()
        self.watching = False

    def _watch_err(self, msg):
        if self.r_live is not None:
            self.r_live.set_subtitle(f"Couldn't read the radio: {msg}")
        return False

    def _sample(self, t, watts, dots, volts, keyed=True):
        if not self.watching or self.r_live is None:
            return False
        if not keyed:
            # Dec 28: a level change on 1.9.29 unkeys for ~1.5 s (TUNE OFF, then the tone again); those
            # 0 W readings were counted and called "unsteady". Unkeyed readings don't count, and the
            # settle time starts again when the tone comes back.
            self.watch.reset(t)
            self.r_live.set_subtitle("Not keyed")
            return False
        self.watch.add(t, watts)
        bits = [f"{watts:g} W" if watts is not None else "-- W"]
        if dots is not None:
            bits.append("SWR " + tx500.swr_text(dots, self.rc.get("swr_cal"))[0].lstrip("≈"))
        if volts is not None:
            bits.append(f"{volts:.1f} V")
        self.r_live.set_subtitle(" · ".join(bits))
        st, verdict = self.watch.stats(), self.watch.verdict()
        if st:
            line = f"{st['avg']:g} W average · {st['min']:g}-{st['max']:g} W"
            if verdict == "unsteady":
                line += "\n" + power_watch.UNSTEADY
            elif verdict == "steady":
                line += "\n" + power_watch.STEADY
            else:
                line += "\nReading…"
            self.r_stats.set_subtitle(line)
            self.r_stats.set_css_classes(["warning"] if verdict == "unsteady" else [])
        return False

    def _report(self):
        """One log line for the level just tried, so a saved log shows the test."""
        st, verdict = self.watch.stats(), self.watch.verdict()
        if st and verdict and self.tuner.level is not None:
            self.w._log(f"[mercury] set drive ({self.radio}): tone {self.tuner.level} dBFS -- {verdict}, "
                        f"{st['avg']:g} W average ({st['min']:g}-{st['max']:g} W, {st['n']} readings)")

    # ------------------------------------------------------------ gain

    def _mark_alc(self):
        self.alc_level = self.tuner.level
        sug = mercury_tune.suggest_gain(self.gain_now, self.alc_level, self.peak)
        self._run(self._stop)
        if sug is None:
            self.r_sug.set_subtitle(f"ALC starts at {self.alc_level} dBFS. No data peak measured yet, so no "
                                    "suggestion -- send mail once and open this again.")
            self.b_use.set_sensitive(False)
            return
        self._sug = sug
        self.r_sug.set_subtitle(f"{sug:+.1f} dB -- puts data peaks at {self.alc_level} dBFS, where ALC starts")
        self.b_use.set_sensitive(self.on_gain is not None)

    def _use(self):
        if self.on_gain:
            self.on_gain(self._sug)
        self.b_use.set_sensitive(False)
        self.r_sug.set_subtitle(f"TX gain set to {self._sug:+.1f} dB")

    # ------------------------------------------------------------ closing

    def _closing(self, _win):
        if self._relevel_src:
            GLib.source_remove(self._relevel_src)
            self._relevel_src = None
        if self.watching:
            self._watch_stop()
        tuner, st, paused = self.tuner, self.w.stack, self.we_paused

        def work():
            if tuner.level is not None:                  # it was keyed at some point: make sure
                ok, msg = tuner.stop()
                if not ok:
                    GLib.idle_add(self.w.toast, msg)
            if paused and st.mail_paused:
                st.resume_mail()
        threading.Thread(target=work, daemon=True).start()
        if self._tick:
            GLib.source_remove(self._tick)
            self._tick = None
        return False
