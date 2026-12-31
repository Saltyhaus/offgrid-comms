"""
The TX audio light in the status strip: is the radio's sound card passing
transmit audio? Shown while HF runs (Mercury or Reticulum). Red when the
card's output is muted or near 0% -- the radio keys and sends nothing.
Tap it for the level, a slider, Fix, and saving the radio's level.

Checked every 10 s; a drop while on the air is logged and shown at once; on
Mercury's start a dead output asks once to be fixed.
"""

import threading
import time

from gi.repository import Adw, Gio, GLib, Gtk

import config as cfgmod
import tx_audio
from ui_common import Light

CHECK_MS = 10_000


class TxAudio:
    def __init__(self, w):
        self.w = w
        self.st = None
        self.colour = "gray"
        self.profile = None
        self._stall_at = float("-inf")         # no stall yet (not 0: monotonic time starts at boot)
        self._was_running = False
        self._asked = set()                  # radios asked about at this start
        self._busy = False
        self._slider_quiet = False
        self._slide_timer = None
        self._console = False
        self._merc = None                    # (audio_ok, audio_error, tx_peak_dbfs) from Mercury's live status

        box = Gtk.Box(spacing=6)
        self.light = Light()
        box.append(self.light)
        self.label = Gtk.Label(label="TX audio")
        box.append(self.label)
        self.pop = Gtk.Popover()
        self.pop.set_child(self._build_popover())
        self.pop.connect("show", lambda _p: self.check())
        self.button = Gtk.MenuButton(child=box, popover=self.pop, visible=False,
                                     tooltip_text="Is the radio's sound card sending audio?")
        self.button.add_css_class("flat")
        self.button.add_css_class("status-line")
        GLib.timeout_add(CHECK_MS, self._tick)

    # ------------------------------------------------------------ popover

    def _build_popover(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_start=12, margin_end=12,
                    margin_top=12, margin_bottom=12, width_request=320)
        self.p_title = Gtk.Label(xalign=0, css_classes=["heading"], wrap=True)
        self.p_detail = Gtk.Label(xalign=0, wrap=True, max_width_chars=40)
        b.append(self.p_title)
        b.append(self.p_detail)

        self.p_level = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        top = Gtk.Box(spacing=6)
        top.append(Gtk.Label(label="Output level", xalign=0, hexpand=True))
        self.p_pct = Gtk.Label(label="--", css_classes=["numeric"])
        top.append(self.p_pct)
        self.p_level.append(top)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.scale.set_draw_value(False)
        self.scale.connect("value-changed", self._slid)
        self.p_level.append(self.scale)
        btns = Gtk.Box(spacing=6, homogeneous=True)
        self.b_fix = Gtk.Button(label="Fix", css_classes=["suggested-action"])
        self.b_fix.connect("clicked", lambda _b: self.fix())
        btns.append(self.b_fix)
        self.b_save = Gtk.Button(label="Save as this radio's level")
        self.b_save.connect("clicked", lambda _b: self.save_level())
        btns.append(self.b_save)
        self.p_level.append(btns)
        b.append(self.p_level)

        self.p_power = Gtk.Box(spacing=6)
        self.p_power.append(Gtk.Label(label="Power-saver mode is on", xalign=0, hexpand=True))
        bp = Gtk.Button(label="Switch to Balanced")
        bp.connect("clicked", lambda _b: self.balanced())
        self.p_power.append(bp)
        b.append(self.p_power)

        self.p_hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=40, css_classes=["dim-label", "caption"],
                                label="Set the level by the radio's ALC while it sends data (a KX3: about 4 bars). "
                                      "If it keeps dropping, the desktop is managing this card: in pavucontrol › "
                                      "Configuration, set it to Off (Mercury still uses it).")
        b.append(self.p_hint)
        return b

    # ------------------------------------------------------------ which radio

    def console(self, on):
        """Shown in the Console theme's icon bar: a speaker icon, the light, and words
        only when it's red. Off: the classic 'TX audio' label."""
        self._console = on
        if not hasattr(self, "_icon"):
            import status_bar_gtk
            self._icon = Gtk.Image.new_from_icon_name(status_bar_gtk.icon_name("audio"))
            self._icon.set_pixel_size(status_bar_gtk.ICON_PX)
            self.button.get_child().prepend(self._icon)
        self._icon.set_visible(on)
        self.light.set_visible(True)
        self.label.set_visible(self.colour == "red" if on else True)
        (self.button.add_css_class if on and self.colour == "red" else self.button.remove_css_class)("bad")
        (self.button.remove_css_class if on else self.button.add_css_class)("status-line")
        self.button.set_has_frame(not on)         # flat in the bar, like its neighbours

    def radio(self):
        st = self.w.stack
        if not (st.mercury_running or st.modem73_running):
            return None
        return getattr(st, "rigctld_radio", None)

    def device(self, radio):
        return self.w.stack.mercury_audio_device(radio) if radio else None

    def saved(self, radio):
        """The level saved for this radio, or None."""
        v = (self.w.cfg["radios"].get(radio) or {}).get("tx_audio_level")
        return int(v) if v is not None else None

    def saved_level(self, radio):
        s = self.saved(radio)
        return s if s is not None else tx_audio.DEFAULT_LEVEL

    # ------------------------------------------------------------ checking

    def on_status(self, ok, err, peak):
        """Mercury's live status (gtk_app._merc_live): its own audio health and its last transmit peak."""
        merc = None if ok is None else (ok, err, peak)
        if merc == self._merc:
            return
        before = self._merc
        self._merc = merc
        radio = self.radio()
        if radio is None:
            return
        self._show(radio)
        if merc and merc[0] is False and not (before and before[0] is False):
            self.w._log(f"[tx-audio] {radio}: Mercury says {err or 'the sound card stopped passing audio'}")
            self.w.toast(f"{radio}: audio failed -- tap TX audio in the status line")

    def on_line(self, line):
        """A Mercury log line: a capture stall makes the light amber for a while."""
        if tx_audio.stalled(line):
            self._stall_at = time.monotonic()
            self.check()

    def _tick(self):
        if getattr(self.w, "_quitting", False):
            return False
        self.check()
        return True

    def check(self):
        radio = self.radio()
        running = radio is not None
        self.button.set_visible(running)
        if not running:
            self._was_running = False
            self._asked.clear()
            self.st = None
            self._show(radio)
            return
        if self._busy:
            return
        self._busy = True
        dev = self.device(radio)
        started = not self._was_running
        self._was_running = True

        def work():
            st = tx_audio.state(dev)
            prof = tx_audio.power_profile()
            GLib.idle_add(lambda: (self._got(radio, st, prof, started), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _got(self, radio, st, prof, started):
        self._busy = False
        before = self.colour
        self.st, self.profile = st, prof
        self._show(radio)
        if self.colour == "red" and radio not in self._asked:
            self._asked.add(radio)
            if started:
                self._ask_fix(radio)
            else:
                self.w._log(f"[tx-audio] {radio}: {self.p_detail.get_label()}")
                self.w.toast(f"{radio}: {self.label.get_label()} -- tap it in the status line")
        elif before == "green" and self.colour == "orange" and self.st and not self.st.get("error"):
            self.w._log(f"[tx-audio] {radio}: {self.p_detail.get_label()}")
        if self.colour != "red":
            self._asked.discard(radio)

    def _show(self, radio):
        stalled = time.monotonic() - self._stall_at < tx_audio.STALL_WINDOW_S
        colour, short, detail = tx_audio.verdict(self.st, self.profile, stalled, radio or "the radio",
                                                 saved=self.saved(radio) if radio else None, merc=self._merc)
        if radio and not (self.w.cfg["radios"].get(radio) or {}).get("mercury_audio"):
            # the Surface, Dec 2: the 991 had no card of its own, so Mercury used the station
            # default -- the KX3's card, which had gone with the KX3
            detail += (f" (That's the station's default card: the {radio} has no sound card of its own in "
                       "Radio profiles. Set one there if radios move between computers.)")
        self.colour = colour
        self.light.set_color(colour)
        self.label.set_label(short)
        if self._console:                            # Console bar: words only for a problem
            self.label.set_visible(colour == "red")
            (self.button.add_css_class if colour == "red" else self.button.remove_css_class)("bad")
        self.p_title.set_label(f"{radio} -- {short}" if radio else short)
        self.p_detail.set_label(detail)
        ok = bool(self.st and not self.st.get("error"))
        self.p_level.set_visible(ok)
        self.p_power.set_visible(self.profile == "power-saver")
        if ok:
            self._slider_quiet = True
            self.scale.set_value(self.st["percent"])
            self._slider_quiet = False
            self.p_pct.set_label(f"{self.st['percent']}%" + (" (muted)" if self.st["muted"] else ""))
            n = self.saved_level(radio)
            self.b_fix.set_label(f"Set to {n}%" + ("" if self.saved(radio) is not None else " (start)"))
            dead = self.st["muted"] or self.st["percent"] <= tx_audio.DEAD
            # with no saved level, only offer the 70% start when the output is dead: a working
            # low level (16% into a KX3) may be right, and 70% could overdrive the radio
            self.b_fix.set_visible(self.saved(radio) is not None or dead)
            self.b_fix.set_sensitive(self.st["percent"] != n or self.st["muted"])

    # ------------------------------------------------------------ changing

    def _apply(self, pct, then=None):
        if not (self.st and not self.st.get("error")):
            return
        card, ctl = self.st["card"], self.st["control"]

        def work():
            try:
                got = tx_audio.set_level(card, ctl, pct)
                err = ""
            except Exception as e:                     # amixer missing / card gone
                got, err = None, str(e)
            GLib.idle_add(lambda: (self._applied(got, err, then), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _applied(self, got, err, then):
        if err:
            self.w.toast(f"Couldn't set the level: {err}")
        elif then:
            then(got)
        self.check()

    def _slid(self, sc):
        if self._slider_quiet:
            return
        self.p_pct.set_label(f"{int(sc.get_value())}%")
        if self._slide_timer:
            GLib.source_remove(self._slide_timer)

        def fire():
            self._slide_timer = None
            self._apply(sc.get_value())
            return False
        self._slide_timer = GLib.timeout_add(300, fire)

    def fix(self):
        radio = self.radio()
        if radio:
            n = self.saved_level(radio)
            self._apply(n, lambda got: self.w._log(f"[tx-audio] {radio}: output set to {got}%"))

    def save_level(self):
        radio = self.radio()
        if not (radio and self.st and not self.st.get("error")):
            return
        n = int(self.st["percent"])
        self.w.cfg["radios"][radio]["tx_audio_level"] = n
        cfgmod.save_config(self.w.cfg, changed=["radios"])
        self.w.toast(f"{radio}: {n}% saved as its TX audio level")
        self._show(radio)

    # power-profiles-daemon on the system bus: the current name, then the old one
    PPD = (("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles",
            "org.freedesktop.UPower.PowerProfiles"),
           ("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles", "net.hadess.PowerProfiles"))

    def balanced(self, profile="balanced"):
        """Set the power profile the way GNOME's Quick Settings does: over D-Bus,
        letting the system ask for a password if its rules want one (powerprofilesctl
        never asks, so it just fails with 'Not Authorized')."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as e:
            self._balanced_done(str(e.message))
            return
        self._ppd_try(bus, list(self.PPD), profile)

    def _ppd_try(self, bus, names, profile, last=""):
        if not names:
            self._balanced_done(last or "power-profiles-daemon isn't running")
            return
        name, path, iface = names[0]

        def done(b, res):
            try:
                b.call_finish(res)
                self._balanced_done("")
            except GLib.Error as e:
                msg = e.message or str(e)
                if "ServiceUnknown" in msg or "UnknownMethod" in msg or "was not provided" in msg:
                    self._ppd_try(bus, names[1:], profile, msg)          # older daemon name
                else:
                    self._balanced_done(msg)
        bus.call(name, path, "org.freedesktop.DBus.Properties", "Set",
                 GLib.Variant("(ssv)", (iface, "ActiveProfile", GLib.Variant("s", profile))),
                 None, Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 120_000, None, done)

    def _balanced_done(self, err):
        if err:
            short = err.split(":")[-1].strip() or err
            self.w._log(f"[tx-audio] power mode: {err}")
            self.w.toast(f"Couldn't switch ({short}) -- use Quick Settings › Power Mode")
        else:
            self.w.toast("Power mode: Balanced")
        self.check()

    def _ask_fix(self, radio):
        if self.st and self.st.get("missing"):
            self.w.confirm(f"{radio}: no sound card", self.p_detail.get_label(),
                           self.w.open_profiles, yes="Radio profiles…")
            return
        if self.st and self.st.get("rx_percent") is not None and (
                self.st.get("rx_muted") or self.st["rx_percent"] <= tx_audio.DEAD):
            card, ctl = self.st["card"], self.st["rx_control"]
            level = self.st["rx_percent"] if self.st["rx_percent"] > tx_audio.DEAD else 50

            def on():
                def work():
                    try:
                        tx_audio.set_capture(card, ctl, level)
                        err = ""
                    except Exception as e:
                        err = str(e)
                    GLib.idle_add(lambda: ((self.w.toast(f"Couldn't turn the input on: {err}") if err else
                                            self.w._log(f"[tx-audio] {radio}: input {ctl} on at {level}%")),
                                           self.check(), False)[2])
                threading.Thread(target=work, daemon=True).start()
            self.w.confirm(f"{radio}: Mercury can't hear the radio", self.p_detail.get_label() +
                           f"\n\nTurn the input on at {level}%?", on, yes="Turn it on")
            return
        n = self.saved_level(radio)
        self.w.confirm(f"{radio}: no transmit audio", self.p_detail.get_label() + f"\n\nSet it to {n}%?",
                       self.fix, yes=f"Set to {n}%")
