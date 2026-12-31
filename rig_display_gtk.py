"""
The Console theme's rig display: a radio-style screen at the top of the
Radios page, with grey buttons beside it (DATA / VOICE, Check, Settings,
Tune net). What's on the screen follows the radio's own abilities
(rig_state.py): lit when on, dim when off, left off when the radio can't.

It reads the radio through our own rigctld (never fights it for the port),
every POLL_MS, and only while the Radios page is on screen in the Console
theme. With HF off there's no rigctld, so the screen shows what it last
knew, dimmed, and the frequency dial still tunes over the serial port.
"""

import os
import socket
import subprocess
import threading
import time

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

import freq_dial  # noqa: E402
import mercury_crypto  # noqa: E402
import mercury_status  # noqa: E402
import rig_link  # noqa: E402
import rig_state  # noqa: E402
import signal_log  # noqa: E402
import tx500  # noqa: E402

POLL_MS = 2500
# HF on: the frequency comes from Mercury's own reading (mercury_status), so the rest of the screen
# (mode, filter, NB/NR/PRE, S-meter) is read through rigctld only this often -- less traffic for the
# rigctld Mercury depends on (Hamlib 4.6's rigctld misbehaves with clients coming and going)
HF_IDLE_POLL_S = 10
HF_SESSION_POLL_S = 30
LINK_SEGS = 10            # the two-way meter: -20 dB .. +30 dB in 5 dB steps
READER_LINGER_S = 20      # off the Radio page this long: rig control started only to read goes again
READER_RETRY_S = 30       # after a start that didn't work
SEGS = 15
LOOKS = ("lit-amber", "lit-cyan", "lit-green", "lit-red", "dim", "plain", "rx", "tx", "ghost", "mixed")
_caps_cache = {}          # hamlib model -> caps (or None: Hamlib couldn't say)


def caps_for(model, run=subprocess.run):
    """Hamlib's capability dump for a model (no radio needed). Cached."""
    if model in _caps_cache:
        return _caps_cache[model]
    try:
        r = run(["rigctl", "-m", str(model), "-u"], capture_output=True, text=True, timeout=10)
        caps = rig_state.parse_caps(r.stdout)
    except (OSError, subprocess.TimeoutExpired):
        caps = None
    _caps_cache[model] = caps
    return caps


def ask_rigctld(port, cmds, timeout=3.0, connect=None):
    """Send extended-protocol commands to our rigctld; the raw reply text ('' on failure).
    Through the one shared connection (rig_link): a new connection every poll is what crashes
    rigctld up to Hamlib 4.7. connect=: a one-off connection (tests)."""
    if connect is None:
        return rig_link.ask(port, cmds, timeout)
    try:
        with connect(("127.0.0.1", int(port)), timeout=timeout) as s:
            s.sendall(("\n".join(cmds) + "\n").encode())
            buf, end = b"", time.monotonic() + timeout
            while buf.count(b"RPRT") < len(cmds) and time.monotonic() < end:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            return buf.decode(errors="replace")
    except OSError:
        return ""


def tag(text="", look="dim"):
    lab = Gtk.Label(label=text, css_classes=["rig-tag", look])
    return lab


def press_tag(text, look, on_click, tip=""):
    """An item on the screen you can press (NB, NR, PRE…): looks like the others, lights on hover."""
    b = Gtk.Button(label=text, css_classes=["flat", "rig-tag", "press", look], tooltip_text=tip)
    b.connect("clicked", lambda _b: on_click())
    return b


def set_look(widget, look):
    for c in LOOKS:
        widget.remove_css_class(c)
    widget.add_css_class(look)


FITS = ("wide", "short", "compact", "tight")


PAGE_PAD = 18          # the space round the edge of each page
WIDE_MIN = 1060        # room for the side buttons beside the screen (the large-screen layout)


def room_for(w):
    """The width a page's screen or cards can use. Not just the page's current width: a wide
    layout makes the window's minimum wider, so after the screen shrinks (display settings,
    back to tablet mode) the window can't follow and the layout would keep seeing a wide page
    -- stuck past the edge. So it's capped by the monitor the window is on, less whatever the
    window has around the page (rail, TX-500 panel)."""
    vw = (getattr(w, "view_scroll", None) or w.view).get_width()     # what's on screen, not what's scrolled
    try:
        win = w.win
        mon = win.get_display().get_monitor_at_surface(win.get_surface())
        around = max(0, win.get_width() - vw)
        vw = min(vw, mon.get_geometry().width - around)
    except (AttributeError, TypeError):
        pass
    return min(vw, 1100 + 2 * PAGE_PAD) - 2 * PAGE_PAD


def room_height(w):
    vh = w.view.get_height()
    try:
        win = w.win
        mon = win.get_display().get_monitor_at_surface(win.get_surface())
        around = max(0, win.get_height() - vh)
        vh = min(vh, mon.get_geometry().height - around)
    except (AttributeError, TypeError):
        pass
    return vh


def min_width(widget):
    """The narrowest a laid-out widget can be (0 when hidden)."""
    if widget is None or not widget.get_visible():
        return 0
    return widget.measure(Gtk.Orientation.HORIZONTAL, -1)[0]


def fit_for(width, height=None):
    """How the screen lays out for the room it has: side buttons beside it (wide), under it with
    smaller digits (compact: the TX-500 panel open, a laptop), rows stacked too (tight). A short,
    wide window (the FZ-M1 in landscape) keeps the buttons beside it with smaller digits (short):
    buttons underneath would make it taller still."""
    if height is not None and height < 660 and width >= 760:
        return "short"
    if width >= WIDE_MIN:
        return "wide"
    return "compact" if width >= 680 else "tight"


def _apply_fit(box, side, captions, spacer, mode, stack_rows=(), tight_rows=(), hide_tight=()):
    wide = mode in ("wide", "short")             # buttons beside the screen
    V, H = Gtk.Orientation.VERTICAL, Gtk.Orientation.HORIZONTAL
    box.set_orientation(H if wide else V)
    for c in ("compact", "tight", "short"):
        (box.add_css_class if mode == c else box.remove_css_class)(c)
    if mode == "short":
        box.add_css_class("compact")             # the smaller digits
    side.set_orientation(V if wide else H)
    side.set_homogeneous(not wide)
    for c in captions:
        c.set_visible(mode == "wide")
    if spacer is not None:
        spacer.set_visible(wide)
    for r in stack_rows:
        r.set_orientation(H if mode == "wide" or mode == "short" else V)
    for r in tight_rows:
        r.set_orientation(V if mode == "tight" else H)
    for x in hide_tight:
        x.set_visible(mode != "tight")


class RigDisplay:
    def __init__(self, w):
        self.w = w
        self._busy = False
        self._polled_at = 0.0
        self._caps_asked = set()
        self._reader = False            # rig control started only to read the radio (HF off)
        self._reader_busy = False
        self._reader_tried = -1e9
        self._page_seen = time.monotonic()
        self._last = {}
        self._panel, self._panel_at = {}, 0.0      # the TX-500 side panel's reading (HF off)
        self._tag_keys = None
        self._off_keys = None
        self.strips = []                            # slim strips drawn from this display's reading

        screen = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True, css_classes=["rig-screen"])

        r1 = Gtk.Box(spacing=8)
        self.t_rx, self.t_tx = tag("RX", "dim"), tag("TX", "ghost")
        self.t_enc = tag("ENC", "dim")               # Mercury encryption on (mercury_crypto); hidden when off
        self.t_enc.set_visible(False)
        self.t_radio, self.t_bw, self.t_setup = tag(), tag(), tag()
        self.t_swr = tag("SWR", "dim")              # a TX-500MP: its last tune on this band, live while tuning
        self.t_swr.set_visible(False)
        for x in (self.t_rx, self.t_tx, self.t_enc, self.t_radio, self.t_bw, self.t_setup, self.t_swr):
            r1.append(x)
        r1.append(Gtk.Box(hexpand=True))
        self.t_volts = tag("", "plain")              # a TX-500MP's battery (mp_field), hidden until read
        self.t_volts.set_visible(False)
        r1.append(self.t_volts)
        self.t_ant = press_tag("ANT", "plain", self._pick_antenna, "Which antenna is on -- SWR is kept per antenna")
        self.t_ant.set_visible(False)
        r1.append(self.t_ant)
        self.band = tag("", "plain")       # the band only: the radio is named on its tab above (hidden when tight)
        r1.append(self.band)
        screen.append(r1)

        self.meter = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        mrow = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        scale = Gtk.Box(homogeneous=True, spacing=3)        # one cell per segment, so 9 sits over S9
        marks = {0: "1", 2: "3", 4: "5", 6: "7", 8: "9", 10: "+20", 12: "+40", 14: "+60"}
        self.scale_marks = []
        for i in range(SEGS):
            s = marks.get(i, "")
            lab = Gtk.Label(label=s, xalign=0.5, ellipsize=Pango.EllipsizeMode.END,
                            css_classes=["rig-scale"] + (["over"] if "+" in s else []))
            scale.append(lab)
            self.scale_marks.append((lab, s))
        self._po_scale = None                     # the watts the scale shows while it's a power meter
        col.append(scale)
        segs = Gtk.Box(spacing=3, homogeneous=True, css_classes=["rig-segs"])
        self.segs = []
        for i in range(SEGS):
            b = Gtk.Box(css_classes=["rig-seg"] + (["over"] if i >= 9 else []))
            segs.append(b)
            self.segs.append(b)
        col.append(segs)
        mrow.append(col)
        self.sval = Gtk.Label(label="S -", valign=Gtk.Align.END, css_classes=["rig-sval"])
        mrow.append(self.sval)
        self.meter.append(mrow)
        screen.append(self.meter)

        r3 = Gtk.Box(spacing=10)
        self.r3 = r3
        r3.append(Gtk.Label(label="VFO A", css_classes=["rig-word"], valign=Gtk.Align.CENTER,
                            halign=Gtk.Align.START))
        self.t_mode = tag("--", "dim")
        self.t_mode.set_valign(Gtk.Align.CENTER)
        self.t_mode.set_halign(Gtk.Align.START)
        r3.append(self.t_mode)
        r3.append(Gtk.Box(hexpand=True))
        self.offsets = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8, row_spacing=4,
                                   min_children_per_line=3, max_children_per_line=6, halign=Gtk.Align.END,
                                   valign=Gtk.Align.CENTER)
        r3.append(self.offsets)
        screen.append(r3)

        r4 = Gtk.Box(spacing=12)
        self.r4 = r4
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.END, hexpand=True)
        self.info1 = Gtk.Label(xalign=0, css_classes=["rig-info"], ellipsize=Pango.EllipsizeMode.END)
        self.info2 = Gtk.Label(xalign=0, css_classes=["rig-info", "hi"], ellipsize=Pango.EllipsizeMode.END)
        info.append(self.info1)
        info.append(self.info2)
        # the two-way link meter (Mercury's status): how we hear them, and how they say they hear us
        self.lk_rows = {}
        self.lk_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin_top=4, visible=False)
        for key, word in (("we", "WE HEAR"), ("they", "THEY HEAR")):
            row = Gtk.Box(spacing=8)
            lab = Gtk.Label(label=word, xalign=0, width_chars=15, css_classes=["rig-info"])
            bar = Gtk.Box(spacing=2, homogeneous=True, valign=Gtk.Align.CENTER, css_classes=["lk-segs"])
            segs = []
            for _i in range(LINK_SEGS):
                b = Gtk.Box(css_classes=["rig-seg", "lk-seg"])
                bar.append(b)
                segs.append(b)
            val = Gtk.Label(xalign=0, width_chars=7, css_classes=["rig-info", "hi"])
            mode = Gtk.Label(xalign=0, css_classes=["rig-info"], ellipsize=Pango.EllipsizeMode.END)
            for wdg in (lab, bar, val, mode):
                row.append(wdg)
            self.lk_box.append(row)
            self.lk_rows[key] = (segs, val, mode, lab)
        info.append(self.lk_box)
        r4.append(info)
        r4.append(Gtk.Box(hexpand=True))
        self.dial = freq_dial.FreqDial(digits=9, low=30_000, high=470_000_000, css="rig-freq",
                                       on_change=lambda hz: self.w.set_frequency(hz, quiet=True))
        self.dial.set_valign(Gtk.Align.END)
        self.dial.set_halign(Gtk.Align.END)
        r4.append(self.dial)
        screen.append(r4)

        self.tags = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8, row_spacing=6,
                                max_children_per_line=12, homogeneous=False)
        screen.append(self.tags)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["rig-side"])
        self.side = side
        self._captions = [Gtk.Label(label="- SETUP -", css_classes=["rig-caption"]),
                          Gtk.Separator(css_classes=["rig-sep"]),
                          Gtk.Label(label="- RIG -", css_classes=["rig-caption"])]
        side.append(self._captions[0])
        self.b_data = self._hw("DATA", lambda: self._setup("data"))
        self.b_voice = self._hw("VOICE", lambda: self._setup("voice"))
        side.append(self.b_data)
        side.append(self.b_voice)
        side.append(self._captions[1])
        side.append(self._captions[2])
        side.append(self._hw("CHECK", lambda: __import__("radio_check_gtk").show(self.w, self.w._radio)))
        side.append(self._hw("SETTINGS", self.w.open_radio_settings))
        self.spacer = Gtk.Box(vexpand=True)
        side.append(self.spacer)
        self.b_net = self._hw("TUNE NET", lambda: self.w._net_go(getattr(self.w, "_next_net", None)))
        self.b_net.add_css_class("net")
        side.append(self.b_net)

        self.box = Gtk.Box(spacing=10, css_classes=["rig-bezel"], visible=False)
        self.box.append(screen)
        self.box.append(side)
        self.render()
        GLib.timeout_add(POLL_MS, self._tick)
        threading.Thread(target=self._preload_caps, daemon=True).start()

    def _preload_caps(self):
        """Every radio's abilities and ranges, early (TUNE TO IT picks a radio by them)."""
        for rc in list((self.w.cfg.get("radios") or {}).values()):
            if rc.get("hamlib_model") is not None:
                caps_for(rc["hamlib_model"])

    def set_fit(self, mode):
        self._fit = mode
        _apply_fit(self.box, self.side, self._captions, self.spacer, mode, stack_rows=(self.r4,),
                   tight_rows=(self.r3,), hide_tight=(self.band,))

    def _hw(self, label, cb):
        b = Gtk.Button(label=label, css_classes=["rig-hw"])
        b.connect("clicked", lambda _b: cb())
        return b

    def press(self, key):
        """NB / NR / NOTCH / PRE / ATT pressed on the screen: through the TX-500 side panel when it
        has the radio, else through our rigctld (HF on)."""
        st, _src = self._reading()
        on = not bool(st.get(key))
        panel = getattr(self.w, "radio_panel", None)
        pkey = {"preamp": "pre"}.get(key, key)
        if (panel is not None and panel.radio == self.w._radio and not panel.offline.get_visible()
                and pkey in getattr(panel, "tg", {})):
            import tx500
            cmd = tx500.TOGGLES[pkey][0]
            panel._send(lambda r, c=cmd, v=on: r.set(c, v))   # the panel reads it back and tells us
            return
        if getattr(self.w.stack, "rig_quiet", False):
            self.w.toast("HF is starting -- try that again in a moment")
            return
        port = self._rigctld_port()
        cmd = rig_state.set_command(key, on, self.caps())
        if port is None or cmd is None:
            self.w.toast("Turn HF on, or connect the radio panel, to change that from here")
            return

        def work():
            reply = ask_rigctld(port, [cmd])
            ok = rig_state.parse_reply(reply)[:1] not in ([], [None])
            GLib.idle_add(lambda: (None if ok else self.w.toast(f"The radio didn't take {cmd[1:]}"),
                                   self._repoll(), False)[2])
        threading.Thread(target=work, daemon=True).start()

    def _repoll(self):
        self._busy = False
        self._tick()

    def _setup(self, name):
        sp = getattr(self.w, "systems", None)
        radio = self.w._radio
        if sp is None or radio not in getattr(sp, "setup", {}):
            self.w.toast("Save DATA and VOICE setups first: Systems > Radios and TNCs")
            return
        sp.clicked(radio, name)

    # ------------------------------------------------------------ reading

    def _rc(self):
        return (self.w.cfg.get("radios") or {}).get(self.w._radio) or {}

    def _rigctld_port(self):
        st = self.w.stack
        rc = getattr(st, "rigctld", None)
        if rc is not None and rc.is_running and getattr(st, "rigctld_radio", None) == self.w._radio:
            return self._rc().get("rigctld_port", 4532)
        port = self._rc().get("rigctld_port")
        if port and not getattr(self.w, "_lent", False):
            if rig_link.link(port).connected:
                return port               # already talking to it: no need to knock again
            try:
                from systems_page import port_open
                if port_open(port):       # a rigctld already on this radio's port (the TX-500 panel's, or one of
                    return port           # yours): read through it rather than fight it for the radio
            except ImportError:
                pass
        return None

    # ------------------------------------------------------------ following the radio with HF off

    def _may_read(self):
        """Start rig control just to read the radio? Only with HF off, the radio not lent or held by
        anything else, its port there, and the switch on (Radio settings)."""
        w = self.w
        st = w.stack
        rc = self._rc()
        if not (w._radio and rc.get("device") and rc.get("hamlib_model") is not None):
            return False
        if not (w.cfg.get("rig_display") or {}).get("read_when_off", True):
            return False
        if st.mercury_running or st.modem73_running or getattr(w, "_lent", False) or getattr(w, "_hf_busy", None):
            return False
        if not os.path.exists(rc["device"]):
            return False
        try:
            from systems_page import port_open
            if port_open(rc.get("rigctld_port", 4532)):     # someone's rigctld already has it (the TX-500 panel)
                return False
        except ImportError:
            pass
        return True

    def _start_reader(self):
        if self._reader_busy or time.monotonic() - self._reader_tried < READER_RETRY_S:
            return
        self._reader_busy, self._reader_tried = True, time.monotonic()
        radio = self.w._radio

        def work():
            ok = False
            try:
                st = self.w.stack
                if st.rigctld and not st.rigctld.is_running:
                    st.rigctld = None
                ok = st.start_rigctld(radio)
            except Exception as e:      # noqa: BLE001 -- never stop the page over a reading
                GLib.idle_add(self.w._log, f"[radio] couldn't start rig control to read the {radio}: {e}")
            GLib.idle_add(self._reader_started, radio, ok, st.rigctld if ok else None)
        threading.Thread(target=work, daemon=True).start()

    def _reader_started(self, radio, ok, proc=None):
        self._reader_busy = False
        self._reader = bool(ok)
        self._reader_proc = proc                  # the one rigctld this page may stop again
        if ok:
            self.w._log(f"[radio] reading the {radio} while the Radios page is open (HF off)")
        return False

    def stop_reader(self, force=False):
        """Give the port back: off the Radios page a while, or the switch turned off. Never once HF (or other
        apps) took the rig control over."""
        if not self._reader:
            return
        st = self.w.stack
        self._reader = False
        if st.mercury_running or st.modem73_running or getattr(self.w, "_lent", False) \
                or getattr(self.w, "_hf_busy", None):
            return                                      # it's theirs now (or HF is starting on it)
        # only the rigctld this page started: Dec 21 on -3, Mercury restarted (clear again) and started its
        # own rigctld; a second later the page's linger ran out and stopped that one -- the DATA check got
        # "connection reset" and Mercury "rig_open failed: IO error"
        mine = getattr(self, "_reader_proc", None)
        self._reader_proc = None
        if mine is None or st.rigctld is not mine:
            return
        if st.rigctld and st.rigctld.is_running:
            threading.Thread(target=st.rigctld.stop, daemon=True).start()
            self.w._log("[radio] stopped reading the radio (left the Radios page)")
            self._last = {}

    def caps(self):
        return _caps_cache.get(self._rc().get("hamlib_model"))

    def _want_caps(self):
        model = self._rc().get("hamlib_model")
        if model is None or model in _caps_cache or model in self._caps_asked:
            return
        self._caps_asked.add(model)

        def work():
            caps_for(model)
            GLib.idle_add(self.render)
        threading.Thread(target=work, daemon=True).start()

    def _shown(self):
        """On screen somewhere: the Radios page, or a slim strip (Messages)."""
        return self.box.get_mapped() or any(s.box.get_mapped() for s in self.strips)

    def _tick(self):
        on_page = self.box.get_mapped()
        if on_page:
            self._page_seen = time.monotonic()
        elif self._reader and time.monotonic() - self._page_seen > READER_LINGER_S:
            self.stop_reader()
        if self._reader and getattr(self.w.stack, "rigctld_radio", None) != self.w._radio:
            self.stop_reader()                          # picked another radio: let go of the old one's port
        if not getattr(self.w, "_console", False) or not self._shown():
            return True
        if getattr(self.w.stack, "rig_quiet", False):
            return True                                 # HF is connecting to rigctld: keep off it (process_manager)
        self._want_caps()
        port = self._rigctld_port()
        if port is None and on_page and self._may_read():
            self._start_reader()
        if port is None:
            self._last = {}
            self.render()
            return True
        if self._busy:
            return True
        if self.w.stack.mercury_running and self._last:
            every = HF_SESSION_POLL_S if mercury_status.in_session(getattr(self.w, "_merc_st", None)) \
                else HF_IDLE_POLL_S
            if time.monotonic() - self._polled_at < every:
                self.render()                           # the frequency comes from Mercury meanwhile
                return True
        self._polled_at = time.monotonic()
        self._busy = True
        cmds = rig_state.query(self.caps())

        def work():
            st = rig_state.state(cmds, rig_state.parse_reply(ask_rigctld(port, cmds)))
            GLib.idle_add(self._got, st)
        threading.Thread(target=work, daemon=True).start()
        return True

    def _got(self, st):
        self._busy = False
        self._last = st
        if st.get("freq") and not self.dial.tuning():
            self.dial.set_hz(st["freq"])
        self.render()
        return False

    # ------------------------------------------------------------ drawing

    def set_hz(self, hz):
        self.dial.set_hz(hz)

    def from_panel(self, s):
        """The TX-500 panel read the radio over its own port (HF off, no rigctld): show that."""
        self._panel, self._panel_at = rig_state.from_tx500(s), time.monotonic()
        if self._panel.get("freq") and not self.dial.tuning():
            self.dial.set_hz(self._panel["freq"])
        if getattr(self.w, "_console", False):
            self.render()

    def _reading(self):
        """(state, source): our rigctld's, else a fresh TX-500 panel reading, else nothing."""
        if self._last:
            return self._last, "rigctld"
        if self._panel and time.monotonic() - self._panel_at < 15:
            return self._panel, "panel"
        return {}, None

    def _saved_setup(self):
        try:
            import systems_page
            import radio_profile
            pid = radio_profile.profile_id(self._rc())
            return systems_page.profile_state(pid)[1] if pid else None
        except (ImportError, AttributeError, OSError):
            return None

    def render(self):
        st, self._source = self._reading()
        polled = bool(st)
        radio = self.w._radio or ""
        caps = self.caps() if self._source != "panel" else None
        scr = rig_state.screen(caps, st, radio=radio, setup=self._saved_setup(), polled=polled)
        import tx500
        if tx500.is_mp(self._rc()):                     # the MP has no RIT, XIT or split (rev. 4: DISCOVERY only)
            scr["offsets"] = [o for o in scr["offsets"] if o["key"] not in ("rit", "xit", "split")]
        self._polled_ptt = bool(scr["ptt"])
        self.tx_tags()
        self._enc_tag()
        self.t_radio.set_label("NO RADIO")                # the radio's name is on its tab above the screen
        set_look(self.t_radio, "dim")
        self.t_radio.set_visible(not radio)
        self.t_bw.set_label(scr["bw"])
        self.t_bw.set_visible(bool(scr["bw"]))
        set_look(self.t_bw, "plain")
        if scr["setup"]:
            self.t_setup.set_label(scr["setup"]["label"])
            set_look(self.t_setup, scr["setup"]["look"])
        self.t_setup.set_visible(bool(scr["setup"]))
        hz = scr["freq"] or getattr(self.dial, "hz", None)
        self._swr_tag(hz)
        self._mp_tags()
        band = signal_log.band_of(hz).upper() if hz else ""
        self.band.set_label(band)
        self.band.set_visible(bool(band) and getattr(self, "_fit", "") != "tight")

        self.meter.set_visible(scr["has_smeter"])
        po = self.power_now()
        if po is not None:                               # a TX-500MP transmitting: the meter shows power
            self.meter.set_visible(True)
            self._po_marks(po["full"])
            lit = int(round(min(1.0, po["peak"] / po["full"]) * SEGS))
            for i, seg in enumerate(self.segs):
                (seg.add_css_class if i < lit else seg.remove_css_class)("on")
                seg.remove_css_class("over")             # power has no 'over S9'
            self.sval.set_label(f"PO {po['peak']:g} W")
        else:
            self._po_marks(None)
            for i, seg in enumerate(self.segs):
                (seg.add_css_class if i < scr["s_lit"] else seg.remove_css_class)("on")
                (seg.add_css_class if i >= 9 else seg.remove_css_class)("over")
            self.sval.set_label(scr["s_label"] if polled else "S -")

        self.t_mode.set_label(scr["mode"])
        set_look(self.t_mode, "plain" if polled else "ghost")
        self.t_mode.set_visible(polled and scr["mode"] not in ("", "--", "-"))   # no empty box while not read

        keys = [o["key"] for o in scr["offsets"]]
        if keys != self._off_keys:
            self.offsets.remove_all()
            self._off = {}
            for o in scr["offsets"]:
                t = tag(o["label"])
                v = Gtk.Label(css_classes=["rig-offset"])
                pair = Gtk.Box(spacing=8)
                pair.append(t)
                if o["key"] != "split":
                    pair.append(v)
                self.offsets.append(pair)
                self._off[o["key"]] = (t, v)
            self._off_keys = keys
        for o in scr["offsets"]:
            t, v = self._off[o["key"]]
            set_look(t, o["look"] if polled else "ghost")
            v.set_label(o["value"])
            (v.remove_css_class if o["look"] != "dim" and polled else v.add_css_class)("ghost")

        keys = [t["key"] for t in scr["tags"]]
        if keys != self._tag_keys:
            self.tags.remove_all()
            self._tag = {}
            for t in scr["tags"]:
                if t["key"] in ("nb", "nr", "notch", "preamp", "att"):
                    lab = press_tag(t["label"], t["look"], lambda k=t["key"]: self.press(k),
                                    tip=f"Turn {t['label'].split()[0]} on or off")
                else:
                    lab = tag(t["label"])
                self.tags.append(lab)
                self._tag[t["key"]] = lab
            self._tag_keys = keys
        for t in scr["tags"]:
            lab = self._tag[t["key"]]
            lab.set_label(t["label"])
            set_look(lab, t["look"] if polled else "ghost")
            lab.set_sensitive(polled or not isinstance(lab, Gtk.Button))

        self._info()
        self._buttons()
        for s in self.strips:
            if s.box.get_mapped():
                s.render()
        return False

    def swr_live(self, dots):
        """The radio panel, while the MP's tuner runs: show it as it goes (None: done)."""
        self._swr_now = (dots, time.monotonic()) if dots is not None else None
        self._swr_tag(getattr(self.dial, "hz", None))

    # ------------------------------------------------------------ the MP in the field (mp_field)

    def battery(self, volts, sag=False):
        """A reading at rest (the charge) or while keyed (the sag). Shown as '12.2 V' or, after a
        transmission, '12.2 V · TX 11.4'."""
        if sag:
            self._volts_tx = (volts, time.monotonic())
        else:
            self._volts_now = (volts, False, time.monotonic())
        self._mp_tags()

    def volts_text(self):
        """('12.2 V', look) or (None, None) -- one number for this screen and the strip: the battery at
        rest. A sag while transmitting shows only when it went under the cutting-out level, as
        'TX 10.3 V' in red (Dec 27: both numbers at once was too much on the tablet)."""
        import mp_field
        rc = self._rc()
        if not tx500.is_mp(rc):
            return None, None
        idle = (getattr(self, "_volts_now", None) or (None,))[0]
        txv = getattr(self, "_volts_tx", None)
        tx = txv[0] if txv and time.monotonic() - txv[1] < 600 else None     # the last 10 minutes
        if mp_field.is_cut(rc, tx):
            return f"TX {tx:.1f} V", "lit-red"
        if idle is None:
            return None, None
        return f"{idle:.1f} V", mp_field.look(rc, idle)

    def _mp_tags(self):
        import mp_field
        rc = self._rc()
        mp = tx500.is_mp(rc)
        text, look = self.volts_text()
        if text:
            self.t_volts.set_label(text)
            set_look(self.t_volts, look)
            txv = getattr(self, "_volts_tx", None)
            self.t_volts.set_tooltip_text((f"Lowest while transmitting: {txv[0]:.1f} V. " if txv else "") +
                                          f"Battery at rest; warnings under "
                                          f"{mp_field.low_volts(rc):g} V at rest, {mp_field.cut_volts(rc):g} V "
                                          "while transmitting (Systems > Radio info)")
        self.t_volts.set_visible(bool(text))
        ants = mp_field.antennas(rc) if mp else []
        if ants:
            self.t_ant.set_label(f"ANT {mp_field.antenna(rc) or '?'}")
        self.t_ant.set_visible(bool(ants))

    def _pick_antenna(self):
        import mp_field
        rc = self._rc()
        ants = mp_field.antennas(rc)
        if not ants:
            return
        pop = Gtk.Popover()
        pop.set_parent(self.t_ant)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=4, margin_end=4,
                      margin_top=4, margin_bottom=4)
        cur = mp_field.antenna(rc)
        for a in ants:
            b = Gtk.Button(label=("✓ " if a == cur else "   ") + a, css_classes=["flat"])
            b.connect("clicked", lambda _b, a=a: (pop.popdown(), self._set_antenna(a)))
            box.append(b)
        e = Gtk.Button(label="Antennas…", css_classes=["flat"])
        e.connect("clicked", lambda _b: (pop.popdown(), self.w.view.set_visible_child_name("systems"),
                                         self.w.systems.open_section("radioinfo")))
        box.append(e)
        pop.set_child(box)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def _set_antenna(self, name):
        rc = self._rc()
        if rc.get("antenna") == name:
            return
        rc["antenna"] = name
        import config as cfgmod
        cfgmod.save_config(self.w.cfg, changed=["radios"])
        self.w._log(f"[radio] {self.w._radio}: antenna {name} on")
        hook = getattr(self.w, "antenna_changed", None)
        if hook:
            hook(self.w._radio, name)
        self.render()

    PO_HOLD_S = 2.5      # a data signal's power swings read to read: show the peak of the last few s

    def swr_tx(self, dots, watts=None):
        """SWR and output read while Mercury transmits (tx_swr.py; None: the burst ended)."""
        now = time.monotonic()
        self._swr_txnow = (dots, now, watts) if dots is not None else None
        pk = [x for x in getattr(self, "_po_reads", []) if now - x[0] < self.PO_HOLD_S]
        if watts:
            pk.append((now, watts))
        self._po_reads = pk
        self.render() if dots is not None else self._swr_tag(getattr(self.dial, "hz", None))
        if dots is None:
            GLib.timeout_add(int(self.PO_HOLD_S * 1000) + 100, lambda: (self.render(), False)[1])

    def power_now(self):
        """{"peak": W, "full": scale W} while a TX-500MP's output is being read, else None."""
        now = time.monotonic()
        pk = [w for t, w in getattr(self, "_po_reads", []) if now - t < self.PO_HOLD_S]
        if not pk:
            return None
        peak = max(pk)
        full = 10.0 if peak <= 10 else 20.0 if peak <= 20 else 50.0 if peak <= 50 else 100.0
        return {"peak": round(peak, 1), "full": full}

    def _po_marks(self, full):
        if full == self._po_scale:
            return
        self._po_scale = full
        for i, (lab, s) in enumerate(self.scale_marks):
            if full is None:
                lab.set_label(s)
                (lab.add_css_class if "+" in s else lab.remove_css_class)("over")
                continue
            lab.remove_css_class("over")
            step = SEGS // 5                    # 0 .. full in fifths
            lab.set_label(f"{full * i / SEGS:g}" if i % step == 0 else ("W" if i == SEGS - 1 else ""))
        self._swr_tag(getattr(self.dial, "hz", None))

    def _swr_tag(self, hz):
        """SWR ≈1.4 (green / amber / red): the last tune on this band, for a TX-500MP."""
        import tx500
        rc = self._rc()
        if not tx500.is_mp(rc):
            self.t_swr.set_visible(False)
            return
        live = getattr(self, "_swr_now", None)
        if live and time.monotonic() - live[1] < 3:
            text, q = tx500.swr_text(live[0], rc.get("swr_cal"))
            self.t_swr.set_label(f"SWR {text.lstrip('≈')} · TUNING")
            set_look(self.t_swr, {"good": "lit-green", "fair": "lit-amber", "bad": "lit-red"}.get(q, "dim"))
            self.t_swr.set_tooltip_text("The tuner is running")
            self.t_swr.set_visible(True)
            return
        txl = getattr(self, "_swr_txnow", None)
        if txl and time.monotonic() - txl[1] < 3:
            text, q = tx500.swr_text(txl[0], rc.get("swr_cal"))
            self.t_swr.set_label(f"SWR {text.lstrip('≈')}")              # the TX tag beside it is lit already
            set_look(self.t_swr, {"good": "lit-green", "fair": "lit-amber", "bad": "lit-red"}.get(q, "dim"))
            self.t_swr.set_tooltip_text("Read from the radio while Mercury transmits")
            self.t_swr.set_visible(True)
            return
        band = tx500.band_of(hz)
        log = (rc.get("tune_log") or {}).get(band or "")
        tx = (rc.get("tx_swr") or {}).get(band or "")
        if tx and (not log or tx.get("at", 0) >= log.get("at", 0) or log.get("dots") is None):
            text, q = tx500.swr_text(tx.get("dots"), rc.get("swr_cal"))
            self.t_swr.set_label(f"SWR {text.lstrip('≈')}")
            set_look(self.t_swr, {"good": "lit-green", "fair": "lit-amber", "bad": "lit-red"}.get(q, "dim"))
            import datetime as _dt
            when = _dt.datetime.fromtimestamp(tx["at"]).strftime("%b %d %H:%M")
            self.t_swr.set_tooltip_text(f"Worst SWR on the last transmission on {band} m: {tx['hz'] / 1e6:.3f} "
                                        f"MHz, {when}" + (f", {tx['watts']:g} W" if tx.get("watts") else ""))
            self.t_swr.set_visible(True)
            return
        if not log:
            self.t_swr.set_label("SWR --")
            set_look(self.t_swr, "dim")
            self.t_swr.set_tooltip_text(f"{band} m hasn't been tuned yet -- TUNE in the radio panel" if band
                                        else "Not on a ham band")
            self.t_swr.set_visible(bool(band))
            return
        text, q = tx500.swr_text(log.get("dots"), rc.get("swr_cal"))
        self.t_swr.set_label(f"SWR {text.lstrip('≈')}")
        set_look(self.t_swr, {"good": "lit-green", "fair": "lit-amber", "bad": "lit-red"}.get(q, "dim"))
        import datetime as _dt
        when = _dt.datetime.fromtimestamp(log["at"]).strftime("%b %d %H:%M")
        self.t_swr.set_tooltip_text(f"Last tune on {band} m: {log['hz'] / 1e6:.3f} MHz, {when}")
        self.t_swr.set_visible(True)

    def transmitting(self):
        """TX now. With Mercury (or modem73) up, its own PTT events say it exactly -- the radio's
        polled PTT lags a poll or two behind, which held TX lit on the screen after the top
        bar's went out (Dec 21). With HF off, the radio's own PTT (a hand mic, a tune)."""
        w = self.w
        light = getattr(w.lights.get("tx"), "_color", "gray") == "red"
        if w.stack.mercury_running or w.stack.modem73_running:
            return light
        return light or bool(getattr(self, "_polled_ptt", False))

    def tx_tags(self):
        """RX / TX on the screen, at once (also called on every PTT change)."""
        tx = self.transmitting()
        hf = bool(self.w.stack.mercury_running or self.w.stack.modem73_running)
        set_look(self.t_rx, "rx" if (hf and not tx) else "ghost")
        set_look(self.t_tx, "tx" if tx else "ghost")

    def _enc_tag(self):
        """ENC while encryption is on and Mercury runs: amber when armed, glowing amber on an
        encrypted link, CLEAR (green) when the link went in the clear anyway, RESTART (red) when
        it's set but the running Mercury started without it; ENC NEXT / CLEAR NEXT (dashed) when MIXED, clear
        unless needed, will restart it by itself at the link's end."""
        w = self.w
        snap = w._crypto_snapshot() if hasattr(w, "_crypto_snapshot") else None
        self.t_enc.set_visible(bool(snap))
        if not snap:
            return
        link = snap.get("link")
        if snap.get("pending") and snap.get("auto"):
            label, look = ("ENC NEXT" if snap.get("on") else "CLEAR NEXT"), "mixed"   # restarts by itself
        elif snap.get("pending"):
            label, look = "RESTART", "lit-red"
        elif link in ("enc", "clear"):
            label = "CLEAR" if link == "clear" else "ENC"
            look = "lit-green" if link == "clear" else "lit-amber"
        else:                                  # no link: the mode (MIXED may still come up clear)
            label, look = ("ENC ONLY", "lit-amber") if snap.get("mode") == "required" else ("MIXED", "mixed")
        self.t_enc.set_label(label)
        set_look(self.t_enc, look)
        (self.t_enc.add_css_class if (link == "enc" and not snap.get("pending")) else self.t_enc.remove_css_class)("glow")
        self.t_enc.set_tooltip_text(snap.get("text") or "")

    def live(self):
        """Mercury's status changed (gtk_app._merc_live): the link meter and the info lines."""
        if not getattr(self.w, "_console", False):
            return
        sig = getattr(self.w, "_signal", None) or {}
        show = bool(self.w.stack.mercury_running and sig.get("live")
                    and (sig.get("snr") is not None or sig.get("they") is not None))
        self.lk_box.set_visible(show)
        if show:
            # by callsign: this station's row, then the station in the call's
            me = ((self.w.cfg.get("mercury") or {}).get("mycall") or "").upper()
            peer = (sig.get("peer") or getattr(self.w, "_link_peer", None) or "").upper()
            self.lk_rows["we"][3].set_label(f"{me} HEARS" if me else "WE HEAR")
            self.lk_rows["they"][3].set_label(f"{peer} HEARS" if peer else "THEY HEAR")
            self._lk_row("we", sig.get("snr"), None, sig.get("rx_mode") and f"ON {sig['rx_mode']}")
            self._lk_row("they", sig.get("they"), sig.get("they_edge"),
                         sig.get("they_mode") and f"COULD TAKE {sig['they_mode']}")
        self._info()

    def _lk_row(self, key, db, edge, mode_text):
        segs, val, mode, _lab = self.lk_rows[key]
        n = 0 if db is None else max(1, min(LINK_SEGS, round((db + 20) / 5)))
        look = {"green": "lk-good", "orange": "lk-fair", "red": "lk-poor"}.get(mercury_status.colour(db), "")
        for i, seg in enumerate(segs):
            for c in ("on", "lk-good", "lk-fair", "lk-poor"):
                seg.remove_css_class(c)
            if i < n:
                seg.add_css_class("on")
                if look:
                    seg.add_css_class(look)
        val.set_label(mercury_status.db_text(db, edge).upper() if db is not None else "--")
        mode.set_label((mode_text or "").upper())
        if key == "they" and db is None:
            mode.set_label("NOT REPORTED YET")

    def _info(self):
        w = self.w
        st = w.stack
        line1 = "HF OFF"
        line2 = {"panel": "READING OVER CAT", "rigctld": ""}.get(getattr(self, "_source", None),
                                                                  "NOT READING THE RADIO")
        if st.mercury_running:
            state = getattr(w, "_link_state", "off")
            peer = getattr(w, "_link_peer", None) or (w._home() if hasattr(w, "_home") else "")
            failed = (w.mail_link_label.get_label().upper() if getattr(w, "_retry_sentence", None)
                      else "LINK FAILED")          # a missed call: NO ANSWER … · RETRY 2:17
            line1 = "MERCURY " + {"connected": f"LINK {peer}", "calling": f"CALLING {peer}",
                                  "failed": failed}.get(state, "LISTENING")
            if state == "connected" and getattr(w, "_link_crypto", None) and mercury_crypto.armed(w.cfg):
                line1 += {"enc": " · ENCRYPTED", "clear": " · CLEAR"}[w._link_crypto]
            sig = getattr(w, "_signal", None) or {}
            bits = []
            if sig.get("snr") is not None and not sig.get("live"):     # the meter shows it when live
                bits.append(f"SNR {sig['snr']:+.0f} DB")
            if sig.get("bps") is not None:
                bits.append(f"{sig['bps']} BPS")
            if sig.get("progress"):
                bits.append(mercury_status.progress_text(sig["progress"]))
            if sig.get("foff") is not None and abs(sig["foff"]) >= 25:
                bits.append(f"THEIR DIAL {sig['foff']:+d} HZ OFF")
            if sig.get("one_way"):
                bits.append(sig["one_way"].upper())
            line2 = " · ".join(b for b in bits if b)
        elif st.modem73_running:
            line1, line2 = "RETICULUM ON HF", ""
        self.info1.set_label(line1.upper())
        enc_line = (getattr(w, "_link_state", None) == "connected" and getattr(w, "_link_crypto", None) == "enc"
                    and mercury_crypto.armed(w.cfg))
        (self.info1.add_css_class if enc_line else self.info1.remove_css_class)("enc")
        self.info2.set_label(line2)
        self.info2.set_visible(bool(line2))

    def _buttons(self):
        saved = self._saved_setup()
        for name, b in (("data", self.b_data), ("voice", self.b_voice)):
            (b.add_css_class if saved == name else b.remove_css_class)("on")
        nw = getattr(self.w, "_next_net", None)
        self.b_net.set_visible(bool(nw and (nw.get("net") or {}).get("freq_mhz")))
        if nw:
            self.b_net.set_tooltip_text(f"{nw['net'].get('name', 'Net')}: {nw['net'].get('freq_mhz') or ''} MHz")
