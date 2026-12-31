"""
Systems > Radios and TNCs > <TX-500> controls: battery, clock, DIG gain and
power, the receive helpers, and the 100 memory channels (read them, keep a
copy with the station, put the comm plan's frequencies in). Everything
through the rigctld that owns the radio (tx500.py).
"""

import datetime as dt
import threading
import time

from gi.repository import Adw, GLib, Gtk

import comm_plans
import config as cfgmod
import tx500
from radio_profile import CatError


def _row_btn(row, label, cb, css=None):
    b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
    if css:
        b.add_css_class(css)
    b.connect("clicked", lambda _b: cb())
    row.add_suffix(b)
    return b


class TX500Window:
    def __init__(self, w, radio, addr=None):
        self.w, self.radio = w, radio
        rc = w.cfg["radios"].get(radio, {})
        self.addr = addr or f"127.0.0.1:{rc.get('rigctld_port', 4536)}"
        self.own_rigctld = False
        self.channels = None                    # last read
        self._quiet = False                     # True while filling the controls from the radio
        self.win = Adw.Window(transient_for=w.win, modal=False, title=f"{radio} controls",
                              default_width=600, default_height=760)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        again = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Read the radio again")
        again.connect("clicked", lambda _b: self.refresh())
        hb.pack_start(again)
        tv.add_top_bar(hb)
        self.toasts = Adw.ToastOverlay()
        page = Adw.PreferencesPage()
        self.toasts.set_child(page)
        tv.set_content(self.toasts)
        self.win.set_content(tv)
        self.win.connect("close-request", self._closed)

        g = Adw.PreferencesGroup(title="Radio", description=f"Through rigctld at {self.addr}")
        self.r_id = Adw.ActionRow(title=radio, subtitle="Reading…")
        g.add(self.r_id)
        self.r_sum = Adw.ActionRow(title="Now", subtitle="")
        self.r_sum.add_css_class("property")
        g.add(self.r_sum)
        self.r_bat = Adw.ActionRow(title="Battery", subtitle="")
        g.add(self.r_bat)
        self.r_clock = Adw.ActionRow(title="Clock", subtitle="")
        self.r_clock.set_subtitle_lines(0)
        _row_btn(self.r_clock, "Set clock", self.set_clock)
        g.add(self.r_clock)
        self.utc = Adw.SwitchRow(title="Radio clock on UTC", subtitle="Off: this computer's local time",
                                 active=rc.get("clock_utc", True))
        self.utc.connect("notify::active", lambda *_a: self._save_rc("clock_utc", self.utc.get_active()))
        g.add(self.utc)
        page.add(g)

        g = Adw.PreferencesGroup(title="Digital (DIG)",
                                 description="Setting the level: DIG mode, Tune on in the program, then raise DIG "
                                             "gain until the radio's MIC/DIG meter just fills (Lab599 starts at 20).")
        self.lv = {}
        for key in ("power", "dig", "tune"):
            g.add(self._level_row(key))
        page.add(g)

        g = Adw.PreferencesGroup(title="Receive")
        for key in ("rf", "agc", "sql"):
            g.add(self._level_row(key))
        self.lv["sql"].set_subtitle("Set only -- not read back (older firmware reset it when asked)")
        self.filter = Adw.ComboRow(title="Filter", model=Gtk.StringList.new([f"Filter {f}" for f in tx500.FILTERS]))
        self.filter.connect("notify::selected", lambda *_a: self._do(
            lambda r: r.set_filter(self.filter.get_selected()), quiet_ok=True))
        g.add(self.filter)
        self.sw = {}
        for key, (cmd, label) in tx500.TOGGLES.items():
            sw = Adw.SwitchRow(title=label)
            sw.connect("notify::active", lambda row, _p, c=cmd: self._do(
                lambda r: r.set(c, row.get_active()), quiet_ok=True))
            g.add(sw)
            self.sw[key] = sw
            if key == "nr":
                g.add(self._level_row("nr_level"))
            elif key == "nb":
                g.add(self._level_row("nb_level"))
            elif key == "notch":
                self.notch_type = Adw.ComboRow(title="Notch type", model=Gtk.StringList.new(tx500.NOTCH_TYPES))
                self.notch_type.connect("notify::selected", lambda *_a: self._do(
                    lambda r: r.set("AL", str(self.notch_type.get_selected())), quiet_ok=True))
                g.add(self.notch_type)
        page.add(g)

        g = Adw.PreferencesGroup(
            title="Memory channels",
            description="100 channels (00-99), each a frequency and mode. The radio keeps no names, so "
                        "OffGrid keeps what each one is for, with the station (it's in the backup).")
        self.r_read = Adw.ActionRow(title="The radio's channels", subtitle="Not read yet")
        self.r_read.set_subtitle_lines(0)
        _row_btn(self.r_read, "Read", self.read_channels)
        self.b_keep = _row_btn(self.r_read, "Keep a copy", self.keep_channels)
        self.b_keep.set_sensitive(False)
        g.add(self.r_read)
        self.chan_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"],
                                     margin_top=6, visible=False)
        g.add(self.chan_list)
        self.r_vfo = Adw.ActionRow(title="Save the current frequency",
                                   subtitle="Into the first free channel, with a note of what it's for")
        _row_btn(self.r_vfo, "Save VFO…", self.vfo_ask)
        g.add(self.r_vfo)
        self.r_plan = Adw.ActionRow(title="Put the comm plan in", subtitle="")
        self.r_plan.set_subtitle_lines(0)
        self.b_plan = _row_btn(self.r_plan, "Write…", self.plan_ask, "suggested-action")
        g.add(self.r_plan)
        self.start = Adw.SpinRow.new_with_range(0, 99, 1)
        self.start.set_title("Starting at channel")
        self.start.set_subtitle("Channels already in use are skipped, never overwritten")
        self.start.set_value(rc.get("plan_channel_start", 50))
        self.start.connect("notify::value", lambda *_a: self._save_rc("plan_channel_start",
                                                                       int(self.start.get_value())))
        g.add(self.start)
        self.r_saved = Adw.ActionRow(title="Put the kept copy back", subtitle="")
        self.r_saved.set_subtitle_lines(0)
        self.b_saved = _row_btn(self.r_saved, "Write…", self.saved_ask)
        g.add(self.r_saved)
        page.add(g)

        self._plan_rows()
        self._saved_row()
        self.win.present()
        self._connect_then(self.refresh)

    # ------------------------------------------------------------ plumbing

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=5))

    def _save_rc(self, key, value):
        rc = self.w.cfg["radios"].get(self.radio)
        if rc is not None and rc.get(key) != value:
            rc[key] = value
            cfgmod.save_config(self.w.cfg, changed=["radios"])

    def _connect_then(self, fn):
        """A rigctld for the radio: the one HF already runs, or one just for this window."""
        sysp = getattr(self.w, "systems", None)
        port = int(self.addr.rsplit(":", 1)[1])

        def work():
            ok, why = True, ""
            from systems_page import port_open
            if not port_open(port) and sysp and self.radio in self.w.cfg["radios"]:
                ok, why = sysp._ensure_rigctld(self.radio)
                self.own_rigctld = ok
            GLib.idle_add(lambda: (fn() if ok else self.r_id.set_subtitle(f"Can't reach the radio: {why}"), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def _closed(self, *_a):
        if self.own_rigctld and getattr(self.w, "systems", None):
            self.w.systems._stop_temp_rigctld()
        return False

    def _do(self, op, then=None, quiet_ok=False):
        """Run op(TX500) off the main thread; then(result) back on it."""
        if self._quiet and quiet_ok:
            return

        def work():
            try:
                with tx500.TX500(self.addr, timeout=3) as r:
                    res = op(r)
                GLib.idle_add(lambda: (then(res) if then else None, False)[1])
            except CatError as e:
                GLib.idle_add(lambda m=str(e): (self.toast(m), self.w._log(f"[radio] {self.radio}: {m}"), False)[2])
        threading.Thread(target=work, daemon=True).start()

    def _level_row(self, key):
        _q, _p, lo, hi, _w, label = tx500.LEVELS[key]
        row = Adw.SpinRow.new_with_range(lo, hi, 5 if key == "power" else 1)
        row.set_title(label)
        if key == "rf":
            row.set_subtitle("0 = full gain (normal); raise to calm strong signals")
        if key == "tune":
            row.set_subtitle("The level TUNE and TONE use")
        if key == "agc":
            row.set_subtitle("1 slow … 10 fast (Lab599: SSB 3, CW 5)")
        row.connect("notify::value", lambda *_a, k=key: self._later(k))
        self.lv[key] = row
        return row

    def _later(self, key):
        """Number rows send once the value has settled for 0.6 s."""
        if self._quiet:
            return
        tid = getattr(self, f"_t_{key}", None)
        if tid:
            GLib.source_remove(tid)

        def fire():
            setattr(self, f"_t_{key}", None)
            v = self.lv[key].get_value()
            self._do(lambda r: r.set_level(key, v), lambda _got: self.refresh())
            return False
        setattr(self, f"_t_{key}", GLib.timeout_add(600, fire))

    # ------------------------------------------------------------ reading

    def refresh(self):
        self._do(lambda r: r.status(), self._show)

    def _show(self, s):
        name, ok = s["id"]
        f = f"{s['freq'] / 1e6:.4f} MHz" if s["freq"] else "?"
        self.r_id.set_subtitle(f"{name} · {f} {s['mode']} · {'TRANSMITTING' if s['tx'] else 'receiving'}"
                               if ok else name)
        v = s["volts"]
        self.r_bat.set_subtitle(f"{v:.1f} V" + (" -- low" if v < tx500.LOW_VOLTS else "") if v else "not reported")
        self.r_clock.set_subtitle(f"Radio {s['clock'] or '?'} · {self._now_text()}")
        self.r_sum.set_subtitle(tx500.summary(s))
        self._quiet = True
        try:
            for key, row in self.lv.items():
                if key in tx500.NO_POLL:                            # set only; always shown
                    continue
                row.set_visible(s.get(key) is not None)            # not on this firmware: hidden
                if s.get(key) is not None:
                    row.set_value(s[key])
            if "agc" in self.lv:                                     # Dec 21: DIG's AGC is fixed over CAT
                dig = (s.get("mode") or "") == "DIG"
                self.lv["agc"].set_sensitive(not dig)
                self.lv["agc"].set_subtitle(tx500.AGC_DIG_NOTE if dig else "1 slow … 10 fast (Lab599: SSB 3, CW 5)")
            self.notch_type.set_visible(s.get("notch_type") is not None)
            if s.get("notch_type") is not None:
                self.notch_type.set_selected(s["notch_type"])
            if s["filter"] is not None and s["filter"] < len(tx500.FILTERS):
                self.filter.set_selected(s["filter"])
            for key, row in self.sw.items():
                if s.get(key) is not None:
                    row.set_active(s[key])
        finally:
            GLib.timeout_add(700, lambda: (setattr(self, "_quiet", False), False)[1])

    def _clock_now(self):
        return dt.datetime.now(dt.timezone.utc) if self.utc.get_active() else dt.datetime.now()

    def _now_text(self):
        src = (getattr(getattr(self.w, "systems", None), "clock", None) or {}).get("source")
        how = {"gps": "synced to GPS", "internet": "synced to the internet"}.get(src, "not synced")
        return f"this computer {self._clock_now().strftime('%H:%M:%S')} {'UTC' if self.utc.get_active() else 'local'} ({how})"

    def set_clock(self):
        self._do(lambda r: r.set_clock(self._clock_now()),
                 lambda t: (self.toast(f"Radio clock set to {t}"), self.refresh()))

    # ------------------------------------------------------------ channels

    def read_channels(self):
        self.r_read.set_subtitle("Reading 100 channels…")

        def prog(n, total):
            if n % 10 == 0:
                GLib.idle_add(lambda: (self.r_read.set_subtitle(f"Reading… {n}/{total}"), False)[1])
        self._do(lambda r: r.read_channels(prog), self._channels_read)

    def _channels_read(self, chans):
        self.channels = chans
        notes = {c["ch"]: c.get("what", "") for c in ((tx500.load_channels(self.radio) or {}).get("channels") or [])}
        self.r_read.set_subtitle(f"{len(chans)} in use, {100 - len(chans)} free")
        self.b_keep.set_sensitive(True)
        c = self.chan_list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.chan_list.remove(c)
            c = n
        for ch in chans:
            what = notes.get(ch["ch"], "")
            self.chan_list.append(Adw.ActionRow(
                title=f"{ch['ch']:02d}   {ch['freq'] / 1e6:.4f} MHz  {tx500.MODES.get(ch['mode'], '?')}"
                      + ("  PRE" if ch["preatt"] == 1 else "  ATT" if ch["preatt"] == 2 else ""),
                subtitle=GLib.markup_escape_text(what)))
        self.chan_list.set_visible(bool(chans))
        self._plan_rows()

    def vfo_ask(self):
        """The radio's current frequency into the first free channel (read them first if needed)."""
        def op(r):
            chans = self.channels if self.channels is not None else r.read_channels()
            return chans, r.vfo()

        def ask(res):
            chans, cur = res
            self._channels_read(chans)
            same = [c["ch"] for c in chans if c["freq"] == cur["freq"] and c["mode"] == cur["mode"]]
            what = f"{cur['freq'] / 1e6:.4f} MHz {tx500.MODES.get(cur['mode'], '?')}"
            if same:
                self.toast(f"{what} is already channel {same[0]:02d}")
                return
            used = {c["ch"] for c in chans}
            free = [n for n in tx500.CHANNELS if n not in used]
            if not free:
                self.w.alert("No free channel", "All 100 are in use.")
                return
            note = Gtk.Entry(placeholder_text="What it's for (OffGrid keeps it -- the radio stores no names)")
            self.w.ask(f"Save {what} as channel {free[0]:02d}?", "", lambda rid: rid == "go" and self._write(
                [(free[0], dict(cur, what=note.get_text().strip()))], f"Saved {what} as channel {free[0]:02d}"),
                [("cancel", "Cancel", None), ("go", "Save", "suggested")], default="go", extra=note, parent=self.win)
        self._do(op, ask)

    def keep_channels(self):
        if self.channels is None:
            return
        old = {c["ch"]: c.get("what", "") for c in ((tx500.load_channels(self.radio) or {}).get("channels") or [])}
        tx500.save_channels(self.radio, self.channels, old)
        self.toast(f"Kept a copy of {len(self.channels)} channels with this station")
        self._saved_row()

    def _plan_entries(self):
        entries, skipped = tx500.from_plans(comm_plans.load_all(), comm_plans.load_pace())
        return entries, skipped

    def _plan_rows(self):
        entries, skipped = self._plan_entries()
        if not entries:
            self.r_plan.set_subtitle("No HF frequencies in your comm plans or PACE yet")
            self.b_plan.set_sensitive(False)
            return
        lines = [f"{e['freq'] / 1e6:.4f} {tx500.MODES[e['mode']]} -- {e['what']}" for e in entries[:6]]
        more = len(entries) - 6
        text = "\n".join(lines) + (f"\n… and {more} more" if more > 0 else "")
        if skipped:
            text += "\nNot for the TX-500 (outside 0.5-56 MHz): " + ", ".join(skipped[:3])
        if self.channels is None:
            text += "\nRead the radio's channels first, so nothing in use is overwritten."
        self.r_plan.set_subtitle(GLib.markup_escape_text(text))
        self.b_plan.set_sensitive(self.channels is not None)

    def plan_ask(self):
        entries, _sk = self._plan_entries()
        taken = {c["ch"] for c in self.channels or []}
        have = {(c["freq"], c["mode"]) for c in self.channels or []}
        todo = [e for e in entries if (e["freq"], e["mode"]) not in have]
        if not todo:
            self.toast("Every comm plan frequency is already in a channel")
            return
        pairs = tx500.assign(todo, int(self.start.get_value()), taken)
        if len(pairs) < len(todo):
            self.w.alert("Not enough free channels", f"{len(todo)} to write, {len(pairs)} free channels from "
                         f"{int(self.start.get_value()):02d} up. Pick a lower starting channel.")
            return
        text = "\n".join(f"{ch:02d}  {e['freq'] / 1e6:.4f} MHz {tx500.MODES[e['mode']]}  {e['what']}" for ch, e in pairs)
        lb = Gtk.Label(label=text, xalign=0, wrap=True, css_classes=["monospace"])
        self.w.ask(f"Write {len(pairs)} channels?", "Into free channels only; each is read back to check it took. "
                   "Already there: left as it is.",
                   lambda rid: rid == "go" and self._write(pairs), [("cancel", "Cancel", None),
                                                                     ("go", "Write", "suggested")],
                   default="go", extra=lb, parent=self.win)

    def _write(self, pairs, done_text=None):
        def op(r):
            done = []
            for ch, e in pairs:
                done.append(dict(r.write_channel(ch, e["freq"], e["mode"], e.get("preatt", 0)), what=e.get("what", "")))
            return done

        def after(done):
            self.toast(done_text or f"Wrote {len(done)} channels")
            old = {c["ch"]: c.get("what", "") for c in ((tx500.load_channels(self.radio) or {}).get("channels") or [])}
            old.update({d["ch"]: d["what"] for d in done})
            merged = {c["ch"]: c for c in (self.channels or [])}
            merged.update({d["ch"]: d for d in done})
            self.channels = sorted(merged.values(), key=lambda c: c["ch"])
            tx500.save_channels(self.radio, self.channels, old)
            self._channels_read(self.channels)
            self._saved_row()
        self._do(op, after)

    def _saved_row(self):
        doc = tx500.load_channels(self.radio)
        if not doc or not doc.get("channels"):
            self.r_saved.set_subtitle("No copy kept yet -- Read, then Keep a copy")
            self.b_saved.set_sensitive(False)
            return
        when = (doc.get("saved") or "")[:16].replace("T", " ")
        self.r_saved.set_subtitle(f"{len(doc['channels'])} channels kept {when} UTC -- for a radio that lost them "
                                  "(a flat CR2032) or a replacement")
        self.b_saved.set_sensitive(True)

    def saved_ask(self):
        doc = tx500.load_channels(self.radio) or {}
        chans = doc.get("channels") or []
        self.w.ask(f"Put {len(chans)} channels back?",
                   "Writes every kept channel into the same number, over whatever is there now.",
                   lambda rid: rid == "go" and self._write([(c["ch"], c) for c in chans],
                                                           f"Put {len(chans)} channels back"),
                   [("cancel", "Cancel", None), ("go", "Write", "destructive")], default="cancel",
                   parent=self.win)


def open_window(w, radio, addr=None):
    return TX500Window(w, radio, addr)


def ask_model(w, then, parent=None):
    """Adding a Lab599 radio: which one? then(mp) with True for a TX-500MP. Hamlib has one model
    (2050) for both; OffGrid keeps which it is in the profile (lab599: "mp")."""
    w.ask("Which Lab599 radio?",
          "TX-500MP: the manpack -- built-in tuner, no band keys or VFO B; OffGrid gives it band buttons, tuner "
          "control with SWR, and a USB knob.\nTX-500 (Discovery, Pro, Altai): the controls as they are.",
          lambda rid: then(rid == "mp") if rid in ("mp", "tx500") else None,
          [("cancel", "Cancel", None), ("tx500", "TX-500", None), ("mp", "TX-500MP", "suggested")],
          default="mp", parent=parent)
