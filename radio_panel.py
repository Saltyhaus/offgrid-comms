"""
The radio panel: a side panel that slides out on the right of the main
window with the controls you reach for while operating -- for radios OffGrid
has extra controls for (the TX-500 for now). The header's panel button shows
it and hides it; the button is only there while such a radio is picked.

Wide window: it sits beside Messages, Radio and Plan. Narrow (tablet): it
slides over the page and goes away when you tap outside it.

It reads the radio every few seconds only while it's open, through the
rigctld that owns the radio (the one HF runs, or one it starts when you press
Connect -- given back the moment anything else starts the radio's rigctld).
"""

import datetime as dt
import threading
import time

from gi.repository import Adw, GLib, GObject, Gtk

import config as cfgmod
import radio_devices
import tx500
from radio_profile import CatError

PANEL_MODELS = {2050}                 # Hamlib models with a panel: the TX-500
POLL_MS = 2500                        # while the panel is open

# the toggle buttons, in the order of Lab599's app: key in tx500.TOGGLES -> short label
BUTTONS = [("pre", "PRE"), ("att", "ATT"), ("nr", "NR"), ("nb", "NB"),
           ("notch", "NF"), ("dif", "DIF"), ("vox", "VOX"), ("comp", "CMR")]
SLIDERS = [("power", "PWR", 5), ("dig", "DIG", 1), ("rf", "RF", 1), ("agc", "AGC", 1)]


def has_panel(cfg, radio):
    rc = (cfg.get("radios") or {}).get(radio or "") or {}
    return rc.get("hamlib_model") in PANEL_MODELS


def wanted_open(cfg):
    return bool((cfg.get("ui") or {}).get("radio_panel_open"))


def remember_open(cfg, on):
    ui = cfg.setdefault("ui", {})
    if bool(ui.get("radio_panel_open")) != bool(on):
        ui["radio_panel_open"] = bool(on)
        cfgmod.save_config(cfg, changed=["ui"])


def headline(s):
    """'14.0740 MHz USB · RX' from a status read."""
    f = f"{s['freq'] / 1e6:.4f} MHz" if s.get("freq") else "-- MHz"
    return f"{f} {s.get('mode') or ''} · {'TX' if s.get('tx') else 'RX'}".replace("  ", " ")


# the mode buttons: the label on the button -> the TX-500's MD code
MODE_BUTTONS = [("LSB", "1"), ("USB", "2"), ("CW", "3"), ("AM", "5"), ("FM", "4"), ("DIG", "6")]


class RadioPanel:
    """Built once by the main window; sync() after the picked radio or its profile changes."""

    def __init__(self, w):
        self.w = w
        self.radio = None
        self._timer = None
        self._busy = False                   # a read in flight
        self._quiet = False                  # filling the controls from the radio
        self._pending = {}                   # slider key -> timeout id while you're dragging
        self._own = None                     # a rigctld we started (Connect)
        self._restoring = False

        import status_bar_gtk          # OffGrid's own icon, so it shows whatever the system's icon theme has
        self.button = Gtk.ToggleButton(icon_name=status_bar_gtk.icon_name("panel"), visible=False,
                                       tooltip_text="Radio controls")
        self.split = Adw.OverlaySplitView(sidebar_position=Gtk.PackType.END, show_sidebar=False,
                                          min_sidebar_width=280, max_sidebar_width=340,
                                          sidebar_width_fraction=0.3)
        self.split.bind_property("show-sidebar", self.button, "active",
                                 GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
        self.split.connect("notify::show-sidebar", self._shown_changed)
        self.split.connect("notify::collapsed", self._collapsed_changed)
        self.split.set_sidebar(self._build())

    # ------------------------------------------------------------ building

    def _build(self):
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        self.title = Adw.WindowTitle(title="Radio", subtitle="")
        hb.set_title_widget(self.title)
        full = Gtk.Button(icon_name="preferences-other-symbolic", tooltip_text="All the controls…")
        full.connect("clicked", lambda _b: self.open_full())
        hb.pack_start(full)
        close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Hide the panel")
        close.connect("clicked", lambda _b: self.split.set_show_sidebar(False))
        hb.pack_end(close)
        tv.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_start=12, margin_end=12, margin_top=6, margin_bottom=12)
        box.add_css_class("radio-panel")

        import freq_dial
        self.dial = freq_dial.FreqDial(digits=8, low=tx500.HF_LOW, high=tx500.HF_HIGH, css="panel-readout",
                                       on_change=self.tune)
        top = Gtk.Box(spacing=8)
        top.append(self.dial)
        self.rxtx = Gtk.Label(label="", hexpand=True, xalign=1, css_classes=["heading"])
        top.append(self.rxtx)
        self.now = Gtk.Label(label="", xalign=0, css_classes=["dim-label", "caption"], wrap=True)
        box.append(top)
        box.append(self.now)

        # not connected: why, and a Connect button
        self.offline = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, visible=False)
        self.off_why = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        self.b_connect = Gtk.Button(label="Connect", halign=Gtk.Align.START, css_classes=["suggested-action"])
        self.b_connect.connect("clicked", lambda _b: self.connect_radio())
        self.offline.append(self.off_why)
        self.offline.append(self.b_connect)
        box.append(self.offline)

        # under the dial: the knob/wheel step, and typing a frequency
        srow = Gtk.Box(spacing=6)
        self.step_lbl = Gtk.Label(xalign=0, hexpand=True, css_classes=["dim-label", "caption"])
        srow.append(self.step_lbl)
        self.enter = Gtk.MenuButton(icon_name="input-dialpad-symbolic", tooltip_text="Type a frequency",
                                    css_classes=["flat"])
        pop = Gtk.Popover()
        pe = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=6, margin_end=6,
                     margin_top=6, margin_bottom=6)
        self.enter_entry = Gtk.Entry(placeholder_text="7.074 · 14074 · 3573000", input_purpose=Gtk.InputPurpose.NUMBER)
        self.enter_entry.connect("activate", lambda e: self._typed(e.get_text()))
        pe.append(Gtk.Label(label="MHz, kHz or Hz", xalign=0, css_classes=["dim-label", "caption"]))
        pe.append(self.enter_entry)
        pop.set_child(pe)
        self.enter.set_popover(pop)
        srow.append(self.enter)
        box.append(srow)

        self.controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(self.controls)
        self.mp = None
        self._build_controls(False)

        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=box)
        tv.set_content(sw)
        return tv

    # ------------------------------------------------------------ the controls, per model

    def _build_controls(self, mp):
        """TX-500: the controls as they were. TX-500MP: band buttons, the tuner, then Receive and Transmit."""
        if mp == self.mp:
            return
        self.mp = mp
        child = self.controls.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.controls.remove(child)
            child = nxt
        c = self.controls
        self.band_btns = {}
        # band down / up (rev. 4 BD/BU; not on the TX-500MP)
        self.bands = Gtk.Box(spacing=0, css_classes=["linked"], homogeneous=True, visible=not mp)
        for up, icon, tip in ((False, "go-previous-symbolic", "Previous band"), (True, "go-next-symbolic", "Next band")):
            b = Gtk.Button(tooltip_text=tip)
            inner = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
            if not up:
                inner.append(Gtk.Image(icon_name=icon))
            inner.append(Gtk.Label(label="Band " + ("up" if up else "down")))
            if up:
                inner.append(Gtk.Image(icon_name=icon))
            b.set_child(inner)
            b.connect("clicked", lambda _b, u=up: self._send(lambda r: r.band(u)))
            self.bands.append(b)
        if mp:
            bg = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=6,
                             max_children_per_line=6, row_spacing=4, column_spacing=4)
            for name, *_rest in tx500.BANDS:
                b = Gtk.Button(label=name, tooltip_text=f"{name} m (where you last were on it)")
                b.add_css_class("band-btn")
                b.connect("clicked", lambda _b, n=name: self.go_band(n))
                bg.append(b)
                self.band_btns[name] = b
            c.append(bg)
        else:
            c.append(self.bands)

        md = Gtk.Box(spacing=0, css_classes=["linked"], homogeneous=True)
        self.md = {}
        for name, code in MODE_BUTTONS:
            b = Gtk.ToggleButton(label=name, tooltip_text=f"Mode {name}")
            if self.md:
                b.set_group(next(iter(self.md.values())))
            b.connect("toggled", lambda btn, c_=code: btn.get_active() and self._send(lambda r: r.set("MD", c_)))
            md.append(b)
            self.md[code] = b
        c.append(md)

        if mp:
            c.append(self._tuner_card())

        def toggles(keys):
            g = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                            min_children_per_line=4, max_children_per_line=4, row_spacing=6, column_spacing=6)
            for key, label in BUTTONS:
                if key not in keys:
                    continue
                cmd, long_label = tx500.TOGGLES[key]
                b = Gtk.ToggleButton(label=label, tooltip_text=long_label)
                b.connect("toggled", lambda btn, c_=cmd: self._send(lambda r, v=btn.get_active(): r.set(c_, v)))
                g.append(b)
                self.tg[key] = b
            return g

        def heading(text):
            return Gtk.Label(label=text, xalign=0, css_classes=["heading"])

        self.tg = {}
        self.sl, self.sl_val, self.sl_row = {}, {}, {}
        fl = Gtk.Box(spacing=0, css_classes=["linked"], homogeneous=True)
        self.fil = []
        for i, name in enumerate(tx500.FILTERS):
            b = Gtk.ToggleButton(label=name, tooltip_text=f"Receive filter {name}")
            if self.fil:
                b.set_group(self.fil[0])
            b.connect("toggled", lambda btn, n=i: btn.get_active() and self._send(lambda r: r.set_filter(n)))
            fl.append(b)
            self.fil.append(b)

        if mp:
            c.append(heading("Receive"))
            c.append(toggles({"pre", "att", "nr", "nb", "notch", "dif"}))
            c.append(Gtk.Label(label="Filter", xalign=0, css_classes=["caption", "dim-label"]))
            c.append(fl)
            for key, label, step in (("rf", "RF", 1), ("agc", "AGC", 1)):
                c.append(self._slider(key, label, step))
            c.append(heading("Transmit"))
            for key, label, step in (("power", "PWR", 5), ("dig", "DIG", 1), ("tune", "TUNE PWR", 1)):
                c.append(self._slider(key, label, step))
            c.append(toggles({"vox", "comp"}))
            c.append(self._ctcss_row())
        else:
            c.append(toggles({k for k, _l in BUTTONS}))
            c.append(heading("Filter"))
            c.append(fl)
            for key, label, step in SLIDERS:
                c.append(self._slider(key, label, step))

        btns = Gtk.Box(spacing=6, homogeneous=True)
        b = Gtk.Button(label="Save VFO…", tooltip_text="The current frequency into the first free channel")
        b.connect("clicked", lambda _b: self.save_vfo())
        btns.append(b)
        b = Gtk.Button(label="Set clock", tooltip_text="The radio's clock to this computer's")
        b.connect("clicked", lambda _b: self.set_clock())
        btns.append(b)
        c.append(btns)
        c.append(self._knob_row())

    def _slider(self, key, label, step):
        _q, _p, lo, hi, _wd, long_label = tx500.LEVELS[key]
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        top = Gtk.Box(spacing=6)
        top.append(Gtk.Label(label=label, xalign=0, hexpand=True, css_classes=["heading"], tooltip_text=long_label))
        val = Gtk.Label(label="--", xalign=1, css_classes=["numeric"])
        top.append(val)
        row.append(top)
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        sc.set_draw_value(False)
        sc.set_hexpand(True)
        sc.connect("value-changed", lambda s_, k=key: self._slid(k, s_.get_value()))
        row.append(sc)
        self.sl[key], self.sl_val[key], self.sl_row[key] = sc, val, row
        return row

    # ---- the MP's tuner

    def _tuner_card(self):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["card", "tuner-card"])
        card.set_margin_top(2)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=10, margin_end=10,
                        margin_top=8, margin_bottom=8)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label="Tuner", xalign=0, css_classes=["heading"]))
        self.atu_state = Gtk.Label(label="", xalign=0, hexpand=True, css_classes=["dim-label", "caption"])
        top.append(self.atu_state)
        self.atu_sw = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="ATU in (on) or bypass (off)")
        self.atu_sw.connect("notify::active", lambda sw, _p: self._send(lambda r, v=sw.get_active(): r.set_tuner(v)))
        top.append(self.atu_sw)
        self.tune_btn = Gtk.Button(label="TUNE", css_classes=["suggested-action"],
                                   tooltip_text="Run the tuner: transmits a carrier at TUNE power")
        self.tune_btn.connect("clicked", lambda _b: self.tune_atu())
        top.append(self.tune_btn)
        inner.append(top)
        mrow = Gtk.Box(spacing=8)
        mrow.append(Gtk.Label(label="SWR", css_classes=["caption", "dim-label"]))
        self.swr_bar = Gtk.LevelBar(min_value=0, max_value=tx500.SWR_DOTS, hexpand=True, valign=Gtk.Align.CENTER)
        for k in ("low", "high", "full"):
            self.swr_bar.remove_offset_value(k)
        mrow.append(self.swr_bar)
        self.swr_val = Gtk.Label(label="--", width_chars=7, xalign=1, css_classes=["numeric"])
        mrow.append(self.swr_val)
        inner.append(mrow)
        self.tune_note = Gtk.Label(label="", xalign=0, wrap=True, css_classes=["caption", "dim-label"])
        inner.append(self.tune_note)
        # after a tune: what did the radio's screen say? (turns RM1's dots into an SWR number)
        self.cal_row = Gtk.Box(spacing=6, visible=False)
        self.cal_entry = Gtk.Entry(placeholder_text="SWR the radio showed, e.g. 1.3", hexpand=True,
                                   input_purpose=Gtk.InputPurpose.NUMBER)
        self.cal_entry.connect("activate", lambda _e: self._cal_save())
        self.cal_row.append(self.cal_entry)
        cb = Gtk.Button(label="Keep")
        cb.connect("clicked", lambda _b: self._cal_save())
        self.cal_row.append(cb)
        xb = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat"], tooltip_text="Skip")
        xb.connect("clicked", lambda _b: self.cal_row.set_visible(False))
        self.cal_row.append(xb)
        inner.append(self.cal_row)
        card.append(inner)
        return card

    def _rc(self):
        return (self.w.cfg.get("radios") or {}).get(self.radio or "") or {}

    def _swr_text(self, dots):
        text, q = tx500.swr_text(dots, self._rc().get("swr_cal"))
        return text, {"good": "success", "fair": "warning", "bad": "error"}.get(q)

    def _show_swr(self, dots):
        self.swr_bar.set_value(min(tx500.SWR_DOTS, dots or 0))
        text, look = self._swr_text(dots)
        self.swr_val.set_label(text)
        for k in ("success", "warning", "error"):
            (self.swr_val.add_css_class if k == look else self.swr_val.remove_css_class)(k)

    def _tune_note_text(self, freq):
        band = tx500.band_of(freq)
        log = (self._rc().get("tune_log") or {}).get(band or "")
        if not band:
            return "Not on a ham band."
        if not log:
            return f"{band} m: not tuned yet."
        when = dt.datetime.fromtimestamp(log["at"]).strftime("%b %d %H:%M")
        if log.get("dots") is None:
            return f"{band} m: tuned at {log['hz'] / 1e6:.3f} MHz, {when} -- SWR on the radio's screen."
        text, _l = self._swr_text(log.get("dots"))
        return f"{band} m: last tune SWR {text} at {log['hz'] / 1e6:.3f} MHz, {when}."

    def tune_atu(self):
        import emcon
        if not self.radio:
            return
        lvl = getattr(self.w, "_emcon", 1)
        if not emcon.allows(lvl, "hf"):
            self.w.alert("Not at this EMCON", emcon.blocked_text(lvl, "hf"))
            return
        st = getattr(self.w, "stack", None)
        if st is not None and getattr(st, "mercury_running", False):
            self.w.confirm("Mercury is on", "A tune transmits a carrier for a few seconds -- it can step on a "
                           "Mercury transmission. Tune anyway?", self._tune_go, yes="Tune")
            return
        self._tune_go()

    def _tune_go(self):
        addr, radio = self.addr(), self.radio
        freq = self.dial.hz
        self._busy = True                       # no status reads while it tunes
        self.tune_btn.set_sensitive(False)
        self.tune_btn.set_label("TUNING…")
        self.cal_row.set_visible(False)

        def sample(dots, watts):
            def show():
                self._show_swr(dots)
                self.rxtx.set_label(f"TX {watts:g} W" if watts else "TX")
                rd = getattr(self.w, "rig_display", None)
                if rd is not None and hasattr(rd, "swr_live"):
                    rd.swr_live(dots)
                return False
            GLib.idle_add(show)

        def work():
            try:
                with tx500.TX500(addr, timeout=3) as r:
                    # Dec 27: the side panel's dial was still on 7.000 after the radio went to 7.100 --
                    # the radio's own frequency is the one the tune is for
                    fa = tx500.num(r._try("FA;"))
                    hz = fa if fa and tx500.band_of(fa) else freq
                    res = r.tune(on_sample=sample)
                GLib.idle_add(lambda: (self._tuned(radio, hz, res, None), False)[1])
            except CatError as e:
                GLib.idle_add(lambda m=str(e): (self._tuned(radio, freq, None, m), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _tuned(self, radio, freq, res, err):
        self._busy = False
        self.tune_btn.set_sensitive(True)
        self.tune_btn.set_label("TUNE")
        if err:
            self.w._log(f"[tx500] {radio}: tune stopped -- {err}")
            self.w.alert("Tuner", err[0].upper() + err[1:] + ".")
            self.refresh()
            return
        if not res.get("seen", True):
            self.w._log(f"[tx500] {radio}: tune sent -- no sign of it over CAT in {res['secs']} s")
            self.w.toast("Tune sent. The MP doesn't always show its tuner over CAT -- check its screen "
                         "(a stored match is quick).")
        elif res.get("garbled"):
            self.w._log(f"[tx500] {radio}: CAT came back garbled while it tuned -- RF on the CAT/USB cable?")
            self.w.toast("Tuned. CAT was garbled while it transmitted -- likely RF on the USB cable; "
                         "a choke on it may help. SWR: read it on the radio.")
        band = tx500.band_of(freq)
        rc = self.w.cfg["radios"].get(radio)
        if rc is not None and band:
            rc.setdefault("tune_log", {})[band] = {"dots": res["swr"], "hz": freq, "at": int(time.time()),
                                                    "watts": res.get("watts")}
            import mp_field
            mp_field.record(rc, "tune", band, rc["tune_log"][band])     # under the antenna that's on
            cfgmod.save_config(self.w.cfg, changed=["radios"])
        hook = getattr(self.w, "tuned", None)
        if hook:
            hook(radio, band)                   # a held-mail for high SWR on this band can go again
        self._show_swr(res["swr"])
        rd = getattr(self.w, "rig_display", None)
        if rd is not None and hasattr(rd, "swr_live"):
            rd.swr_live(None)
        text, _l = self._swr_text(res["swr"])
        self.w._log(f"[tx500] {radio}: tuned {band or '?'} m at {(freq or 0) / 1e6:.3f} MHz -- SWR {text} "
                    f"({res['swr'] if res['swr'] is not None else 'not read'} dots), {res['secs']} s")
        self.tune_note.set_label(self._tune_note_text(freq))
        self._cal_dots = res["swr"]
        if res["swr"] and len((rc or {}).get("swr_cal") or {}) < 4:
            self.cal_entry.set_text("")
            self.cal_row.set_visible(True)            # a few readings matched to the radio's screen is plenty
        self.refresh()

    def _cal_save(self):
        try:
            v = float(self.cal_entry.get_text().strip().replace(",", "."))
        except ValueError:
            self.w.toast("Type the SWR the radio's screen showed, like 1.3")
            return
        if not 1.0 <= v <= 10 or not getattr(self, "_cal_dots", None):
            self.w.toast("An SWR from 1.0 up")
            return
        rc = self.w.cfg["radios"].get(self.radio)
        if rc is None:
            return
        rc.setdefault("swr_cal", {})[str(self._cal_dots)] = round(v, 1)
        cfgmod.save_config(self.w.cfg, changed=["radios"])
        self.cal_row.set_visible(False)
        self._show_swr(self._cal_dots)
        rd = getattr(self.w, "rig_display", None)
        if rd is not None:
            rd.render()
        self.tune_note.set_label(self._tune_note_text(self.dial.hz))
        self.w.toast(f"{self._cal_dots} dots = SWR {v:.1f} -- kept")

    # ---- the MP's bands, CTCSS

    def go_band(self, name):
        """A band button: remember where you are on this band, go where you last were on that one."""
        rc = self.w.cfg["radios"].get(self.radio)
        if rc is None:
            return
        mem = rc.setdefault("band_mem", {})
        here, mode = self.dial.hz, getattr(self, "_mode", None)
        cur = tx500.band_of(here)
        if cur and here:
            mem[cur] = {"hz": int(here), "mode": mode or tx500.band_target(cur)[1]}
        hz, md = tx500.band_target(name, mem)
        cfgmod.save_config(self.w.cfg, changed=["radios"])

        def op(r):
            r.set("MD", md)
            r.set("FA", f"{hz:011d}")
            return hz
        self.dial.set_hz(hz, force=True)
        self._send(op, lambda _hz: self._band_arrived(name))

    def _band_arrived(self, name):
        log = (self._rc().get("tune_log") or {}).get(name)
        if not log and getattr(self, "_atu_on", False):
            self.w.toast_action(f"{name} m hasn't been tuned yet", "Tune", self.tune_atu)

    def _ctcss_row(self):
        self.ct_row = Gtk.Box(spacing=8, visible=False)
        self.ct_row.append(Gtk.Label(label="CTCSS (FM)", xalign=0, hexpand=True, css_classes=["heading"]))
        self.ct_tone = Gtk.DropDown(model=Gtk.StringList.new([f"{t:.1f}" for t in tx500.CTCSS]),
                                    valign=Gtk.Align.CENTER)
        self.ct_tone.connect("notify::selected", lambda dd, _p: self._send(
            lambda r, n=dd.get_selected(): r.set("CN", f"{n:02d}")))
        self.ct_row.append(self.ct_tone)
        self.ct_sw = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.ct_sw.connect("notify::active", lambda sw, _p: self._send(lambda r, v=sw.get_active(): r.set("CT", v)))
        self.ct_row.append(self.ct_sw)
        return self.ct_row

    # ---- typing a frequency

    def _typed(self, text):
        t = text.strip().replace(",", ".")
        try:
            v = float(t)
        except ValueError:
            self.w.toast("A frequency: 7.074 (MHz), 7074 (kHz) or 7074000 (Hz)")
            return
        hz = int(round(v * 1e6)) if v < 100 else int(round(v * 1e3)) if v < 100_000 else int(round(v))
        if not tx500.HF_LOW <= hz <= tx500.HF_HIGH:
            self.w.toast("The TX-500 tunes 0.5-56 MHz")
            return
        self.enter.popdown()
        self.enter_entry.set_text("")
        self.dial.set_hz(hz, force=True)
        self.tune(hz)

    # ------------------------------------------------------------ the USB knob

    def _knob_row(self):
        row = Gtk.Box(spacing=6)
        self.knob_lbl = Gtk.Label(xalign=0, hexpand=True, wrap=True, css_classes=["caption", "dim-label"])
        row.append(self.knob_lbl)
        self.knob_btn = Gtk.Button(label="Allow…", visible=False, valign=Gtk.Align.CENTER,
                                   tooltip_text="Let OffGrid read the knob (one password box)")
        self.knob_btn.connect("clicked", lambda _b: self._knob_allow())
        row.append(self.knob_btn)
        self.knob_next = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat"], valign=Gtk.Align.CENTER,
                                    tooltip_text="Look for the knob again (or use the next one plugged in)")
        self.knob_next.connect("clicked", lambda _b: self._knob_cycle())
        row.append(self.knob_next)
        GLib.idle_add(lambda: (self._knob_sync(), False)[1])
        return row

    def _knob_pick(self):
        import knob
        want = (self.w.cfg.get("knob") or {}).get("id", "")
        return knob.find(want) or knob.find("")

    def _knob_sync(self):
        """Hold the knob while the panel is open with a radio; let it go otherwise."""
        import knob
        want = bool(self.radio) and self.split.get_show_sidebar()
        k = self._knob_pick()
        r = getattr(self, "_knob", None)
        if r is not None and (not want or not k or k["path"] != r.knob["path"]):
            r.stop()
            self._knob = r = None
        step = knob.step_label(self.dial.sel)
        self.step_lbl.set_label(f"Step {step} -- the wheel, Up/Down" + (", the knob" if r or (k and k["readable"])
                                                                         else ""))
        if not k:
            self.knob_lbl.set_label("No USB knob plugged in (a volume knob or a ShuttleXpress tunes the radio).")
            self.knob_btn.set_visible(False)
            return False
        if not k["readable"]:
            self.knob_lbl.set_label(f"{k['name']}: OffGrid isn't allowed to read it yet.")
            self.knob_btn.set_visible(True)
            return False
        self.knob_btn.set_visible(False)
        if want and r is None:
            try:
                self._knob = knob.Reader(k, lambda ev: GLib.idle_add(self._knob_event, ev),
                                         on_gone=lambda why: GLib.idle_add(self._knob_gone, why))
                self.w.cfg.setdefault("knob", {})
                if self.w.cfg["knob"].get("id") != k["id"]:
                    self.w.cfg["knob"]["id"] = k["id"]
                    cfgmod.save_config(self.w.cfg, changed=["knob"])
            except OSError as e:
                self.knob_lbl.set_label(f"{k['name']}: {e}")
                return False
        how = {"volume": "turn to tune, press for the next step", "shuttle": "jog to tune, the ring to tune "
               "fast, a button for the next step", "wheel": "turn to tune"}[k["kind"]]
        self.knob_lbl.set_label(f"Knob: {k['name']} -- {how}." + ("" if want else " (held while this panel is open)"))
        return False

    def _knob_event(self, ev):
        import knob
        if not self.radio or self.dial.hz is None or not self.controls.get_sensitive():
            return False
        if ev[0] == "turn":
            self.dial.nudge(ev[1])
        elif ev[0] in ("press", "button"):
            self.dial.set_step(knob.next_step(self.dial.sel))
            self._knob_sync()
        elif ev[0] == "shuttle":
            self._shuttle = ev[1]
            if ev[1] and not getattr(self, "_shuttle_timer", None):
                self._shuttle_timer = GLib.timeout_add(120, self._shuttle_tick)
        return False

    SHUTTLE_SPEED = [0, 1, 1, 2, 3, 5, 8, 13]

    def _shuttle_tick(self):
        p = getattr(self, "_shuttle", 0)
        if not p or not self.radio:
            self._shuttle_timer = None
            return False
        self.dial.nudge((1 if p > 0 else -1) * self.SHUTTLE_SPEED[min(7, abs(p))])
        return True

    def _knob_gone(self, why):
        self._knob = None
        self.w._log(f"[ui] tuning knob: {why}")
        self._knob_sync()
        return False

    def _knob_cycle(self):
        import knob
        ks = knob.knobs()
        cur = (self.w.cfg.get("knob") or {}).get("id", "")
        if len(ks) > 1:
            ids = [k["id"] for k in ks]
            nxt = ids[(ids.index(cur) + 1) % len(ids)] if cur in ids else ids[0]
            self.w.cfg.setdefault("knob", {})["id"] = nxt
            cfgmod.save_config(self.w.cfg, changed=["knob"])
        self._knob_sync()

    def _knob_allow(self):
        import knob
        k = self._knob_pick()
        if not k:
            return
        self.knob_btn.set_sensitive(False)

        def work():
            ok, msg = knob.install_rule(k["id"])
            GLib.idle_add(lambda: (self._knob_allowed(ok, msg), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _knob_allowed(self, ok, msg):
        self.knob_btn.set_sensitive(True)
        self.w._log(f"[ui] tuning knob: {msg}")
        if ok:
            GLib.timeout_add(1500, lambda: (self._knob_sync(), False)[1])
        self.w.toast(msg[0].upper() + msg[1:])

    # ------------------------------------------------------------ which radio

    def addr(self):
        rc = self.w.cfg["radios"].get(self.radio) or {}
        return f"127.0.0.1:{rc.get('rigctld_port', 4532)}"

    def sync(self, radio=None):
        """The picked radio changed (or its profile did): show the button only for a radio with a panel."""
        radio = radio if radio is not None else getattr(self.w, "_radio", None)
        on = has_panel(self.w.cfg, radio)
        if radio != self.radio:
            self.release()
        self.radio = radio if on else None
        self.button.set_visible(on)
        if not on:
            self._restoring = True
            self.split.set_show_sidebar(False)
            self._restoring = False
            return
        self.title.set_title(radio)
        self._build_controls(tx500.is_mp(self._rc()))
        self.button.set_tooltip_text(f"{radio} controls: tuning, " + ("bands, tuner, " if self.mp else "")
                                     + "filters, levels")
        if wanted_open(self.w.cfg) and not self.split.get_collapsed():
            self.split.set_show_sidebar(True)
        if self.split.get_show_sidebar():
            self.refresh()

    def _shown_changed(self, *_a):
        shown = self.split.get_show_sidebar()
        if not self._restoring and not self.split.get_collapsed() and self.radio:
            remember_open(self.w.cfg, shown)          # remembered from the wide layout only
        if shown:
            self.refresh()
            self._start_timer()
        else:
            self._stop_timer()
        self._knob_sync()

    def _collapsed_changed(self, *_a):
        """Going narrow closes it (it would cover the page); going wide again brings it back if it was open."""
        self._restoring = True
        try:
            if self.split.get_collapsed():
                self.split.set_show_sidebar(False)
            elif self.radio and wanted_open(self.w.cfg):
                self.split.set_show_sidebar(True)
        finally:
            self._restoring = False

    def _start_timer(self):
        if not self._timer:
            self._timer = GLib.timeout_add(POLL_MS, self._tick)

    def _stop_timer(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = None

    def _tick(self):
        if not (self.split.get_show_sidebar() and self.radio):
            self._timer = None
            return False
        if self.w.win.get_visible():
            self.refresh()
        return True

    # ------------------------------------------------------------ rigctld

    def _port(self):
        return int(self.addr().rsplit(":", 1)[1])

    def connect_radio(self):
        """Start a rigctld for the radio (HF isn't running one)."""
        if not self.radio:
            return
        self.b_connect.set_sensitive(False)
        self.off_why.set_label("Connecting…")
        radio = self.radio

        def work():
            import os
            import time
            from process_manager import ManagedProcess
            from systems_page import port_open
            rc = self.w.cfg["radios"][radio]
            dev = rc.get("device") or ""
            why = ""
            if port_open(rc["rigctld_port"]):
                pass
            elif not dev or not os.path.exists(dev):
                why = f"The {radio} isn't plugged in ({dev or 'no serial port picked'})."
            else:
                cmd = ["rigctld", "-m", str(rc["hamlib_model"]), "-r", dev, "-s", str(rc["baud"]),
                       "-t", str(rc["rigctld_port"])] + radio_devices.serial_args(rc)
                p = ManagedProcess(f"rigctld ({radio}, radio panel)", cmd)
                if not p.start():
                    why = "rigctld didn't start."
                else:
                    for _ in range(20):
                        if port_open(rc["rigctld_port"]) or not p.is_running:
                            break
                        time.sleep(0.25)
                    if port_open(rc["rigctld_port"]):
                        self._own = p
                    else:
                        p.stop()
                        why = "rigctld started but the radio isn't answering -- cable, and is it on?"
            GLib.idle_add(lambda: (self._connected(why), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _connected(self, why):
        self.b_connect.set_sensitive(True)
        if why:
            self._offline(why)
        else:
            self.refresh()

    def release(self, radio=None):
        """Give the radio back: something else is about to start its rigctld (HF), or
        the panel's radio changed. Called from the process manager before it starts one."""
        if self._own and (radio is None or radio == self.radio):
            p, self._own = self._own, None
            p.stop()

    def stop(self):
        self._stop_timer()
        self.release()
        r = getattr(self, "_knob", None)
        if r is not None:
            r.stop()
            self._knob = None

    # ------------------------------------------------------------ reading

    def refresh(self):
        if not self.radio or self._busy:
            return
        from systems_page import port_open
        if not port_open(self._port()):
            self._offline(f"Not connected -- HF isn't running the {self.radio}'s rigctld.")
            return
        self._busy = True
        addr, mp = self.addr(), self.mp

        def work():
            try:
                with tx500.TX500(addr, timeout=2) as r:
                    s = r.status()
                    if mp:
                        s["atu"] = r.tuner()
                        s["ctcss"] = r.ctcss() if s.get("mode") == "FM" else None
                GLib.idle_add(lambda: (self._show(s), False)[1])
            except CatError as e:
                GLib.idle_add(lambda m=str(e): (self._offline(m), False)[1])
            finally:
                self._busy = False
        threading.Thread(target=work, daemon=True).start()

    def _offline(self, why):
        self.dial.set_hz(None, force=True)
        self.rxtx.set_label("")
        self.now.set_label("")
        self.off_why.set_label(why)
        self.b_connect.set_visible("Not connected" in why or "plugged in" in why or "answering" in why)
        self.offline.set_visible(True)
        self.controls.set_sensitive(False)

    def _show(self, s):
        name, ok = s["id"]
        if not ok:
            self._offline(name)
            return
        self.offline.set_visible(False)
        self.controls.set_sensitive(not s.get("tx"))          # no changes while it transmits
        self.dial.set_hz(s.get("freq"))
        if s.get("freq"):                                     # the Radio page's own dial too
            self.w.freq_readout.set_hz(s["freq"])
        if getattr(self.w, "rig_display", None) is not None:
            self.w.rig_display.from_panel(s)
        out = s.get("out")
        self.rxtx.set_label(("TX" + (f" {out}%" if out is not None else "")) if s.get("tx") else "RX")
        self.rxtx.set_tooltip_text("Measured output, % of full power" if s.get("tx") else None)
        self.bands.set_visible(name != tx500.MODELS["505"] and not self.mp)
        is_mp = name == tx500.MODELS["505"]
        if is_mp != bool(self.mp):
            self.now.set_label(f"The radio says it's a {name}, but this profile is set up as a "
                               f"{'TX-500MP' if self.mp else 'TX-500'} -- change it in Systems > Radio profiles "
                               "(Lab599 model).")
        (self.rxtx.add_css_class if s.get("tx") else self.rxtx.remove_css_class)("error")
        bat = s.get("volts")
        if is_mp == bool(self.mp):
            self.now.set_label(tx500.summary(s) + (" -- battery low" if bat and bat < tx500.LOW_VOLTS else ""))
        self._mode = tx500.MODE_CODE.get(s.get("mode") or "")
        # Dec 21: AGC is kept per mode, and DIG's can't be changed over CAT (tested on the TX-500: GT003 in
        # DIG reads back 010; in USB it takes) -- say so instead of a slider that does nothing
        if "agc" in getattr(self, "sl", {}):
            dig = (s.get("mode") or "") == "DIG"
            self.sl["agc"].set_sensitive(not dig)
            self.sl["agc"].set_tooltip_text(tx500.AGC_DIG_NOTE if dig else None)
            if dig and s.get("agc") is not None:
                self.sl_val["agc"].set_label(f"{s['agc']} · fixed in DIG")
        if self.mp:
            cur = tx500.band_of(s.get("freq"))
            for b, btn in self.band_btns.items():
                (btn.add_css_class if b == cur else btn.remove_css_class)("suggested-action")
            atu = s.get("atu")
            self._atu_on = bool(atu and atu["on"])
            self.atu_state.set_label("in" if self._atu_on else "bypass" if atu else "no answer")
            self.tune_btn.set_sensitive(bool(atu) and not s.get("tx"))
            if not self.tune_btn.get_label().startswith("TUNING"):
                self.tune_note.set_label(self._tune_note_text(s.get("freq")))
                log = (self._rc().get("tune_log") or {}).get(cur or "")
                self._show_swr(log.get("dots") if log else None)
            ct = s.get("ctcss")
            self.ct_row.set_visible(ct is not None)
        self.title.set_subtitle("" if name == self.radio else name)
        self._quiet = True
        try:
            for key, b in self.tg.items():
                b.set_visible(s.get(key) is not None)
                if s.get(key) is not None:
                    b.set_active(bool(s[key]))
            code = tx500.MODE_CODE.get(s.get("mode") or "")
            if code in self.md:
                self.md[code].set_active(True)
            else:                                     # CW-R or unknown: none lit
                for b in self.md.values():
                    if b.get_active():
                        b.set_active(False)
            f = s.get("filter")
            if f is not None and f < len(self.fil):
                self.fil[f].set_active(True)
            if self.mp:
                atu = s.get("atu")
                if atu:
                    self.atu_sw.set_active(atu["on"])
                ct = s.get("ctcss")
                if ct:
                    self.ct_sw.set_active(ct[0])
                    if ct[1] in tx500.CTCSS:
                        self.ct_tone.set_selected(tx500.CTCSS.index(ct[1]))
            for key, sc in self.sl.items():
                self.sl_row[key].set_visible(s.get(key) is not None)
                if s.get(key) is not None and key not in self._pending:
                    sc.set_value(s[key])
                    self.sl_val[key].set_label(self._fmt(key, s[key]))
        finally:
            self._quiet = False

    @staticmethod
    def _fmt(key, v):
        return f"{int(v)}%" if key == "power" else str(int(v))

    # ------------------------------------------------------------ changing

    def _send(self, op, then=None):
        if self._quiet or not self.radio:
            return
        addr = self.addr()

        def work():
            try:
                with tx500.TX500(addr, timeout=3) as r:
                    res = op(r)
                GLib.idle_add(lambda: ((then(res) if then else None), self.refresh(), False)[2])
            except CatError as e:
                GLib.idle_add(lambda m=str(e): (self.w.toast(m), self.w._log(f"[radio] {self.radio}: {m}"),
                                                self.refresh(), False)[3])
        threading.Thread(target=work, daemon=True).start()

    def _slid(self, key, v):
        self.sl_val[key].set_label(self._fmt(key, v))
        if self._quiet:
            return
        tid = self._pending.pop(key, None)
        if tid:
            GLib.source_remove(tid)

        def fire():
            self._pending.pop(key, None)
            v = self.sl[key].get_value()
            self._send(lambda r: r.set_level(key, v))
            return False
        self._pending[key] = GLib.timeout_add(500, fire)

    def tune(self, hz):
        """The dial moved: the radio's VFO A to there (FA, 11 digits)."""
        self._send(lambda r: r.set("FA", f"{int(hz):011d}"))

    def set_clock(self):
        rc = self.w.cfg["radios"].get(self.radio) or {}
        when = dt.datetime.now(dt.timezone.utc) if rc.get("clock_utc", True) else dt.datetime.now()
        self._send(lambda r: r.set_clock(when), lambda t: self.w.toast(f"Radio clock set to {t}"))

    def open_full(self):
        if not self.radio:
            return None
        import tx500_gtk
        self._full = tx500_gtk.open_window(self.w, self.radio)
        return self._full

    def save_vfo(self):
        """The full page asks what it's for and picks the free channel."""
        t = self.open_full()
        if t:
            GLib.timeout_add(1200, lambda: (t.vfo_ask(), False)[1])
