"""
The Console theme's VHF screen (the VHF tab on the Radios page) -- see
vhf_state.py. Same bezel and screen as the HF rig display; buttons beside
it: BEACON NOW, SEND MSG, RECONNECT, TNC. CONFIRM on the screen records that
you've checked the radio is on the APRS frequency (the TNC can't read it).
"""

import time

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

import config as cfgmod  # noqa: E402
import vhf_state  # noqa: E402
from rig_display_gtk import _apply_fit, press_tag, set_look, tag  # noqa: E402

REFRESH_S = 2


class VhfDisplay:
    def __init__(self, w):
        self.w = w
        screen = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True, css_classes=["rig-screen"])

        r1 = Gtk.Box(spacing=8)
        self.t_rx, self.t_tx = tag("RX", "ghost"), tag("TX", "ghost")
        r1.append(self.t_rx)
        r1.append(self.t_tx)
        self.tagbox = Gtk.Box(spacing=8)
        r1.append(self.tagbox)
        r1.append(Gtk.Box(hexpand=True))
        r1.append(Gtk.Label(label="VHF · 2M", css_classes=["rig-band"]))
        screen.append(r1)

        mrow = Gtk.Box(spacing=12)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        scale = Gtk.Box(homogeneous=True, spacing=3)
        marks = {0: "0", 4: "5", 9: "10", 14: "15", 19: "20", 24: "25"}     # short enough for the tablet
        for i in range(vhf_state.SEGS):
            scale.append(Gtk.Label(label=marks.get(i, ""), xalign=0.5, css_classes=["rig-scale"],
                                   ellipsize=Pango.EllipsizeMode.END))
        col.append(scale)
        segs = Gtk.Box(spacing=3, homogeneous=True, css_classes=["rig-segs"])
        self.segs = []
        for _ in range(vhf_state.SEGS):
            b = Gtk.Box(css_classes=["rig-seg"])
            segs.append(b)
            self.segs.append(b)
        col.append(segs)
        col.append(Gtk.Label(label="PACKETS HEARD · LAST 10 MIN", xalign=0, css_classes=["rig-info"]))
        mrow.append(col)
        self.count = Gtk.Label(label="0", valign=Gtk.Align.CENTER, css_classes=["rig-sval"])
        mrow.append(self.count)
        screen.append(mrow)

        r3 = Gtk.Box(spacing=10)
        self.ch_word = Gtk.Label(label="CH APRS", css_classes=["rig-word"])
        r3.append(self.ch_word)
        r3.append(tag("FM", "plain"))
        self.t_beacon = tag()
        # tap the beacon readout: how often positions go out, and grid square only, right here
        bb = Gtk.Button(css_classes=["flat", "vhf-beacon-btn"], tooltip_text="Position reports")
        bb.set_child(self.t_beacon)
        bb.connect("clicked", lambda b: self._beacon_menu(b))
        r3.append(bb)
        # a UV-PRO: its power (tap: L > M > H), battery, GPS, its own location sharing (tap)
        rt = Gtk.Box(spacing=8, visible=False)
        self.r_pwr = press_tag("PWR -", "plain", lambda: w.uvpro_power_step(), "Power (the VFO): tap for L, M, H")
        self.r_bat = tag("BAT", "dim")
        self.r_gps = tag("GPS", "ghost")
        self.r_loc = press_tag("LOC OFF", "dim", lambda: w.uvpro_loc_toggle(), "The radio's own location sharing")
        self.r_dual = tag("DUAL!", "lit-red")
        for x in (self.r_pwr, self.r_bat, self.r_gps, self.r_loc, self.r_dual):
            rt.append(x)
        self.radio_tags = rt
        r3.append(Gtk.Box(hexpand=True))
        r3.append(rt)
        screen.append(r3)

        r4 = Gtk.Box(spacing=12)
        self.r4 = r4
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.END)
        self.line1 = Gtk.Label(xalign=0, css_classes=["rig-info"])
        self.line2 = Gtk.Label(xalign=0, css_classes=["rig-info", "hi"])
        info.append(self.line1)
        info.append(self.line2)
        r4.append(info)
        r4.append(Gtk.Box(hexpand=True))
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.END)
        rem = Gtk.Box(spacing=8, halign=Gtk.Align.END, css_classes=["vhf-reminder"])
        self.reminder = Gtk.Label(css_classes=["vhf-reminder-text"], wrap=True, max_width_chars=40, xalign=0)
        rem.append(self.reminder)
        self.b_confirm = Gtk.Button(label="CONFIRM", css_classes=["vhf-confirm"],
                                    tooltip_text="I've checked: the radio is on the APRS frequency")
        self._action = "confirm"
        self.b_confirm.connect("clicked", lambda _b: self._act())
        rem.append(self.b_confirm)
        self.rem_box = rem
        right.append(rem)
        fb = Gtk.Box(spacing=8, halign=Gtk.Align.END,
                     tooltip_text="Set on the radio -- the TNC can't read or change it. "
                                  "The APRS frequency itself is in Systems > APRS.")
        self.freq = Gtk.Label(css_classes=["vhf-freq"])
        fb.append(self.freq)
        fb.append(Gtk.Label(label="MHz", valign=Gtk.Align.END, css_classes=["vhf-mhz"]))
        right.append(fb)
        r4.append(right)
        screen.append(r4)

        self.bottom = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8, row_spacing=6,
                                  max_children_per_line=12)
        screen.append(self.bottom)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["rig-side"])
        self.side = side
        self._captions = [Gtk.Label(label="- APRS -", css_classes=["rig-caption"]),
                          Gtk.Separator(css_classes=["rig-sep"]),
                          Gtk.Label(label="- TNC -", css_classes=["rig-caption"])]
        side.append(self._captions[0])
        side.append(self._hw("BEACON NOW", lambda: w.aprs_position_now()))
        side.append(self._hw("SEND MSG", lambda: w.open_aprs()))
        side.append(self._captions[1])
        side.append(self._captions[2])
        side.append(self._hw("RECONNECT", lambda: w.reconnect_anytone()))
        side.append(self._hw("TNC", lambda: w.open_tncs()))

        self.box = Gtk.Box(spacing=10, css_classes=["rig-bezel"])
        self._w = w
        self.box.append(screen)
        self.box.append(side)
        self.render()
        GLib.timeout_add_seconds(REFRESH_S, self._tick)

    def _render_radio(self):
        """The UV-PRO's own readings, when OffGrid has one."""
        w = self.w
        s = getattr(w, "uvpro_state", None) or {}
        up = getattr(w, "uvpro", None) is not None
        self.radio_tags.set_visible(up)
        if not up:
            return
        if s.get("rx"):
            set_look(self.t_rx, "rx")
        if s.get("tx"):
            set_look(self.t_tx, "tx")
        pw = s.get("power")
        self.r_pwr.set_label(f"PWR {pw}" if pw else "PWR -")
        self.r_pwr.set_sensitive(bool(s.get("vfo")))
        set_look(self.r_pwr, "plain" if s.get("vfo") else "dim")
        pct = s.get("batt_pct")
        self.r_bat.set_label(f"BAT {pct}%" if pct is not None else "BAT")
        set_look(self.r_bat, "dim" if pct is None else "lit-red" if pct <= 15 else "lit-amber" if pct <= 35
                 else "lit-green")
        v = s.get("batt_v")
        self.r_bat.set_tooltip_text(f"{v:.2f} V" if v else None)
        set_look(self.r_gps, "lit-green" if s.get("gps") else "ghost")
        on = s.get("loc_on")
        self.r_loc.set_visible(on is not None)
        held = bool(w.cfg.get("uvpro_loc_hold"))
        self.r_loc.set_label("LOC ON" if on else "LOC HELD" if held else "LOC OFF")
        set_look(self.r_loc, "lit-amber" if on else "dim")
        self.r_dual.set_visible(bool(s.get("dual") or s.get("scan")))
        self.r_dual.set_label("DUAL!" if s.get("dual") else "SCAN!")

    def _hw(self, label, cb):
        b = Gtk.Button(label=label, css_classes=["rig-hw"])
        b.connect("clicked", lambda _b: cb())
        return b

    def set_fit(self, mode):
        _apply_fit(self.box, self.side, self._captions, None, mode, stack_rows=(self.r4,))

    def confirm(self):
        a = self.w.cfg.setdefault("aprs", {})
        a["freq_checked_at"] = int(time.time())
        cfgmod.save_config(self.w.cfg, changed=["aprs"])
        self.render()

    def _tick(self):
        if getattr(self.w, "_console", False) and self.box.get_mapped():
            self.render()
        return True

    def snapshot(self):
        w = self.w
        a = w.cfg.get("aprs") or {}
        pc = a.get("position") or {}
        st = getattr(w, "aprs_stats", None) or {}
        store = getattr(w, "aprs_store", None)
        queued = 0
        if store is not None:
            queued = sum(1 for it in store.m.get("items", []) if it.get("dir") == "out"
                         and it.get("state") in ("sending", "digipeated"))
        g = getattr(getattr(w, "systems", None), "gps", None) or {}
        t = getattr(w, "anytone", None)
        return {"state": w._vhf_state() if hasattr(w, "_vhf_state") else "off",
                "wanted": getattr(w, "_aprs_wanted", False),
                "tnc": getattr(t, "name", "") if t else "", "call": w.aprs_call() if hasattr(w, "aprs_call") else "",
                "path": a.get("path"),
                "freq_mhz": w.vhf_target_freq() if hasattr(w, "vhf_target_freq") else (a.get("freq_mhz") or 144.39),
                "target": w.vhf_target_name() if hasattr(w, "vhf_target_name") else "APRS",
                "log": st.get("log") or [], "pos_mode": pc.get("mode"), "every_min": pc.get("every_min"),
                "grid_only": bool(pc.get("grid_only")),
                "pos_at": getattr(w, "_aprs_pos_at", 0),
                "igate": bool(getattr(w, "igate", None)),
                "gps": g.get("fix", 0) >= 2, "queued": queued,
                "checked_at": a.get("freq_checked_at"), "started_at": getattr(w, "_aprs_up_at", None),
                "rig_hz": (getattr(w, "_rig_vhf", None) or (None, None))[0],
                "rig_at": (getattr(w, "_rig_vhf", None) or (None, None))[1],
                "can_tune": getattr(w, "uvpro", None) is not None,
                "uv_net": getattr(w, "_uv_net", None),
                "editing": bool(getattr(w, "_uv_editing", False)),
                "linked": ((w._vhf_state() in ("aprs", "mesh") or (getattr(w, "_uv_net", None) or {}).get("kept"))
                           and bool(t) and t.is_bound())
                if hasattr(w, "_vhf_state") and t is not None and hasattr(t, "is_bound") else False,
                "linking": bool(getattr(w, "_uv_brief", False) or getattr(w, "_vhf_busy", None)),
                "now": time.time()}

    def _act(self):
        if self._action == "tune":
            self.w.uvpro_tune()
        elif str(self._action).startswith("back_"):
            self.w.uv_net_back()                      # the UV-PRO back from a net to APRS / MESH
        elif self._action == "letgo":
            self.w.uv_net_letgo()                     # a net's own link: let go of the radio
        else:
            self.confirm()

    def render(self):
        m = vhf_state.model(self.snapshot())
        set_look(self.t_rx, m["rx"])
        set_look(self.t_tx, m["tx"])
        self._render_radio()
        self.ch_word.set_label(f"CH {m.get('channel') or 'APRS'}")
        child = self.tagbox.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.tagbox.remove(child)
            child = nxt
        for t in m["tags"]:
            self.tagbox.append(tag(t["label"], t["look"]))
        for i, seg in enumerate(self.segs):
            (seg.add_css_class if i < m["lit"] else seg.remove_css_class)("on")
        self.count.set_label(str(m["packets"]) if m["on"] else "-")
        self.t_beacon.set_label(m["beacon"]["label"])
        set_look(self.t_beacon, m["beacon"]["look"])
        self.line1.set_label(m["line1"] or ("APRS RECONNECTING…" if m["wanted"] else
                                            {"mesh": "TNC IN USE FOR RETICULUM (MESH)"}.get(m["state"], "")))
        self.line1.set_visible(bool(self.line1.get_label()))       # VHF off: the tag says it once (Dec 18)
        self.line2.set_label(m["line2"])
        self.line2.set_visible(bool(m["line2"]))
        self.reminder.set_label(m["reminder"]["text"])
        self.rem_box.set_visible(bool(m["reminder"]["text"]))
        act = m["reminder"].get("action", "confirm")
        self._action = act
        self.b_confirm.set_visible(act is not None)
        if act:
            back = act[5:].upper() if act.startswith("back_") else None
            self.b_confirm.set_label(f"BACK TO {back}" if back else "LET GO" if act == "letgo" else act.upper())
            self.b_confirm.set_tooltip_text(f"Stop listening to the net and put the radio back on {back}" if back else
                                            "Close the link: the radio stays on the net, free for the phone app"
                                            if act == "letgo" else
                                            f"Put the radio's VFO on the {m.get('channel') or 'APRS'} frequency"
                                            if act == "tune" else
                                            "I've checked: the radio is on the APRS frequency")
        for c in ("warn", "note"):
            self.rem_box.remove_css_class(c)
        self.rem_box.add_css_class(m["reminder"]["look"])
        self.freq.set_label(f"{m['freq_hz'] / 1e6:.3f}")
        self.bottom.remove_all()
        for b in m["bottom"]:
            self.bottom.append(tag(b["label"], b["look"]))
        strip = getattr(self.w, "msg_strip", None)
        if strip is not None and strip.band == "vhf" and strip.box.get_mapped():
            strip.render()                       # APRS chat's strip shows this screen
        return m


BEACON_MODES = [("off", 0, "OFF"), ("manual", 0, "BY HAND"), ("auto", 10, "EVERY 10 MIN"),
                ("auto", 30, "EVERY 30 MIN"), ("auto", 60, "EVERY HOUR")]


def _beacon_menu(self, anchor):
    """The same choices as Systems > APRS > Position reports, plus Grid square only."""
    w = self._w
    pc = w.cfg.setdefault("aprs", {}).setdefault("position", {})
    pop = Gtk.Popover(has_arrow=True)
    pop.set_parent(anchor)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=4, margin_bottom=4)
    box.append(Gtk.Label(label="POSITION REPORTS", xalign=0, css_classes=["rs-section"]))
    cur_m, cur_n = pc.get("mode", "off"), int(pc.get("every_min") or 30)

    def pick(m, n, label):
        pop.popdown()
        pc["mode"] = m
        if n:
            pc["every_min"] = n
        _saved(w, f"position {label.lower()}")
    for m, n, label in BEACON_MODES:
        on = m == cur_m and (m != "auto" or n == cur_n)
        b = Gtk.Button(label=label, css_classes=["flat"] + (["current"] if on else []))
        b.connect("clicked", lambda _b, m=m, n=n, label=label: pick(m, n, label))
        box.append(b)
    box.append(Gtk.Separator())
    g = Gtk.CheckButton(label="Grid square only", active=bool(pc.get("grid_only")))

    def grid(c):
        pc["grid_only"] = c.get_active()
        _saved(w, "grid only" if c.get_active() else "exact position")
    g.connect("toggled", grid)
    box.append(g)
    pop.set_child(box)
    pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
    pop.popup()


def _saved(w, what):
    sp = getattr(w, "systems", None)
    if sp is not None and hasattr(sp, "_aprs_saved"):
        sp._aprs_saved(what)
    else:
        import config as cfgmod
        cfgmod.save_config(w.cfg, changed=["aprs"])
    w.toast(f"APRS: {what}")
    vd = getattr(w, "vhf_display", None)
    if vd is not None and hasattr(vd, "render"):
        try:
            vd.render()
        except Exception:      # noqa: BLE001
            pass


VhfDisplay._beacon_menu = _beacon_menu
