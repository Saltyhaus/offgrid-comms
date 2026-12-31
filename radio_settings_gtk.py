"""
The radio settings panel (Console theme): slides in from the right over the
Radios page when you press SETTINGS on the rig display. See radio_settings.py.
Everything here reads; changing the connection itself still happens in
Radio profiles (one button away), so nothing new can go wrong with a port.
"""

import threading

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Pango, GLib, Gtk  # noqa: E402

import radio_check  # noqa: E402
import radio_settings as rs  # noqa: E402
import tx_audio  # noqa: E402

WIDTH = 540         # the panel is this wide, always (a clamp: long text wraps, never widens it)


def _clear(box):
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def _dot(colour):
    d = Gtk.Box(css_classes=["sb-dot"] + ([colour] if colour in ("green", "orange", "red") else []),
                valign=Gtk.Align.CENTER)
    return d


def _section(title):
    return Gtk.Label(label=title, xalign=0, css_classes=["rs-section"])


def _row(label, value, tip=None):
    r = Gtk.Box(spacing=12, css_classes=["rs-row"])
    r.append(Gtk.Label(label=label, xalign=0, hexpand=True))
    # WORD_CHAR: a long name with no spaces (a /dev/serial/by-id path) breaks where it must,
    # instead of stretching the panel to its whole length
    r.append(Gtk.Label(label=value, xalign=1, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=28,
                       css_classes=["rs-value"], tooltip_text=tip, selectable=bool(tip)))
    return r


def _port_text(value):
    """The Port row: a by-id path as its short name (USB · Silicon Labs CP2102N …1fec11),
    the whole path in the tooltip (and selectable)."""
    if isinstance(value, str) and value.startswith("/dev/serial/by-id/"):
        import radio_devices
        return "USB · " + radio_devices.friendly_port(value), value
    return value, None


def _card(title):
    """A small LCD in a bezel, as on Systems > Station (Dec 20). -> (bezel, screen body). Controls go on
    the bezel under the screen, like a radio's buttons; the screen only reads."""
    from station_dash_gtk import _card as card
    bezel, _head, body = card(title)
    bezel.add_css_class("rs-card")
    return bezel, body


def _lcd(label, value, look=None, tip=None):
    """One line on a panel LCD: the name dim; a state as a lit tag (look: lit-green / lit-amber / lit-red /
    dim); anything else in the screen's bright text, wrapping where it must (a by-id path)."""
    r = Gtk.Box(spacing=10, css_classes=["dash-row"])
    r.append(Gtk.Label(label=label.upper(), xalign=0, width_chars=11, valign=Gtk.Align.CENTER,
                       css_classes=["rig-info"]))
    if look:
        r.append(Gtk.Box(hexpand=True))
        r.append(Gtk.Label(label=str(value).upper(), css_classes=["rig-tag", look], tooltip_text=tip or str(value),
                           valign=Gtk.Align.CENTER))
    else:
        r.append(Gtk.Label(label=value, xalign=1, hexpand=True, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                           max_width_chars=26, tooltip_text=tip, selectable=bool(tip),
                           css_classes=["rig-info", "hi", "rs-lcd-val"]))
    return r


NOTE_CHARS = 40     # a note's natural width, inside a card at WIDTH


def _fit_wraps(widget):
    """Every wrapping label in the panel no wider than a card's room (Dec 20: notes measured at their
    natural width came out a line or two short, and the next section drew over them)."""
    if isinstance(widget, Gtk.Label) and widget.get_wrap():
        m = widget.get_max_width_chars()
        widget.set_max_width_chars(NOTE_CHARS if m < 0 or m > NOTE_CHARS else m)
    child = widget.get_first_child()
    while child:
        _fit_wraps(child)
        child = child.get_next_sibling()


def _tag(text, look, tip=None, chars=None):
    """A lit tag. chars: the most it shows before '…' (the whole text in the tooltip) -- a long one
    (an interface, a model) must never set the panel's width (Dec 20: the TX-500's was wider)."""
    t = Gtk.Label(label=text, css_classes=["rig-tag", look], valign=Gtk.Align.CENTER,
                  tooltip_text=tip or (text if chars else None))
    if chars:
        t.set_ellipsize(3)
        t.set_max_width_chars(chars)
    return t


MODE_LOOK = {"off": "dim", "optional": "lit-amber", "required": "lit-green"}


def _bar(percent, segs=12):
    b = Gtk.Box(spacing=2, homogeneous=True, hexpand=True, valign=Gtk.Align.CENTER, css_classes=["rs-bar"])
    lit = round((percent or 0) / 100 * segs)
    for i in range(segs):
        b.append(Gtk.Box(css_classes=["rs-seg"] + (["on"] if i < lit else [])))
    return b


class RadioSettings:
    def __init__(self, w):
        self.w = w
        self.radio = None
        self.revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT,
                                     halign=Gtk.Align.END, valign=Gtk.Align.FILL, reveal_child=False)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=WIDTH, css_classes=["rs-panel"])
        # the header: a slim screen like a conversation's -- the radio's name, then what it's on (Dec 20)
        head = Gtk.Box(spacing=10, css_classes=["rs-head"])
        lcd = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True, css_classes=["conv-lcd", "rs-lcd-head"])
        self.title = Gtk.Label(xalign=0, ellipsize=3, css_classes=["conv-lcd-title"])
        lcd.append(self.title)
        self.tags = Gtk.Box(spacing=6)
        lcd.append(self.tags)
        head.append(lcd)
        self.light = _dot("gray")                    # kept for anything that still looks at it
        done = Gtk.Button(label="DONE", css_classes=["rig-hw"], valign=Gtk.Align.CENTER)
        done.connect("clicked", lambda _b: self.close())
        head.append(done)
        panel.append(head)

        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=14, margin_end=14,
                            margin_top=10, margin_bottom=18)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=self.body)
        sw.set_overflow(Gtk.Overflow.HIDDEN)             # a card's screen never shows behind the header
        panel.append(sw)

        foot = Gtk.Box(spacing=8, css_classes=["rs-foot"], homogeneous=True)
        prof = Gtk.Button(label="RADIO PROFILES…", css_classes=["rig-hw"], hexpand=True,
                          tooltip_text="Change the connection: port, speed, model")
        prof.connect("clicked", lambda _b: (self.close(), w.open_profiles()))
        foot.append(prof)
        self.b_check = Gtk.Button(label="RADIO CHECK", css_classes=["rig-hw"], hexpand=True)
        self.b_check.connect("clicked", lambda _b: self.run_check())
        foot.append(self.b_check)
        panel.append(foot)
        # Dec 20: the panel's natural width followed its longest line, and the revealer measured the
        # notes' heights at that width but drew them narrower -- so a note wrapped onto more lines than it
        # had room for and the next section drew over it. Clamped, the width is measured and drawn the same.
        from gi.repository import Adw
        self.revealer.set_child(Adw.Clamp(maximum_size=WIDTH, tightening_threshold=WIDTH, child=panel))

        def ctl():
            return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["rs-ctl"])

        # CONNECTION: reads only (Radio profiles changes it)
        c, self.conn = _card("CONNECTION")
        rd = (w.cfg.get("rig_display") or {})
        cc = ctl()
        self.read_off = Gtk.CheckButton(label="Follow the radio with HF off", active=rd.get("read_when_off", True))
        self.read_off.connect("toggled", lambda b: self._set_read_off(b.get_active()))
        cc.append(self.read_off)
        cc.append(self._note("Turn the radio's dial and the screen follows, while the Radios page is open. "
                             "Off: only while HF is on."))
        c.append(cc)
        self.body.append(c)
        # AUDIO: the card and its levels on the screen; TX gain and Level check under it
        c, self.audio = _card("AUDIO")
        self.audio_ctl = ctl()
        c.append(self.audio_ctl)
        self.body.append(c)
        # SETUPS
        c, self.setups_lcd = _card("SETUPS")
        self.setups = ctl()
        c.append(self.setups)
        self.body.append(c)
        # HOME AND RELAY (field stations only)
        self.home_card, self.home_lcd = _card("HOME AND RELAY")
        self.home = ctl()
        self.home_card.append(self.home)
        self.home_title = self.home_card           # shown and hidden with it
        self.body.append(self.home_card)
        # ENCRYPTION
        c, self.enc_lcd = _card("ENCRYPTION · MERCURY")
        self.enc = ctl()
        c.append(self.enc)
        self.body.append(c)
        # WHAT THIS RADIO CAN DO
        c, can = _card("WHAT THIS RADIO CAN DO")
        self.can = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=6,
                               max_children_per_line=6)
        can.append(self.can)
        cc = ctl()
        self.can_note = Gtk.Label(xalign=0, wrap=True, max_width_chars=44, css_classes=["rs-note"])
        cc.append(self.can_note)
        c.append(cc)
        self.body.append(c)
        # RADIO CHECK
        c, chk = _card("RADIO CHECK")
        self.check_sum = Gtk.Label(xalign=0, css_classes=["dash-big"])
        chk.append(self.check_sum)
        self.check = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        chk.append(self.check)
        self.body.append(c)

    def _set_read_off(self, on):
        import config as cfgmod
        self.w.cfg.setdefault("rig_display", {})["read_when_off"] = on
        cfgmod.save_config(self.w.cfg, changed=["rig_display"])
        rd = getattr(self.w, "rig_display", None)
        if rd is not None and not on:
            rd.stop_reader()

    # ------------------------------------------------------------ open / close

    def is_open(self):
        return self.revealer.get_reveal_child()

    def open(self, radio=None):
        self.radio = radio or self.w._radio
        if not self.radio:
            self.w.toast("Pick a radio first")
            return
        self.fill()
        self.revealer.set_reveal_child(True)
        self.run_check()

    def close(self):
        self.revealer.set_reveal_child(False)

    # ------------------------------------------------------------ filling

    def _rc(self):
        return (self.w.cfg.get("radios") or {}).get(self.radio) or {}

    def fill(self):
        w, radio, rc = self.w, self.radio, self._rc()
        st = w.stack
        hf_here = (st.mercury_running or st.modem73_running) and getattr(st, "rigctld_radio", None) == radio
        for c in ("green", "orange", "red"):
            self.light.remove_css_class(c)
        if hf_here:
            self.light.add_css_class("green")
        self.title.set_label(radio.upper())
        self.title.set_tooltip_text(radio)
        _clear(self.tags)
        import radio_iface
        rdisp = getattr(w, "rig_display", None)
        # what the rig screen says: reading over CAT (the panel or rigctld) for the radio on screen
        reading = hf_here or bool(rdisp is not None and getattr(rdisp, "_source", None) in ("panel", "rigctld")
                                  and getattr(w, "_radio", None) == radio)
        self.tags.append(_tag("HF ON" if hf_here else "HF OFF", "lit-green" if hf_here else "dim"))
        self.tags.append(_tag("CAT" if reading else "CAT --", "lit-cyan" if reading else "dim"))
        summ = radio_iface.summary(rc)
        # just the interface's short name (AIOC, not 'AIOC (all-in-one cable)'): the rest is in Connection,
        # so a long one can't make this radio's panel wider than another's (Dec 20: the TX-500's was)
        self.tags.append(_tag(summ.split(" · ")[0].split(" (")[0].upper(), "plain", tip=summ))

        import rig_display_gtk
        model = rc.get("hamlib_model")
        caps = rig_display_gtk._caps_cache.get(model)
        if model is not None and model not in rig_display_gtk._caps_cache:
            def ask():                                   # ask Hamlib, then fill again
                rig_display_gtk.caps_for(model)
                GLib.idle_add(lambda: (self.is_open() and self.radio == radio and self.fill(), False)[1])
            threading.Thread(target=ask, daemon=True).start()
        _clear(self.conn)
        for label, value in rs.connection(rc, caps):
            if label == "Interface":                     # the header shows its name; all of it here, wrapping
                bits = str(value).split(" · ")
                value = " · ".join(bits[1:]) or value
                label = "PTT"
            shown, tip = _port_text(value) if label == "Port" else (value, None)
            self.conn.append(_lcd({"rigctld port": "rigctld"}.get(label, label), shown,
                                  "lit-red" if value == "not set" else None, tip))

        _clear(self.audio)
        device = st.mercury_audio_device(radio) if hasattr(st, "mercury_audio_device") else rc.get("mercury_audio")
        saved = rc.get("tx_audio_level")
        try:
            ast = tx_audio.state(device)
        except Exception as e:                       # never let one card stop the panel
            ast = {"error": str(e)}
        _clear(self.audio_ctl)
        for label, pct, note in rs.audio_lines(ast, saved):
            if pct is None:
                low = (note or "").lower()
                if "isn't plugged in" in low or "not plugged" in low:
                    self.audio.append(_lcd(label, "not plugged in", "lit-red", tip=note))
                elif ast.get("error") or not note:
                    self.audio.append(_lcd(label, "none" if not note else "error", "lit-amber", tip=note))
                    if note:
                        self.audio.append(Gtk.Label(label=note, xalign=0, wrap=True, max_width_chars=40,
                                                    css_classes=["rig-info"]))
                else:
                    self.audio.append(_lcd(label, note))
                continue
            r = Gtk.Box(spacing=10, css_classes=["dash-row"])
            r.append(Gtk.Label(label=label.upper(), xalign=0, width_chars=11, css_classes=["rig-info"]))
            r.append(_bar(pct))
            r.append(Gtk.Label(label=f"{pct}%" + (" ✓" if note == "saved level" else ""), width_chars=6,
                               xalign=1, css_classes=["rig-info", "hi"]))
            self.audio.append(r)
            if note and note != "saved level":
                self.audio.append(Gtk.Label(label=note.upper(), xalign=1, css_classes=["rig-info"]))
        if not rc.get("mercury_audio"):
            self.audio.append(_lcd("Uses", "station default", "dim"))
            self.audio_ctl.append(self._note(f"The {radio} uses the station's default card -- pick its own in "
                                             "Radio profiles."))
        self._tx_gain_row()

        _clear(self.setups)
        _clear(self.setups_lcd)
        sp = getattr(w, "systems", None)
        has = sp is not None and radio in getattr(sp, "setup", {})
        row = Gtk.Box(spacing=8, homogeneous=True)
        for name in ("data", "voice"):
            b = Gtk.Button(label=name.upper(), css_classes=["rig-hw"], sensitive=has)
            b.connect("clicked", lambda _b, n=name: sp.clicked(radio, n))
            row.append(b)
        self.setups.append(row)
        cur = None
        if has and hasattr(w, "rig_display"):
            cur = w.rig_display._saved_setup()
        self.setups_lcd.append(_lcd("Last loaded", cur or "none", "lit-cyan" if cur else "dim"))
        import data_setup
        pid0 = data_setup.profile_id(w.cfg, radio)
        for which in ("data", "voice"):
            saved_one = bool(pid0) and data_setup.has_data(pid0, which=which)
            self.setups_lcd.append(_lcd(f"{which} setup", "saved" if saved_one else "not saved",
                                        "lit-green" if saved_one else "dim"))
        if not has:
            self.setups.append(self._note("Save DATA and VOICE setups in Systems > Radios and TNCs (or load the "
                                          "maker's starting settings there) and they load from here."))
        self.auto_data = Gtk.CheckButton(label=data_setup.SWITCH,
                                         active=data_setup.enabled(w.cfg), margin_top=6)
        self.auto_data.connect("toggled", lambda b: w.set_auto_data(b.get_active()))
        self.setups.append(self.auto_data)
        pid = data_setup.profile_id(w.cfg, radio)
        self.setups.append(self._note(data_setup.SWITCH_NOTE if pid else
                                      "This radio has no saved setups (radio-profile doesn't know it yet)."))

        self.fill_home()
        self.fill_enc()

        self.can.remove_all()
        ab = rs.abilities(caps)
        if ab is None:
            self.can_note.set_label("Hamlib couldn't say what this radio can do (is rigctl installed?). "
                                    "The screen shows the usual set.")
        else:
            for label, on in ab:
                self.can.append(_tag(label.upper(), "lit-green" if on else "dim"))
            self.can_note.set_label("Lit: on the rig display. Dim: this radio can't, so it's left off. "
                                    "From Hamlib -- any radio it knows gets its own list.")
        _fit_wraps(self.body)

    # ------------------------------------------------------------ Mercury TX gain

    def _ini(self):
        mc = self.w.cfg["mercury"]
        from pathlib import Path
        return Path(mc.get("workdir") or "~/.config/offgrid-comms/mercury").expanduser() / "mercury.ini"

    def _tx_gain_row(self):
        """Mercury's TX gain (mercury.ini [audio] tx_gain_db) as a slider, with Level Check beside it."""
        import settings_share
        cur = (settings_share.read_ini(self._ini()).get("audio") or {}).get("tx_gain_db")
        try:
            val = float(cur)
        except (TypeError, ValueError):
            val = None
        r = Gtk.Box(spacing=10, css_classes=["rs-row"])
        r.append(Gtk.Label(label="TX gain", xalign=0, width_chars=8))
        import mercury_tune
        # Mercury reads below -20 as -20 (Dec 28: -21.0 "reads as: -20"), so the slider stops there
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, mercury_tune.GAIN_MIN, mercury_tune.GAIN_MAX, 0.5)
        sc.set_hexpand(True)
        sc.set_draw_value(False)
        sc.set_value(val if val is not None else 0)
        r.append(sc)
        lab = Gtk.Label(label=f"{val:.1f} dB" if val is not None else "default", width_chars=8, xalign=1,
                        css_classes=["rs-value"])
        r.append(lab)
        lc = Gtk.Button(label="LEVEL", css_classes=["rig-hw", "small"], valign=Gtk.Align.CENTER,
                        tooltip_text="Level check")
        lc.connect("clicked", lambda _b: self.w.open_level_check())
        r.append(lc)
        tn = Gtk.Button(label="TONE", css_classes=["rig-hw", "small"], valign=Gtk.Align.CENTER,
                        tooltip_text="Set drive: Mercury holds a tone while you watch the ALC")
        tn.connect("clicked", lambda _b: self._set_drive(sc))
        r.append(tn)
        self.audio_ctl.append(r)
        # the note on its own line: beside the button it was measured too short and ran into the next section
        note = self._note("Mercury's drive into the radio. Lower it if Level check shows distortion or ALC moves.")
        self.audio_ctl.append(note)
        self._gain_timer = None

        def changed(s):
            v = round(s.get_value() * 2) / 2
            lab.set_label(f"{v:.1f} dB")
            if self._gain_timer:
                GLib.source_remove(self._gain_timer)
            self._gain_timer = GLib.timeout_add(700, lambda: self._save_gain(v, note))
        sc.connect("value-changed", changed)

    def _set_drive(self, scale):
        import tune_gtk
        tune_gtk.SetDriveWindow(self.w, self.radio, on_gain=lambda v: scale.set_value(v))

    def _save_gain(self, v, note):
        import settings_share
        self._gain_timer = None
        try:
            settings_share._set_ini(self._ini(), {"audio": {"tx_gain_db": f"{v:.1f}"}})
        except OSError as e:
            self.w.toast(f"TX gain not saved: {e}")
            return False
        self.w._log(f"[mercury] TX gain {v:.1f} dB (mercury.ini)")
        st = self.w.stack
        cli = getattr(self.w, "merc_status", None)
        if st.mercury_running and cli is not None and cli.set_tx_gain(v):
            # Dec 28: straight to the running Mercury (its UI socket), no restart
            note.set_label(f"{v:.1f} dB -- in use now, and saved.")
            self.w._log(f"[mercury] TX gain {v:.1f} dB sent to the running Mercury")
        elif st.mercury_running:
            note.set_label(f"Saved ({v:.1f} dB). Mercury reads it when it starts: restart it to use it now.")
            self.w.toast_action(f"TX gain {v:.1f} dB saved", "Restart Mercury", self._restart_mercury)
        else:
            note.set_label(f"Saved ({v:.1f} dB). Used the next time Mercury starts.")
        return False

    def _restart_mercury(self, keep_crypto=False):
        """keep_crypto: restarting to put a new encryption mode in force -- "until HF stops"
        mustn't turn it straight back off."""
        w = self.w
        if not w.stack.mercury_running:
            return
        w.stack.crypto_keep = keep_crypto
        w.stop_mercury()
        GLib.timeout_add(1500, lambda: (w.start_mercury(restart=True), False)[1])

    def fill_home(self):
        """Take over as home / Hand back and relaying, here as well as in Systems: who answers as
        home right now (the claim, its lease, when home was last heard) and the one button."""
        import features
        import standin
        w = self.w
        mc = w.cfg["mercury"]
        home, me = standin.home_call(mc), (mc.get("mycall") or "").upper()
        show = bool(me) and me != home and features.on(w.cfg, "relay") and hasattr(w, "home_state")
        self.home_card.set_visible(show)
        _clear(self.home)
        _clear(self.home_lcd)
        if not show:
            return
        st = w.home_state()
        acting = st["state"] == "self"
        self.home_lcd.append(_lcd("Answering", f"{me} as {home}" if acting else "as itself",
                                  "lit-amber" if acting else "dim"))
        self.home_lcd.append(Gtk.Label(label=standin.state_text(st), xalign=0, wrap=True, max_width_chars=40,
                                       css_classes=["rig-info", "hi"]))
        b = Gtk.Button(label="HAND BACK" if acting else f"TAKE OVER AS {home}…", css_classes=["rig-hw", "rs-btn"])
        b.connect("clicked", lambda _b: (w.hand_back_home() if standin.acting(mc) else w.take_over_home()))
        self.home.append(b)
        if acting:
            n = len(standin.held(mc))
            note = (f"Calls to {home} reach this station. {n} message{'s' if n != 1 else ''} held for home. "
                    f"Hears {home} itself: hands back by itself.")
        else:
            note = (f"When {home} is off the air, this station answers for it and holds its mail until you "
                    "hand back. Never touches the home repeater.")
        self.home.append(Gtk.Label(label=note, xalign=0, wrap=True, max_width_chars=44, css_classes=["rs-note"]))
        rel = Gtk.CheckButton(label="Relay mail for other stations", active=bool(mc.get("relay_for_others")))
        sp = getattr(w, "systems", None)
        rel.connect("toggled", lambda c: sp and sp._set_relay("relay_for_others", c.get_active()))
        self.home.append(rel)

    # ------------------------------------------------------------ encryption

    def _switch(self, options, current, on_pick):
        row = Gtk.Box(css_classes=["linked"])      # not homogeneous: ENCRYPTED ONLY would widen all three
        for key, label in options:
            b = Gtk.Button(label=label, css_classes=["setup-btn", "rs-switch"] + (["current"] if key == current else []),
                           hexpand=True)            # the same lit look as HF USE
            b.connect("clicked", lambda _b, k=key: on_pick(k))
            row.append(b)
        return row

    def _note(self, text):
        return Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=NOTE_CHARS, css_classes=["rs-note"])

    def fill_enc(self):
        """Mercury 1.9.27's session encryption: OFF / MIXED / ENCRYPTED ONLY,
        how long it stays on, this station's key and the stations it trusts."""
        import mercury_crypto as mcr
        w, box = self.w, self.enc
        _clear(box)
        s = mcr.settings(w.cfg)
        scr = self.enc_lcd
        _clear(scr)
        scr.append(_lcd("Mode", mcr.LABELS[s["mode"]], MODE_LOOK[s["mode"]]))
        if s["mode"] != "off":
            scr.append(_lcd("Stays on", mcr.HOLD_LABELS[s["hold"]], "plain"))
        link = getattr(w, "_link_crypto", None) if getattr(w, "_link_state", None) == "connected" else None
        scr.append(_lcd("This link", {"enc": "encrypted", "clear": "in the clear"}.get(link, "no link"),
                        {"enc": "lit-green", "clear": "lit-red"}.get(link, "dim")))
        box.append(self._switch([(m, mcr.LABELS[m]) for m in mcr.MODES], s["mode"], self._pick_mode))
        if s["mode"] == "optional":
            # MIXED: how ordinary links go (Dec 21)
            box.append(self._switch([(k, mcr.LINK_LABELS[k]) for k in mcr.LINKS], s["links"], self._pick_links))
        box.append(self._switch([(h, mcr.HOLD_LABELS[h]) for h in mcr.HOLDS], s["hold"], self._pick_hold))
        box.append(self._note(mcr.status_text(w.cfg, link)))
        box.append(self._note(mcr.LINK_NOTES[s["links"]] if s["mode"] == "optional" else mcr.MODE_NOTE))
        try:
            binary = w.stack._find_bin(w.cfg["mercury"].get("binary"), ["~/mercury/mercury", "/usr/bin/mercury"])
        except Exception:
            binary = None
        if binary and mcr.has_crypto(binary) is False:
            box.append(self._note("This Mercury was built without encryption. Update Mercury in Systems > "
                                  "Status and updates to turn it on (it builds with it now)."))
        # this station's key
        try:
            pub = mcr.station_pub()
        except mcr.Bad as e:
            pub = None
            box.append(self._note(str(e)))
        me = (w.cfg["mercury"].get("mycall") or "").upper()
        scr.append(_lcd("This station", mcr.fingerprint(pub) if pub else "no key yet", None if pub else "lit-amber"))
        kr = Gtk.Box(spacing=8, homogeneous=True)
        mk = Gtk.Button(label="NEW KEY…" if pub else "MAKE KEY", css_classes=["rig-hw", "rs-btn"])
        mk.connect("clicked", lambda _b: self._make_key(bool(pub)))
        kr.append(mk)
        sv = Gtk.Button(label="SAVE MY KEY…", css_classes=["rig-hw", "rs-btn"], sensitive=bool(pub and me))
        sv.connect("clicked", lambda _b: self._save_key(me, pub))
        kr.append(sv)
        box.append(kr)
        # the stations it trusts
        peers = mcr.peers()
        import home_key
        import standin
        mc = w.cfg["mercury"]
        try:
            now_home = home_key.current(mc) if home_key.applies(mc) else None
        except OSError:
            now_home = None
        home = standin.home_call(mc)
        me = (mc.get("mycall") or "").upper()
        can_tick = bool(me) and me != home        # home itself has nobody to stand in for it
        tick_w = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)   # fingerprints line up with or without a box
        for call, _pub, fp in peers:
            r = Gtk.Box(spacing=8, css_classes=["dash-row"])
            label = call
            if call == standin.home_call(mc) and now_home and now_home != call:
                # trying a stand-in's key for home's callsign (home_key.py, Dec 21)
                label = f"{call} → {now_home}"
                r.set_tooltip_text(f"Calls to {call} try {now_home}'s key: home didn't answer with its own, so "
                                   f"{now_home} may be standing in. Home's key comes back by itself.")
            r.append(Gtk.Label(label=label, xalign=0, width_chars=11, css_classes=["rig-info"]))
            r.append(Gtk.Label(label=fp, xalign=1, hexpand=True, selectable=True, css_classes=["rig-info", "hi"]))
            if can_tick and call not in (home, me):
                # may this station stand in for home? Its key is then accepted for home's callsign, and its
                # signed take-over notices believed (Dec 21)
                cb = Gtk.CheckButton(active=standin.may_stand_in(mc, call), valign=Gtk.Align.CENTER,
                                     tooltip_text=f"May stand in for {home}: its key is accepted for calls to "
                                                  f"{home}, and its take-over notices are believed")
                cb.connect("toggled", lambda b, c=call: self._set_standin(c, b.get_active()))
                tick_w.add_widget(cb)
                r.append(cb)
            elif can_tick:
                gap = Gtk.Box()
                tick_w.add_widget(gap)
                r.append(gap)
            x = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat", "rs-x"],
                           tooltip_text=f"Stop trusting {call}")
            x.connect("clicked", lambda _b, c=call: self._remove_peer(c))
            r.append(x)
            scr.append(r)
        if not peers:
            scr.append(_lcd("Stations", "no keys", "dim"))
        add = Gtk.Button(label="ADD A STATION'S KEY…", css_classes=["rig-hw", "rs-btn"])
        add.connect("clicked", lambda _b: self._add_peer())
        box.append(add)
        have = (("Stations with a key here: " + ", ".join(c for c, _p, _f in peers) + ". ") if peers else
                "No station keys yet: MIXED stays in the clear, ENCRYPTED ONLY reaches nobody. ")
        box.append(self._note(have + "Keys come in station kits, or as a <CALL>.pub file on USB. Compare the "
                                     "fingerprint with that station by voice or in person before you trust it."
                              + (f" A tick: that station may stand in for {home} -- its own key is accepted "
                                 f"for calls to {home} while home is off the air." if can_tick and
                                 any(c not in (home, me) for c, _p, _f in peers) else "")))
        _fit_wraps(box)
        _fit_wraps(self.enc_lcd)

    def _changed_enc(self, what):
        import config as cfgmod
        import mercury_crypto as mcr
        w = self.w
        cfgmod.save_config(w.cfg, changed=["mercury"])
        w._log(f"[mercury] encryption: {what}")
        try:
            mcr.apply_ini(w.cfg)
        except OSError as e:
            w.toast(f"mercury.ini not written: {e}")
        self.fill_enc()
        w._update_status_line()
        if hasattr(w, "_show_compose"):
            w._show_compose()                      # the lock beside SEND follows the mode at once (Dec 20)
        if hasattr(w, "_refresh_mail"):
            w._mail_sig = None
            w._refresh_mail()                      # and encrypted-only mail moves to held if it must, now
        if hasattr(w, "rig_display"):
            w.rig_display._enc_tag()

    def _pick_mode(self, mode):
        """Mercury reads [crypto] only when it starts. With Mercury running, a new mode means a
        restart; ENCRYPTED ONLY is never set without one (until then everything would go in the
        clear while the screen said otherwise)."""
        import mercury_crypto as mcr
        w = self.w
        cur = mcr.settings(w.cfg)["mode"]
        if mode == cur:
            return
        running = getattr(w.stack, "crypto_running", None) if w.stack.mercury_running else None

        def apply(restart):
            mcr.set_mode(w.cfg, mode)
            self._changed_enc(mcr.LABELS[mode])
            if restart:
                w._log(f"[mercury] restarting Mercury for encryption {mcr.LABELS[mode]}")
                self._restart_mercury(keep_crypto=True)

        import copy
        trial = copy.deepcopy(w.cfg)
        mcr.set_mode(trial, mode)
        target = mcr.run_mode(trial)           # MIXED, clear unless needed runs as off until needed

        def decided():
            if running is None or target == running:
                apply(False)                     # HF off (it starts with it), or back to what's running
                return
            was = mcr.LABELS[running]
            if mode == "required":
                w.ask("Restart Mercury for ENCRYPTED ONLY?",
                      f"Mercury is running with encryption {was} and reads the setting only when it starts. "
                      "ENCRYPTED ONLY isn't set without a restart -- until then messages would still go in the "
                      "clear. Restarting ends any session in progress.",
                      lambda rid: apply(True) if rid == "restart" else self.fill_enc(),
                      [("cancel", "Cancel", None), ("restart", "Restart Mercury now", "suggested")],
                      default="restart")
            else:
                w.ask("Restart Mercury now?",
                      f"Mercury is running with encryption {was}; {mcr.LABELS[mode]} takes effect when it restarts. "
                      "Restarting ends any session in progress. Later: the ENC light shows RESTART until then.",
                      lambda rid: apply(rid == "restart") if rid in ("restart", "later") else self.fill_enc(),
                      [("cancel", "Cancel", None), ("later", "Later", None),
                       ("restart", "Restart now", "suggested")], default="restart")
        if cur == "off":
            w.ask("Turn on encryption?", mcr.CONFIRM,
                  lambda rid: decided() if rid == "on" else self.fill_enc(),
                  [("cancel", "Cancel", None), ("on", f"Turn on: {mcr.LABELS[mode]}", "destructive")],
                  default="cancel")
        else:
            decided()

    def _pick_links(self, links):
        """MIXED: clear unless a message needs it, or encrypt every link it can. Mercury restarts if what it
        runs with changes (and no link is up; otherwise at the link's end)."""
        import mercury_crypto as mcr
        w = self.w
        if mcr.settings(w.cfg)["links"] == links:
            return
        mcr.set_links(w.cfg, links)
        if links == "always":
            mcr.set_needed(w.cfg, False)
        self._changed_enc("MIXED: " + mcr.LINK_LABELS[links].lower())
        running = getattr(w.stack, "crypto_running", None) if w.stack.mercury_running else None
        if mcr.pending(w.cfg, running):
            if getattr(w, "_link_state", None) in ("connected", "calling") or \
                    (hasattr(w, "_hanging_up") and w._hanging_up()):
                w._log("[mercury] the new setting takes effect when this link ends")
            else:
                w._log(f"[mercury] restarting Mercury for MIXED: {mcr.LINK_LABELS[links].lower()}")
                self._restart_mercury(keep_crypto=True)
        if hasattr(w, "_enc_need_check"):
            w._enc_need_check()

    def _pick_hold(self, hold):
        import mercury_crypto as mcr
        mcr.set_hold(self.w.cfg, hold)
        self._changed_enc("stays on " + ("until HF stops" if hold == "session" else "any time"))

    def _make_key(self, replace):
        import mercury_crypto as mcr
        w = self.w

        def go(rid="make"):
            if rid != "make":
                return
            try:
                pub = mcr.make_key()
            except OSError as e:
                w.alert("No key made", str(e))
                return
            w._log(f"[mercury] new encryption key, fingerprint {mcr.fingerprint(pub)}")
            try:
                mcr.apply_ini(w.cfg)
            except OSError:
                pass
            self.fill_enc()
        if replace:
            w.ask("New encryption key?", "The other stations will need your new public key before they can "
                  "reach you encrypted. The old key is kept beside it (station.key.old-…).", go,
                  [("cancel", "Cancel", None), ("make", "Make a new key", "destructive")], default="cancel")
        else:
            go()

    def _file_dialog(self, title, name=None):
        from gi.repository import Gio
        import plans_gtk
        dlg = Gtk.FileDialog(title=title, initial_name=name) if name else Gtk.FileDialog(title=title)
        usb = plans_gtk._usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))
        return dlg

    def _save_key(self, me, pub):
        import mercury_crypto as mcr
        w = self.w
        dlg = self._file_dialog("Save this station's public key", mcr.pub_file_name(me))

        def saved(d, res):
            try:
                out = d.save_finish(res).get_path()
                with open(out, "wb") as f:
                    f.write(pub)
            except GLib.Error:
                return
            except OSError as e:
                w.alert("Not saved", str(e))
                return
            w.toast(f"Saved {out.rsplit('/', 1)[-1]} -- fingerprint {mcr.fingerprint(pub)}")
        dlg.save(w.win, None, saved)

    def _add_peer(self):
        import mercury_crypto as mcr
        w = self.w
        dlg = self._file_dialog("A station's Mercury key (<CALL>.pub)")

        def picked(d, res):
            try:
                path = d.open_finish(res).get_path()
                call, pub = mcr.read_pub(path)
            except GLib.Error:
                return
            except (OSError, mcr.Bad) as e:
                w.alert("Not a key", str(e))
                return

            def trust(rid):
                if rid != "trust":
                    return
                mcr.add_peer(call, pub)
                w._log(f"[mercury] trusting {call}'s encryption key {mcr.fingerprint(pub)}")
                self._changed_enc(f"{call}'s key added")
            w.ask(f"Trust {call}'s key?", f"Fingerprint\n\n{mcr.fingerprint(pub)}\n\nCompare it with {call} by "
                  "voice or in person. Only trust it if it matches.", trust,
                  [("cancel", "Cancel", None), ("trust", "It matches -- trust it", "suggested")], default="cancel")
        dlg.open(w.win, None, picked)

    def _set_standin(self, call, ok):
        """Tick / untick: may CALL stand in for home. Unticked while its key is the one being tried
        for home's callsign: home's own key goes back at once."""
        import config as cfgmod
        import home_key
        import standin
        w = self.w
        mc = w.cfg["mercury"]
        if standin.may_stand_in(mc, call) == ok:
            return
        standin.set_may_stand_in(mc, call, ok)
        cfgmod.save_config(w.cfg, changed=["mercury"])
        home = standin.home_call(mc)
        w._log(f"[home] {call} {'may' if ok else 'may no longer'} stand in for {home}")
        if not ok:
            try:
                if home_key.current(mc) is None and home_key.restore(mc):
                    w._log(f"[crypto] calls to {home} use home's own key again")
            except OSError as e:
                w._log(f"[crypto] {home}'s key: {e}")
        self.fill_enc()

    def _remove_peer(self, call):
        import mercury_crypto as mcr
        w = self.w

        def go(rid):
            if rid == "remove" and mcr.remove_peer(call):
                self._changed_enc(f"{call}'s key removed")
        w.ask(f"Stop trusting {call}?", f"Encrypted links with {call} stop working until you add its key again.",
              go, [("cancel", "Cancel", None), ("remove", "Remove", "destructive")], default="cancel")

    def run_check(self):
        radio = self.radio
        if not radio:
            return
        self.b_check.set_sensitive(False)
        self.check_sum.set_label("CHECKING…")
        st = self.w.stack
        rc = self._rc()
        from systems_page import port_open
        up = port_open(rc.get("rigctld_port", 4532))
        cmd = st.mercury.cmd if (st.mercury_running and getattr(st, "rigctld_radio", None) == radio) else None
        cfg = self.w.cfg

        def work():
            try:
                items = radio_check.items(cfg, radio, rigctld_up=up, mercury_cmd=cmd)
            except Exception as e:
                items = [{"what": "Check", "ok": False, "detail": str(e)}]
            GLib.idle_add(self._checked, items)
        threading.Thread(target=work, daemon=True).start()

    def _checked(self, items):
        _clear(self.check)
        for it in items:
            r = Gtk.Box(spacing=10, css_classes=["rs-check"])
            ok = it["ok"]
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            col.append(Gtk.Label(label=it["what"].upper(), xalign=0, css_classes=["rig-info", "hi"]))
            col.append(Gtk.Label(label=it["detail"], xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                 max_width_chars=34, css_classes=["rig-info"]))
            r.append(col)
            r.append(Gtk.Label(label={True: "OK", False: "FIX"}.get(ok, "--"), valign=Gtk.Align.START,
                               css_classes=["rig-tag", {True: "lit-green", False: "lit-red"}.get(ok, "dim")]))
            self.check.append(r)
        summ = rs.check_summary(items)
        self.check_sum.set_label(summ.upper())
        for c in ("ok", "warn"):
            self.check_sum.remove_css_class(c)
        self.check_sum.add_css_class("ok" if summ == "All good" else "warn")
        _fit_wraps(self.check)
        self.b_check.set_sensitive(True)
        self.items = items                            # for the tests
        return False
