"""
Systems > Radio info (Dec 26): what OffGrid has learned about a radio, out of
the radio screen -- per band the last tune and the last transmission's worst
SWR and power, and the tables matching the TX-500MP's meter readings to its
own screen (cal_gtk.py). Rebuilt each time it's opened.
"""
import datetime as dt

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

import cal_gtk
import config as cfgmod
import mp_field
import tx500


def _when(t):
    return dt.datetime.fromtimestamp(t).strftime("%b %d %H:%M") if t else ""


def bands(rc):
    """[(band, tune log or None, last transmit or None)], in band order."""
    tl, tx = rc.get("tune_log") or {}, rc.get("tx_swr") or {}
    keys = set(tl) | set(tx)

    def order(b):
        try:
            return -float(b)
        except ValueError:
            return 0
    return [(b, tl.get(b), tx.get(b)) for b in sorted(keys, key=order)]


def band_text(rc, tune, tx):
    cal, pcal = rc.get("swr_cal"), rc.get("pwr_cal")
    out = []
    if tune:
        s = (f"SWR {tx500.swr_text(tune.get('dots'), cal)[0]}" if tune.get("dots") is not None
             else "SWR on the radio's screen")
        out.append(f"Tuned {tune['hz'] / 1e6:.3f} MHz, {_when(tune.get('at'))} · {s}")
    if tx:
        w = tx.get("watts")
        out.append(f"Last transmit {tx['hz'] / 1e6:.3f} MHz, {_when(tx.get('at'))} · worst SWR "
                   f"{tx500.swr_text(tx.get('dots'), cal)[0]} ({tx.get('dots')}/30)" + (f" · {w:g} W" if w else ""))
    return "\n".join(out)


class RadioInfo:
    def __init__(self, sp, page):
        self.sp, self.w, self.page = sp, sp.w, page
        self.groups = []
        self.radio = None

    def fill(self):
        for g in self.groups:
            self.page.remove(g)
        self.groups = []
        radios = list(self.w.cfg.get("radios") or {})
        if not radios:
            g = Adw.PreferencesGroup(title="Radio info", description="No radios set up yet (Systems > Radios).")
            self._add(g)
            return
        if self.radio not in radios:
            cur = getattr(self.w, "_radio", None)
            mps = [r for r in radios if tx500.is_mp(self.w.cfg["radios"][r])]
            self.radio = cur if cur in radios else (mps[0] if mps else radios[0])
        rc = self.w.cfg["radios"][self.radio]

        top = Adw.PreferencesGroup(title="Radio info",
                                   description="What OffGrid has learned about each radio: tunes, SWR and "
                                               "power on transmit, and the readings matched to its screen.")
        pick = Adw.ComboRow(title="Radio", model=Gtk.StringList.new(radios), selected=radios.index(self.radio))
        pick.connect("notify::selected", lambda r, _p: self._pick(radios[r.get_selected()]))
        top.add(pick)
        self._add(top)

        if not tx500.is_mp(rc):
            g = Adw.PreferencesGroup(description="SWR and power are read on a TX-500MP (its Lab599 model in "
                                                 "Systems > Radios). Nothing to show for this one yet.")
            self._add(g)
            return

        self._antennas(rc)
        self._field(rc)

        g = Adw.PreferencesGroup(title="By band",
                                 description="The latest, whichever antenna was on. Per antenna: below.")
        rows = bands(rc)
        if not rows:
            g.set_description("Nothing yet: TUNE, or transmit with Mercury, and it shows up here.")
        for band, tune, tx in rows:
            r = Adw.ActionRow(title=f"{band} m", subtitle=band_text(rc, tune, tx), subtitle_lines=3)
            b = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                           tooltip_text=f"Forget {band} m")
            b.connect("clicked", lambda _b, bd=band: self._forget_band(bd))
            r.add_suffix(b)
            g.add(r)
        self._add(g)

        self._per_antenna(rc)
        self._memories(rc)
        self._table("SWR on the screen", "swr_cal",
                    "The MP's SWR meter over CAT is 0-30. With nothing here OffGrid uses Lab599's own line "
                    "(reading / 2.92 + 1); readings matched to the SWR its screen showed take over. 0 is "
                    "always 1.0. OffGrid asks after a transmission when it sees a new steady reading.", "Meter (0-30)", "SWR", 0, 30, 1.0, 10.0, lambda d, v: f"{d}/30 → SWR {v:g}")
        self._table("Power on the screen", "pwr_cal",
                    "The MP's power over CAT (SM0) matched to the watts its screen showed. With none, OffGrid "
                    "uses Lab599's scale (half a watt a count, 12 W at most).", "Reading", "Watts", 1, 255, 0.0, 200.0,
                    lambda d, v: f"{d} → {v:g} W")

    # ------------------------------------------------------------ antennas

    def _antennas(self, rc):
        g = Adw.PreferencesGroup(title="Antennas",
                                 description="Name the ones you use; pick which is on from the ANT tag on the "
                                             "radio screen. Tunes and SWR on transmit are kept per antenna.")
        cur = mp_field.antenna(rc)
        for a in mp_field.antennas(rc):
            r = Adw.ActionRow(title=a, subtitle="on now" if a == cur else "")
            if a != cur:
                on = Gtk.Button(label="Put on", valign=Gtk.Align.CENTER, css_classes=["flat"])
                on.connect("clicked", lambda _b, a=a: self._ant_on(a))
                r.add_suffix(on)
            ren = Gtk.Button(icon_name="document-edit-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                             tooltip_text="Rename")
            ren.connect("clicked", lambda _b, a=a: self._ant_rename(a))
            r.add_suffix(ren)
            rm = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                            tooltip_text="Remove (and its readings)")
            rm.connect("clicked", lambda _b, a=a: self._ant_remove(a))
            r.add_suffix(rm)
            g.add(r)
        add = Adw.ActionRow(title="Add an antenna")
        e = Gtk.Entry(placeholder_text="EFHW, whip, dipole…", valign=Gtk.Align.CENTER, width_chars=16)
        b = Gtk.Button(label="Add", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda _b: self._ant_add(e.get_text()))
        e.connect("activate", lambda _e: self._ant_add(e.get_text()))
        add.add_suffix(e)
        add.add_suffix(b)
        g.add(add)
        self._add(g)

    def _ant_add(self, name):
        rc = self.w.cfg["radios"][self.radio]
        got = mp_field.add_antenna(rc, name)
        if not got:
            self.w.toast("A new name, please")
            return
        self._save(f"antenna {got} added")

    def _ant_on(self, name):
        rd = getattr(self.w, "rig_display", None)
        if rd is not None and self.radio == self.w._radio:
            rd._set_antenna(name)
            self.fill()
            return
        self.w.cfg["radios"][self.radio]["antenna"] = name
        self._save(f"antenna {name} on")

    def _ant_rename(self, old):
        e = Gtk.Entry(text=old)

        def done(rid):
            if rid == "ok":
                rc = self.w.cfg["radios"][self.radio]
                if mp_field.rename_antenna(rc, old, e.get_text()):
                    self._save(f"antenna {old} renamed {e.get_text().strip()}")
                else:
                    self.w.toast("That name is empty or taken")
        self.w.ask(f"Rename {old}", "", done, [("cancel", "Cancel", None), ("ok", "Rename", "suggested")],
                   default="ok", extra=e)

    def _ant_remove(self, name):
        def go():
            mp_field.remove_antenna(self.w.cfg["radios"][self.radio], name)
            self._save(f"antenna {name} removed")
        self.w.confirm(f"Remove {name}?", "Its tunes and SWR readings go with it.", go, yes="Remove",
                       destructive=True)

    def _per_antenna(self, rc):
        ants = mp_field.antennas(rc)
        if len(ants) < 1:
            return
        g = Adw.PreferencesGroup(title="Per antenna")
        any_ = False
        for a in ants:
            rec = (rc.get("by_antenna") or {}).get(a) or {}
            if not rec:
                continue
            any_ = True
            ex = Adw.ExpanderRow(title=a, subtitle=", ".join(f"{b} m" for b, _x in sorted(
                rec.items(), key=lambda kv: -float(kv[0]) if kv[0].replace(".", "").isdigit() else 0)))
            for band, x in sorted(rec.items(), key=lambda kv: -float(kv[0]) if kv[0].replace(".", "").isdigit() else 0):
                ex.add_row(Adw.ActionRow(title=f"{band} m", subtitle=band_text(rc, x.get("tune"), x.get("tx")),
                                         subtitle_lines=3))
            g.add(ex)
        if not any_:
            g.set_description("Nothing yet: TUNE or transmit with an antenna named, and it shows up here.")
        self._add(g)

    # ------------------------------------------------------------ battery, clock

    def _field(self, rc):
        g = Adw.PreferencesGroup(title="In the field")
        low = Adw.SpinRow.new_with_range(9.0, 14.0, 0.1)
        low.set_title("Battery warning under")
        low.set_subtitle("Volts at rest -- the charge. Read every 30 s while HF runs")
        low.set_digits(1)
        low.set_value(mp_field.low_volts(rc))
        _wide(low, 4)                                    # "11.0" whole on the tablet
        low.connect("notify::value", lambda r, _p: self._set_volts("low_volts", round(r.get_value(), 1)))
        g.add(low)
        cut = Adw.SpinRow.new_with_range(9.0, 13.0, 0.1)
        cut.set_title("While transmitting, warn under")
        cut.set_subtitle("Volts. A battery sags while keyed (12.2 V at rest read 11.4 V at 7 W) -- this is "
                         "where the radio may drop out")
        cut.set_digits(1)
        cut.set_value(mp_field.cut_volts(rc))
        _wide(cut, 4)
        cut.connect("notify::value", lambda r, _p: self._set_volts("cut_volts", round(r.get_value(), 1)))
        g.add(cut)
        clk = Adw.SwitchRow(title="Set the radio's clock when HF starts",
                            subtitle="From this computer's clock (GPS-synced when it has a fix); UTC unless set "
                                     "otherwise in the side panel",
                            active=bool(rc.get("clock_auto", True)))
        clk.connect("notify::active", lambda r, _p: self._set_key("clock_auto", r.get_active()))
        g.add(clk)
        hold = Adw.SwitchRow(title="Hold mail on high SWR",
                             subtitle="A transmission that reads bad SWR holds automatic mail until you TUNE, put "
                                      "on another antenna, or press Resume",
                             active=rc.get("swr_hold", True) is not False)
        hold.connect("notify::active", lambda r, _p: self._set_key("swr_hold", r.get_active()))
        g.add(hold)
        self._add(g)

    def _set_volts(self, key, v):
        rc = self.w.cfg["radios"][self.radio]
        if rc.get(key) == v:
            return
        rc[key] = v
        cfgmod.save_config(self.w.cfg, changed=["radios"])

    def _set_key(self, key, v):
        rc = self.w.cfg["radios"][self.radio]
        rc[key] = bool(v)
        cfgmod.save_config(self.w.cfg, changed=["radios"])
        self.w._log(f"[radio] {self.radio}: {key} {'on' if v else 'off'}")

    # ------------------------------------------------------------ memories

    def _memories(self, rc):
        g = Adw.PreferencesGroup(title="Plan frequencies into memories",
                                 description="The HF nets of the plans that are on, written into the radio's "
                                             "memory channels from the number below up -- so they're on the radio "
                                             "without this computer. Channels there are overwritten.")
        start = Adw.SpinRow.new_with_range(0, 99, 1)
        start.set_title("From channel")
        start.set_value(int(rc.get("plan_mem_start", 90)))
        g.add(start)
        go = Adw.ActionRow(title="Write them", subtitle="Needs the radio reachable: HF on, or its side panel open")
        b = Gtk.Button(label="Write…", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda _b: self._write_mems(int(start.get_value())))
        go.add_suffix(b)
        g.add(go)
        self._add(g)

    def _plans(self):
        try:
            import comm_plans
            return comm_plans.load_all()
        except Exception:                 # noqa: BLE001
            return getattr(self.w, "_plans", []) or []

    def _write_mems(self, start):
        rc = self.w.cfg["radios"][self.radio]
        rc["plan_mem_start"] = start
        chans = mp_field.plan_channels(self._plans(), start=start, limit=100 - start)
        if not chans:
            self.w.toast("No HF nets with a frequency in the plans that are on")
            return
        listing = "\n".join(f"{ch:02d}  {hz / 1e6:.4f} MHz {tx500.MODES.get(code, '?')}  {name}"
                            for ch, hz, code, name in chans)
        self.w.confirm(f"Write {len(chans)} channel{'s' * (len(chans) != 1)}?", listing,
                       lambda: self._write_now(chans), yes="Write")

    def _write_now(self, chans):
        import threading
        from gi.repository import GLib
        rc = self.w.cfg["radios"][self.radio]
        addr = f"127.0.0.1:{rc.get('rigctld_port', 4532)}"
        radio = self.radio

        def work():
            done, err = 0, None
            try:
                with tx500.TX500(addr, timeout=3) as r:
                    for ch, hz, code, _name in chans:
                        r.write_channel(ch, hz, code)
                        done += 1
            except Exception as e:        # noqa: BLE001
                err = str(e)
            GLib.idle_add(lambda: (self._written(radio, chans, done, err), False)[1])
        threading.Thread(target=work, daemon=True).start()
        self.w.toast(f"Writing {len(chans)} channels…")

    def _written(self, radio, chans, done, err):
        cfgmod.save_config(self.w.cfg, changed=["radios"])
        self.w._log(f"[radio] {radio}: wrote {done} of {len(chans)} plan channels"
                    + (f" -- stopped: {err}" if err else ""))
        if err:
            self.w.alert("Not all written", f"{done} of {len(chans)} written. {err}\n\nIs the radio reachable? "
                                            "Start HF, or open its side panel, and try again.")
        else:
            self.w.toast(f"{done} plan channels written to the {radio}")

    def _add(self, g):
        self.page.add(g)
        self.groups.append(g)

    def _pick(self, radio):
        if radio != self.radio:
            self.radio = radio
            self.fill()

    def _save(self, note):
        cfgmod.save_config(self.w.cfg, changed=["radios"])
        self.w._log(f"[radio] {self.radio}: {note}")
        rd = getattr(self.w, "rig_display", None)
        if rd is not None:
            rd.render()
        self.fill()

    def _forget_band(self, band):
        rc = self.w.cfg["radios"][self.radio]
        for k in ("tune_log", "tx_swr"):
            (rc.get(k) or {}).pop(band, None)
        self._save(f"forgot the {band} m log")

    def _table(self, title, key, desc, a_lab, b_lab, a_lo, a_hi, b_lo, b_hi, fmt):
        rc = self.w.cfg["radios"][self.radio]
        g = Adw.PreferencesGroup(title=title, description=desc)
        cal = rc.get(key) or {}
        for d, v in sorted(((int(d), float(v)) for d, v in cal.items())):
            r = Adw.ActionRow(title=fmt(d, v))
            clash = tx500.backwards({k: x for k, x in cal.items() if int(k) != d}, d, v) if key == "swr_cal" else None
            if clash:
                r.set_subtitle(f"⚠ goes backwards against {clash[0]}/30 = {clash[1]:g}")
            b = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                           tooltip_text="Delete this reading")
            b.connect("clicked", lambda _b, dd=d: self._del(key, dd))
            r.add_suffix(b)
            g.add(r)
        add = Adw.ActionRow(title="Add a reading")
        ea = Gtk.Entry(placeholder_text=a_lab, width_chars=8, valign=Gtk.Align.CENTER,
                       input_purpose=Gtk.InputPurpose.NUMBER)
        eb = Gtk.Entry(placeholder_text=b_lab, width_chars=6, valign=Gtk.Align.CENTER,
                       input_purpose=Gtk.InputPurpose.NUMBER)
        ok = Gtk.Button(label="Add", valign=Gtk.Align.CENTER)
        ok.connect("clicked", lambda _b: self._add_point(key, ea.get_text(), eb.get_text(), a_lo, a_hi, b_lo, b_hi))
        for x in (ea, eb, ok):
            add.add_suffix(x)
        g.add(add)
        self._add(g)

    def _del(self, key, d):
        rc = self.w.cfg["radios"][self.radio]
        (rc.get(key) or {}).pop(str(d), None)
        self._save(f"deleted {key} {d}")

    def _add_point(self, key, a, b, a_lo, a_hi, b_lo, b_hi):
        try:
            d = int(float(a.strip()))
        except ValueError:
            d = None
        v = cal_gtk.parse(b, b_lo, b_hi)
        if d is None or not a_lo <= d <= a_hi or v is None:
            self.w.toast(f"A reading {a_lo}-{a_hi} and a value {b_lo:g}-{b_hi:g}")
            return
        if key == "swr_cal":
            cal_gtk.save(self.w.cfg, self.radio, dots=d, swr=v)
        else:
            cal_gtk.save(self.w.cfg, self.radio, raw=d, watts=v)
        self._save(f"added {key} {d} = {v:g}")


def _wide(w, chars):
    """The SpinButton inside an Adw.SpinRow, wide enough for its value."""
    c = w.get_first_child()
    while c is not None:
        if isinstance(c, Gtk.SpinButton):
            c.set_width_chars(chars)
            return True
        if _wide(c, chars):
            return True
        c = c.get_next_sibling()
    return False
