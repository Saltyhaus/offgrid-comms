"""
UV-PRO channels window (Radios and TNCs > TNCs > UV-PRO channels): the radio's six
channel groups -- see them, edit a channel, rename a group, import a CSV into a group
(a list longer than 30 runs on into the next group), export one, restore a backup.

Nothing goes to the radio until Write to radio, which says what will change first.
Every write backs the group up first (in the station's config, so a station backup
carries them) and reads each channel back. Closing puts the radio back on the group
it was on.

The editor talks to the radio itself, so VHF has to be OFF (no APRS or MESH on it).
Groups and channels are numbered the way the radio shows them: 01-06 and 1-30.
"""

import queue
import threading
import time
from pathlib import Path

from gi.repository import Adw, GLib, Gtk

import uvpro_channels as uc

POWERS = ["L", "M", "H"]


def _label(text, css=None, xalign=0):
    lb = Gtk.Label(label=text, xalign=xalign, wrap=True)
    if css:
        lb.add_css_class(css)
    return lb


class ChannelsWindow:
    def __init__(self, w, mac, parent=None, on_close=None):
        self.w, self.mac, self.on_close = w, mac, on_close
        self.sess = None
        self._shared = None              # "aprs" / "mesh": the editor is on VHF's link (sending held)
        self.radio = {}            # group -> [records] as the radio has them
        self.pending = {}          # group -> [channel or None] * per, edited, not yet written
        self.pending_name = {}     # group -> new name
        self._plan_pending = {}    # group -> (plan key, its sig, {net: [slot, rx_hz]}): loaded from a plan
        self.shown = None
        self.busy = False
        self.jobs = queue.Queue()
        threading.Thread(target=self._work, daemon=True).start()

        self.win = Adw.Window(transient_for=parent or w.win, modal=True, title="UV-PRO channels",
                              default_width=660, default_height=820)
        self.win.connect("close-request", self._closing)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        self.connect_btn = Gtk.Button(label="Connect")
        self.connect_btn.add_css_class("suggested-action")
        self.connect_btn.connect("clicked", lambda _b: self.connect())
        hb.pack_start(self.connect_btn)
        tv.add_top_bar(hb)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        # Dec 18: the editor covers the VHF LCD -- say here that nothing goes out while it's open
        self.paused = Adw.Banner()
        self.paused.set_revealed(False)
        body.append(self.paused)
        self.status = _label("", "dim-label")
        self.status.set_margin_start(18)
        self.status.set_margin_end(18)
        self.status.set_margin_top(8)
        body.append(self.status)
        self.progress = Gtk.ProgressBar(visible=False, margin_start=18, margin_end=18, margin_top=6)
        body.append(self.progress)
        sc = Gtk.ScrolledWindow(vexpand=True)
        self.page = Adw.PreferencesPage()
        sc.set_child(self.page)
        body.append(sc)
        tv.set_content(body)

        bar = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        self.btns = {}
        for key, label, fn in (("plan", "From a plan…", self.from_plan), ("lists", "Lists…", self.lists),
                               ("savelist", "Save as list…", self._save_list),
                               ("import", "Import CSV…", self.import_csv),
                               ("export", "Export CSV…", self.export_csv), ("restore", "Restore…", self.restore)):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _b, fn=fn: fn())
            bar.append(b)
            self.btns[key] = b
        bar.append(Gtk.Box(hexpand=True))
        self.undo_btn = Gtk.Button(label="Undo changes")
        self.undo_btn.connect("clicked", lambda _b: self.undo())
        bar.append(self.undo_btn)
        self.write_btn = Gtk.Button(label="Write to radio")
        self.write_btn.add_css_class("suggested-action")
        self.write_btn.connect("clicked", lambda _b: self.write())
        bar.append(self.write_btn)
        tv.add_bottom_bar(bar)
        self.win.set_content(tv)

        self.group_box = None
        self.rows = []
        self._build_empty()
        self._refresh_buttons()
        self.win.present()
        self.connect()

    # ------------------------------------------------------------ worker

    def _work(self):
        while True:
            fn, done = self.jobs.get()
            if fn is None:
                return
            try:
                res, err = fn(), None
            except Exception as e:           # noqa: BLE001 -- shown to the user
                res, err = None, e
            if done:
                GLib.idle_add(done, res, err)

    def _do(self, what, fn, done):
        self.busy = True
        self._say(what)
        self._refresh_buttons()

        def finish(res, err):
            self.busy = False
            self.progress.set_visible(False)
            done(res, err)
            self._refresh_buttons()
            return False
        self.jobs.put((fn, finish))

    def _say(self, text):
        self.status.set_label(text)

    def _log(self, m):
        GLib.idle_add(lambda: (self.w._log(m), False)[1])

    @staticmethod
    def _why(err):
        if isinstance(err, ConnectionRefusedError):
            return ("The radio refused the connection. Something else may have it -- the phone app, or "
                    "another computer. Disconnect that, then Connect again.")
        if isinstance(err, TimeoutError):
            return "The radio stopped answering. Check it's on and close by, then Connect again."
        return str(err) or err.__class__.__name__

    # ------------------------------------------------------------ connect

    def connect(self):
        if self.busy or self.sess:
            return
        state = self.w._vhf_state() if hasattr(self.w, "_vhf_state") else "off"
        shared = None
        kept = bool((getattr(self.w, "_uv_net", None) or {}).get("kept"))
        if kept:
            state = "net"                    # TUNE with VHF off kept the link: use it (sending's already held)
        if state != "off":
            up, ctl = getattr(self.w, "uvpro", None), getattr(self.w, "_uvpro_ctl", None)
            if up is None or ctl is None:
                self._say(f"VHF is on ({state.upper()}) but OffGrid can't talk to the radio over it yet -- "
                          "wait for the link light, or turn VHF OFF, then Connect.")
                return
            # the link VHF has: APRS / MESH sending held while the editor has the radio, put back on close
            try:
                ctl.hold_tx(True)
            except OSError as e:
                self._say(f"Couldn't pause {state.upper()} ({e}). Turn VHF OFF, then Connect.")
                return
            if state == "aprs":
                self.w._aprs_paused = True
            self.w._uv_editing = True
            self._shared = state
            shared = up
            self.paused.set_title("On a net: nothing goes out while this is open" if state == "net" else
                                  f"{state.upper()} paused while this is open: nothing goes out. "
                                  "Back on when you close it")
            self.paused.set_revealed(True)
            self.w._log("[uvpro] channel editor: using the net's link (nothing sent)" if state == "net" else
                        f"[uvpro] channel editor: {state.upper()} paused, using VHF's link")
            self._lcd()

        def go():
            if shared is not None:
                sess = uc.Session(uc.SharedLink(shared), log=self._log)
            else:
                import tnc
                import tnc_rfcomm
                tnc.stop_stray_bridges(self.mac)           # VHF is off: any bridge to it is a leftover
                sock = tnc_rfcomm.connect(self.mac, 4, reset=getattr(tnc_rfcomm, "reset_adapter", None))
                sess = uc.Session(uc.Link(sock), log=self._log)
            try:
                sess.open()
                recs = sess.read_group(sess.start)
            except Exception:
                sess.link.close()
                raise
            return sess, recs

        def done(res, err):
            if err:
                self._say("Not connected. " + self._why(err))
                self._log(f"[uvpro] channel editor: not connected ({self._why(err)})")
                if shared is not None:
                    self.jobs.put((self._give_back, None))
                return
            self.sess, recs = res
            self.radio[self.sess.start] = recs
            self._log(f"[uvpro] channel editor connected: {self.sess.groups} groups of {self.sess.per}, "
                      f"on group {self.sess.start + 1:02d}")
            self._build_groups()
            self.show(self.sess.start)
            GLib.timeout_add(600, lambda: (self._plans_behind(), False)[1])
        self._do("Connecting to the UV-PRO… (up to a minute if Bluetooth needs switching off and on)", go, done)

    def _closing(self, *_a):
        if self.on_close:
            self.on_close()
        sess, self.sess = self.sess, None
        if sess:
            n = sum(len(self._changes(g)) for g in self.pending) + len(self._name_changes())
            if n:
                self._log(f"[uvpro] channel editor closed with {n} change(s) not written")

            def bye():
                back = sess.start
                try:
                    sess.finish()
                finally:
                    self._give_back()
                return back

            def done(back, err):
                self._log("[uvpro] channel editor: " + (f"radio back on group {back + 1:02d}" if not err else
                                                         f"couldn't put the radio back ({self._why(err)})"))
            self.jobs.put((bye, done))
        self.jobs.put((None, None))
        return False

    def _give_back(self):
        """Editor done with VHF's link (worker thread): the radio onto its tagged APRS / MESH channel --
        tags may have moved in here -- then APRS / MESH sending again. On a net: it stays on the net."""
        what, self._shared = getattr(self, "_shared", None), None
        if not what:
            return
        w = self.w
        on_net = bool((getattr(w, "_uv_net", None) or {}).get("held"))
        up, ctl = getattr(w, "uvpro", None), getattr(w, "_uvpro_ctl", None)
        try:
            if up is not None and not on_net and hasattr(w, "_uvpro_auto_channel"):
                w._uvpro_auto_channel(up)
        except Exception as e:                    # noqa: BLE001 -- logged; sending comes back regardless
            self._log(f"[uvpro] channel editor: radio not put back on its {what.upper()} channel ({e})")
        finally:
            if ctl is not None and not on_net:
                try:
                    ctl.hold_tx(False)
                except OSError:
                    pass

            def after():
                w._uv_editing = False
                try:
                    self.paused.set_revealed(False)
                except Exception:                 # noqa: BLE001 -- the window may be gone
                    pass
                if not on_net:
                    w._aprs_paused = False
                w._log("[uvpro] channel editor: done -- the radio's still on the net" if on_net else
                       f"[uvpro] channel editor: {what.upper()} back on")
                self._lcd()
                if what == "aprs" and not on_net and hasattr(w, "_aprs_tick"):
                    w._aprs_tick()
                return False
            GLib.idle_add(after)

    def _lcd(self):
        for d in ("vhf_display", "net_display"):
            x = getattr(self.w, d, None)
            if x is not None:
                try:
                    x.render()
                except Exception:                 # noqa: BLE001
                    pass

    # ------------------------------------------------------------ layout

    def _build_empty(self):
        g = Adw.PreferencesGroup()
        g.add(Adw.ActionRow(title="Not connected yet",
                            subtitle="The UV-PRO's six channel groups show here once OffGrid has the radio."))
        self.page.add(g)
        self._placeholder = g

    def _build_groups(self):
        if getattr(self, "_placeholder", None):
            self.page.remove(self._placeholder)
            self._placeholder = None
        s = self.sess
        g = Adw.PreferencesGroup(title="Group")
        self.group_combo = Adw.ComboRow(title="Channel group", model=Gtk.StringList.new(self._group_labels()))
        self.group_combo.connect("notify::selected", lambda r, _p: self._picked_group(r.get_selected()))
        g.add(self.group_combo)
        self.name_row = Adw.EntryRow(title=f"Group name (up to {uc.NAME_LEN} letters)", show_apply_button=True)
        self.name_row.connect("apply", lambda r: self._rename(r.get_text()))
        g.add(self.name_row)
        self.page.add(g)
        self.list_group = Adw.PreferencesGroup(title="Channels")
        self.rows = []
        for i in range(s.per):
            r = Adw.ActionRow(activatable=True)
            num = Gtk.Label(label=f"{i + 1}", width_chars=3, xalign=1)
            num.add_css_class("dim-label")
            r.add_prefix(num)
            tagl = Gtk.Label(visible=False, valign=Gtk.Align.CENTER)
            tagl.add_css_class("success")
            r.add_suffix(tagl)
            mark = Gtk.Label(label="changed", visible=False, valign=Gtk.Align.CENTER)
            mark.add_css_class("accent")
            r.add_suffix(mark)
            mark._tag = tagl
            r.connect("activated", lambda _r, i=i: self.edit(i))
            self.list_group.add(r)
            self.rows.append((r, mark))
        self.page.add(self.list_group)

    def _group_labels(self):
        s = self.sess
        out = []
        for i in range(s.groups):
            name = self.pending_name.get(i, s.names.get(i, ""))
            used = sum(1 for c in self._channels(i) if c) if (i in self.radio or i in self.pending) else None
            extra = f" · {used} channels" if used is not None else ""
            star = " · changed" if self._changes(i) or i in self._name_changes() else ""
            out.append(f"{i + 1:02d}  {name or '(no name)'}{extra}{star}")
        return out

    def _relabel_groups(self):
        if not self.sess:
            return
        sel = self.group_combo.get_selected()
        self._quiet = True
        self.group_combo.set_model(Gtk.StringList.new(self._group_labels()))
        self.group_combo.set_selected(sel)
        self._quiet = False

    def _channels(self, grp):
        if grp in self.pending:
            return self.pending[grp]
        return [uc.decode(r) for r in self.radio.get(grp, [])]

    def _changes(self, grp):
        """Slots of GRP whose pending channel differs from the radio's."""
        if grp not in self.pending or grp not in self.radio:
            return [i for i, c in enumerate(self.pending.get(grp, [])) if c] if grp in self.pending else []
        out = []
        for i, (want, rec) in enumerate(zip(self.pending[grp], self.radio[grp])):
            if not uc.same(rec, uc.encode(want, i, rec)):
                out.append(i)
        return out

    def _name_changes(self):
        return {g: n for g, n in self.pending_name.items() if n != self.sess.names.get(g, "")} if self.sess else {}

    def show(self, grp):
        self.shown = grp
        if self.group_combo.get_selected() != grp:
            self._quiet = True
            self.group_combo.set_selected(grp)
            self._quiet = False
        self.name_row.set_text(self.pending_name.get(grp, self.sess.names.get(grp, "")))
        chans = self._channels(grp)
        changed = set(self._changes(grp))
        loaded = grp in self.radio
        for i, (row, mark) in enumerate(self.rows):
            ch = chans[i] if i < len(chans) else None
            row.set_title(GLib.markup_escape_text(ch["name"] or "(no name)") if ch else "empty")
            row.set_subtitle(uc.describe(ch) if ch else "")
            (row.remove_css_class if ch else row.add_css_class)("dim-label")
            mark.set_visible(i in changed)
            what = uc.tag_at(self.w.cfg, grp, i)
            mark._tag.set_label(f"{what} channel" if what else "")
            mark._tag.set_visible(bool(what))
        where = "" if loaded else " (not read from the radio yet)"
        n = sum(1 for c in chans if c)
        self._say(f"Group {grp + 1:02d}: {n} of {self.sess.per} channels{where}. Tap a channel to edit it.")
        self._relabel_groups()
        self._refresh_buttons()

    def _picked_group(self, grp):
        if getattr(self, "_quiet", False) or not self.sess or grp == self.shown:
            return
        if grp in self.radio:
            self.show(grp)
            return

        def done(recs, err):
            if err:
                self._say(f"Couldn't read group {grp + 1:02d}: {self._why(err)}")
                self.show(self.shown)
                return
            self.radio[grp] = recs
            self.show(grp)
        self._do(f"Reading group {grp + 1:02d} from the radio…", lambda: self.sess.read_group(grp), done)

    def _refresh_buttons(self):
        on = bool(self.sess) and not self.busy
        total = (sum(len(self._changes(g)) for g in self.pending) + len(self._name_changes())) if self.sess else 0
        self.write_btn.set_label(f"Write to radio ({total})" if total else "Write to radio")
        self.write_btn.set_sensitive(on and total > 0)
        self.undo_btn.set_sensitive(on and total > 0)
        for k in ("import", "export", "plan", "lists", "savelist"):
            self.btns[k].set_sensitive(on)
        self.btns["restore"].set_sensitive(on)
        self.connect_btn.set_visible(not self.sess)
        self.connect_btn.set_sensitive(not self.busy)
        for r, _m in self.rows:
            r.set_sensitive(on)
        if getattr(self, "group_combo", None):
            self.group_combo.set_sensitive(on)
            self.name_row.set_sensitive(on)

    # ------------------------------------------------------------ edit

    def _ensure_pending(self, grp):
        if grp not in self.pending:
            chans = [uc.decode(r) for r in self.radio.get(grp, [])]
            self.pending[grp] = chans + [None] * (self.sess.per - len(chans))
        return self.pending[grp]

    def _rename(self, text):
        name = uc.clean_name(text)
        if name != text.strip():
            self.name_row.set_text(name)
            self.w.toast(f"Group names are {uc.NAME_LEN} letters at most")
        self.pending_name[self.shown] = name
        self.show(self.shown)

    def edit(self, slot):
        grp = self.shown
        ch = self._channels(grp)[slot] if slot < len(self._channels(grp)) else None
        ch = dict(ch) if ch else {"name": "", "rx_hz": 0, "tx_hz": 0, "power": "L", "wide": True}
        box = Adw.PreferencesGroup()
        name = Adw.EntryRow(title=f"Name (up to {uc.NAME_LEN})", text=ch["name"])
        rx = Adw.EntryRow(title="Receive (MHz)", text=f"{ch['rx_hz'] / 1e6:.4f}" if ch["rx_hz"] else "")
        txt = "" if not ch["tx_hz"] or ch["tx_hz"] == ch["rx_hz"] else f"{ch['tx_hz'] / 1e6:.4f}"
        tx = Adw.EntryRow(title="Transmit (MHz) -- blank = same as receive", text=txt)
        ttone = Adw.EntryRow(title="TX tone (100.0 or D023, blank = none)", text=uc.tone_text(ch.get("tx_tone")))
        rtone = Adw.EntryRow(title="RX tone / squelch (blank = none)", text=uc.tone_text(ch.get("rx_tone")))
        power = Adw.ComboRow(title="Power", model=Gtk.StringList.new(["Low", "Medium", "High"]),
                             selected=POWERS.index(ch.get("power", "L")))
        sw = {}
        for key, title in (("wide", "Wide (25 kHz)"), ("rx_only", "Receive only"), ("scan", "In the scan list"),
                           ("am", "AM"), ("mute", "Mute"), ("talk_around", "Talk around"),
                           ("emph_bypass", "Pre/de-emphasis bypass")):
            sw[key] = Adw.SwitchRow(title=title, active=bool(ch.get(key)))
        now_tag = uvtag = uc.tag_at(self.w.cfg, grp, slot)
        use = Adw.ComboRow(title="OffGrid uses it for", subtitle="TUNE puts the radio on this channel",
                           model=Gtk.StringList.new(["Nothing", "APRS", "MESH"]),
                           selected=(["", "APRS", "MESH"].index(uvtag) if uvtag else 0))
        for x in (name, rx, tx, ttone, rtone, power, *sw.values(), use):
            box.add(x)
        sc = Gtk.ScrolledWindow(min_content_height=420, propagate_natural_height=True)
        sc.set_child(box)

        def answer(rid):
            if rid == "delete":
                self._ensure_pending(grp)[slot] = None
                self._tag(None, grp, slot, None)
                self.show(grp)
                return
            if rid != "save":
                return
            try:
                new = {"name": name.get_text(), "rx_hz": uc.parse_hz(rx.get_text()),
                       "tx_hz": uc.parse_hz(tx.get_text()), "tx_tone": uc.parse_tone(ttone.get_text()),
                       "rx_tone": uc.parse_tone(rtone.get_text()), "power": POWERS[power.get_selected()],
                       **{k: s.get_active() for k, s in sw.items()}}
                new, notes = uc.check(new)
            except ValueError as e:
                self.w.alert("Not saved", f"Channel {slot + 1}: {e}")
                return
            want_tag = [None, "APRS", "MESH"][use.get_selected()]
            if want_tag and (new.get("rx_only") or not uc.can_tx(new["tx_hz"])):
                self.w.alert("Not tagged", f"A {want_tag} channel has to transmit on the ham bands "
                             "(144-148 or 420-450 MHz) with Receive only off.")
                want_tag = now_tag if now_tag and not new.get("rx_only") and uc.can_tx(new["tx_hz"]) else None

            def keep():
                self._ensure_pending(grp)[slot] = new
                if want_tag != now_tag or want_tag:
                    self._tag(want_tag, grp, slot, new)
                if notes:
                    self.w.toast(f"Channel {slot + 1}: " + "; ".join(notes))
                self.show(grp)
            if uc.off_ham_tx(new) and not uc.off_ham_tx(ch if ch.get("rx_hz") else None):
                self.w.ask(f"Transmit on {new['tx_hz'] / 1e6:.4f} MHz?", uc.LICENCE_WARNING,
                           lambda r: keep() if r == "allow" else None,
                           [("cancel", "Cancel", None), ("allow", "Allow TX (emergency)", "destructive")],
                           default="cancel", parent=self.win)
            else:
                keep()
        resp = [("cancel", "Cancel", None)]
        if self._channels(grp)[slot] if slot < len(self._channels(grp)) else None:
            resp.append(("delete", "Delete", "destructive"))
        resp.append(("save", "Keep", "suggested"))
        self.w.ask(f"Group {grp + 1:02d}, channel {slot + 1}",
                   "Nothing goes to the radio until Write to radio. Outside the ham bands (144-148, "
                   "420-450 MHz) keep Receive only on: transmitting there is for emergencies, and "
                   "OffGrid asks first.", answer, resp, default="save", extra=sc, parent=self.win)

    def _tag(self, what, grp, slot, ch):
        import config as cfgmod
        if uc.set_tag(self.w.cfg, what, grp, slot, ch):
            cfgmod.save_config(self.w.cfg, changed=["vhf"])
            where = f"group {grp + 1:02d} channel {slot + 1}"
            self._log(f"[uvpro] {what} channel: {where}" if what else f"[uvpro] tag cleared on {where}")
            if what:
                self.w.toast(f"{what}: {where} -- TUNE puts the radio there")

    def undo(self):
        self.pending.clear()
        self.pending_name.clear()
        self._plan_pending.clear()
        self.show(self.shown)

    # ------------------------------------------------------------ write

    def write(self):
        groups = sorted(set(g for g in self.pending if self._changes(g)) | set(self._name_changes()))
        if not groups:
            return
        lines = []
        for g in groups:
            ch = self._changes(g)
            nm = self._name_changes().get(g)
            bits = []
            if ch:
                bits.append(f"{len(ch)} channel{'s' if len(ch) != 1 else ''} ({', '.join(str(i + 1) for i in ch[:12])}"
                            f"{'…' if len(ch) > 12 else ''})")
            if nm is not None:
                bits.append(f"name → '{nm}'")
            lines.append(f"Group {g + 1:02d}: " + "; ".join(bits))
        body = ("\n".join(lines) + "\n\nEach group is backed up first, then each channel is read back. "
                "The radio switches to each group while it writes, then goes back.")
        off = [f"{g + 1:02d}/{i + 1} {c['name'] or uc.describe(c)}" for g in groups
               for i, c in enumerate(self.pending.get(g) or []) if uc.off_ham_tx(c)]
        if off:
            body += (f"\n\n⚠ {len(off)} channel{'s' if len(off) != 1 else ''} transmit outside the ham bands: "
                     + ", ".join(off[:6]) + ("…" if len(off) > 6 else "") + ".\n" + uc.LICENCE_WARNING)

        def go():
            folder = uc.backup_dir() / time.strftime("%Y-%m-%d_%H%M%S")
            results = {}
            total = sum(len(self._changes(g)) for g in groups) or 1
            done_n = [0]
            for g in groups:
                want = self.pending.get(g)
                if want is None:          # only a rename
                    want = [uc.decode(r) for r in self.sess.read_group(g)]
                base = done_n[0]

                def prog(k, _n, base=base):
                    GLib.idle_add(self._progress, (base + k) / total)
                res = self.sess.write_group(g, want, name=self._name_changes().get(g), folder=folder, progress=prog)
                done_n[0] += res["written"]
                res["records"] = self.sess.read_group(g)
                results[g] = res
            self.sess.switch(self.sess.start)
            return results, folder

        def done(res, err):
            if err:
                self._say(f"Writing stopped: {self._why(err)}. The backup taken before the write is in "
                          "Restore…; channels already written stay written.")
                self._log(f"[uvpro] channel write stopped: {self._why(err)}")
                return
            results, folder = res
            probs = []
            import config as cfgmod  # noqa: F811
            tag_notes = []
            for g, r in results.items():
                self.radio[g] = r.pop("records")
                now = [uc.decode(x) for x in self.radio[g]]
                tag_notes += uc.follow_tags(self.w.cfg, g, now)
                pp = self._plan_pending.pop(g, None)
                if pp and not r["problems"]:
                    uc.set_plan_link(self.w.cfg, pp[0], g, pp[1], pp[2])
                    self._log(f"[uvpro] group {g + 1:02d} now holds {pp[0]} -- net TUNE uses its channels")
                else:
                    for k in uc.check_plan_links(self.w.cfg, g, now):
                        tag_notes.append(f"group {g + 1:02d} no longer holds {k} -- its nets tune the VFO")
                self.pending.pop(g, None)
                self.pending_name.pop(g, None)
                probs += [f"Group {g + 1:02d}: {p}" for p in r["problems"]]
                self._log(f"[uvpro] group {g + 1:02d}: {r['written']} channel(s) written"
                          + (f", {len(r['problems'])} problem(s)" if r["problems"] else ""))
            self._log(f"[uvpro] backups before the write: {folder}")
            cfgmod.save_config(self.w.cfg, changed=["vhf"])
            if tag_notes:
                for n in tag_notes:
                    self._log(f"[uvpro] {n}")
            self.show(self.shown)
            if probs or tag_notes:
                self.w.alert("Written, with problems" if probs else "Written",
                             "\n".join(probs + tag_notes) + ("\n\nThe backup from before is in Restore…."
                                                             if probs else ""))
            else:
                n = sum(r["written"] for r in results.values())
                self.w.toast(f"Written: {n} channel{'s' if n != 1 else ''}, all read back the same")

        def answer(rid):
            if rid == "write":
                self.progress.set_fraction(0)
                self.progress.set_visible(True)
                self._do("Writing to the radio…", go, done)
        self.w.ask("Write to the UV-PRO?", body, answer, [("cancel", "Cancel", None), ("write", "Write", "suggested")],
                   default="write", parent=self.win)

    def _progress(self, f):
        self.progress.set_fraction(max(0.0, min(1.0, f)))
        return False

    # ------------------------------------------------------------ import / export / restore

    def import_csv(self):
        dlg = Gtk.FileDialog(title="Import channels (the radio's CSV)")

        def picked(d, res):
            try:
                path = d.open_finish(res).get_path()
                text = Path(path).read_text(errors="replace")
            except (GLib.Error, OSError):
                return
            chans, problems = uc.from_csv(text)
            self._import_ask(Path(path).stem, chans, problems)
        dlg.open(self.win, None, picked)

    def _import_ask(self, stem, chans, problems, group_name=None):
        if not chans:
            self.w.alert("Nothing to import", "\n".join(f"Row {n}: {p}" for n, p in problems[:12]) or "No channels.")
            return
        per = self.sess.per
        parts = uc.split(chans, per)
        start = self.shown
        targets = [start]
        n = self.sess.groups
        after = [(start + k) % n for k in range(1, n)]        # the groups after this one first
        for _ in parts[1:]:
            nxt = next((g for g in after if g not in targets and self._looks_empty(g)), None)
            if nxt is None:
                break
            targets.append(nxt)
        lines = [f"{len(chans)} channels from {stem}."]
        for g, p in zip(targets, parts):
            lines.append(f"  Group {g + 1:02d}: {len(p)} channels (replaces what's there)")
        left = sum(len(p) for p in parts[len(targets):])
        if left:
            lines.append(f"  {left} more don't fit -- no other empty group. They're left out.")
        if problems:
            lines.append("")
            lines += [f"Row {n}: {p}" for n, p in problems[:10]]
            if len(problems) > 10:
                lines.append(f"…and {len(problems) - 10} more")
        lines.append("\nThis fills the editor only. Look it over, then Write to radio.")
        name = group_name or uc.clean_name(stem.replace("_", " "))

        def answer(rid):
            if rid != "load":
                return
            for g, p in zip(targets, parts):
                self.pending[g] = list(p) + [None] * (per - len(p))
                if group_name and g == targets[0]:
                    self.pending_name[g] = group_name         # a list names its group
                elif not self.sess.names.get(g) and g not in self.pending_name:
                    self.pending_name[g] = (name if g == targets[0] else
                                            uc.clean_name(name[:uc.NAME_LEN - 2]) + f" {targets.index(g) + 1}")
            self.show(start)
        self.w.ask(f"Import into group {start + 1:02d}?", "\n".join(lines), answer,
                   [("cancel", "Cancel", None), ("load", "Load into the editor", "suggested")], default="load",
                   parent=self.win)

    # ------------------------------------------------------------ lists

    def lists(self):
        """Built-in lists (FRS, GMRS, WX) and the station's own saved groups: load one into
        this group, save this group as one, or delete a saved one."""
        lists = uc.channel_lists()
        tag = {"built-in": "  (built in)", "edited": "  (edited)", "saved": ""}
        labels = [n + tag[k] for n, _w, _c, k in lists]
        box = Adw.PreferencesGroup()
        combo = Adw.ComboRow(title="List", model=Gtk.StringList.new(labels), use_subtitle=True)
        box.add(combo)                         # the name as the subtitle: a narrow dialog cuts the value off
        grp = self.shown

        def answer(rid):
            name, _w, chans, kind = lists[combo.get_selected()]
            if rid == "load":
                self._from_list = getattr(self, "_from_list", {})
                self._from_list[grp] = name                 # Save as list… offers this name back

                def load():
                    self._import_ask(name, chans, [], group_name=uc.list_group_name(name))
                off = [c["name"] for c in chans if uc.off_ham_tx(c)]
                if off:                                     # the Emergency list, or a saved one like it
                    self.w.ask(f"{name} transmits outside the ham bands",
                               f"{', '.join(off)} will transmit.\n\n{uc.LICENCE_WARNING}",
                               lambda r: load() if r == "ok" else None,
                               [("cancel", "Cancel", None), ("ok", "Load it", "destructive")],
                               default="cancel", parent=self.win)
                else:
                    load()
            elif rid == "save":
                self._save_list()
            elif rid == "delete":
                if kind == "built-in":
                    self.w.toast(f"{name} is built in: it stays")
                    return
                head, body, btn = ((f"Undo your edits to {name}?", "The built-in list comes back as it was. "
                                    "Nothing on the radio changes.", "Undo edits") if kind == "edited" else
                                   (f"Delete the list {name}?", "Only the saved list goes. Nothing on the radio "
                                    "changes.", "Delete"))
                self.w.ask(head, body, lambda r: self._delete_list(name, kind) if r == "delete" else None,
                           [("cancel", "Cancel", None), ("delete", btn, "destructive")], parent=self.win)
        self.w.ask("Channel lists",
                   f"Load a list into group {grp + 1:02d}: it fills the editor, then Write to radio. Or save "
                   "this group as a list of your own.\n\nThe built-in lists load receive only. For an emergency, "
                   "open a channel and turn Receive only off: OffGrid warns first.",
                   answer, [("cancel", "Cancel", None), ("delete", "Delete list", "destructive"),
                            ("save", "Save this group…", None), ("load", f"Load into group {grp + 1:02d}", "suggested")],
                   default="load", extra=box, parent=self.win)

    def _save_list(self):
        grp = self.shown
        chans = [c for c in self._channels(grp) if c]
        if not chans:
            self.w.alert("Nothing to save", f"Group {grp + 1:02d} is empty.")
            return
        kinds = {n: k for n, _w, _c, k in uc.channel_lists()}
        gname = self.pending_name.get(grp, self.sess.names.get(grp, ""))
        # the list this group was loaded from, else a built-in list by its group name, else the group name
        default = getattr(self, "_from_list", {}).get(grp) or uc.stock_name(gname) or gname or f"Group {grp + 1:02d}"
        box = Adw.PreferencesGroup()
        entry = Adw.EntryRow(title="List name", text=default)
        box.add(entry)

        def answer(rid):
            if rid != "save":
                return
            name = uc.stock_name(entry.get_text()) or entry.get_text().strip()
            try:
                uc.save_list(name, chans)
            except (ValueError, OSError) as e:
                self.w.alert("List not saved", str(e)[0].upper() + str(e)[1:] + ".")
                return
            self._log(f"[uvpro] saved group {grp + 1:02d} as the list '{name}' ({len(chans)} channels)")
            was = kinds.get(name)
            self.w.toast(f"Saved your edits of {name}" if was in ("built-in", "edited") else
                         f"Saved the list {name}" + (" (replaced the old one)" if was == "saved" else ""))
        self.w.ask(f"Save group {grp + 1:02d} as a list", f"{len(chans)} channels, as they are in the editor now. "
                   "A list of the same name is replaced. Saved under a built-in list's name (San Diego, "
                   "Marine …) it keeps your edits of that list; Delete list in Lists… brings the original "
                   "back. Lists live with the station's settings, so a station backup carries them.",
                   answer, [("cancel", "Cancel", None), ("save", "Save", "suggested")], default="save",
                   extra=box, parent=self.win)

    def _delete_list(self, name, kind="saved"):
        try:
            uc.delete_list(name)
        except (ValueError, OSError) as e:
            self.w.alert("Not deleted", str(e))
            return
        self.w.toast(f"{name} is back to the built-in list" if kind == "edited" else f"Deleted the list {name}")

    # ------------------------------------------------------------ from a plan

    def _plans(self):
        """[(label, key, plan as a comm plan, plain names)] -- the comm plans, then the security plans
        (their channels named NET 1, NET 2 ...)."""
        import comm_plans
        import features
        out = [(p["name"], p["name"], p, False) for p in comm_plans.load_all()]
        if features.on(self.w.cfg, "fsp"):
            import fsp
            for p in fsp.load_all():
                out.append((f"Security plan: {p['name']}", "fsp:" + p["name"], fsp.as_comm_plan(p), True))
        return out

    def from_plan(self):
        plans = self._plans()
        if not plans:
            self.w.alert("No plans", "Make or import one on Plan & Nets first.")
            return
        links = uc.plan_links(self.w.cfg)
        labels = [lb + (f"  (group {links[k]['group'] + 1:02d})" if k in links else "") for lb, k, _p, _pl in plans]
        box = Adw.PreferencesGroup()
        combo = Adw.ComboRow(title="Plan", model=Gtk.StringList.new(labels))
        box.add(combo)

        def answer(rid):
            if rid == "next":
                lb, key, plan, plain = plans[combo.get_selected()]
                self._read_all(lambda: self._plan_preview(lb, key, plan, plain))
        self.w.ask("A group from a plan",
                   "Its 2 m and 70 cm nets become a channel group, one group per plan. DMR and HF nets are left out; "
                   "GMRS, marine and business nets are receive only. A security plan's channels are named NET 1, "
                   "NET 2 … so nothing on the radio's screen says whose they are.",
                   answer, [("cancel", "Cancel", None), ("next", "Next", "suggested")], default="next", extra=box,
                   parent=self.win)

    def _plan_preview(self, label, key, plan, plain):
        import comm_plans
        chans, skipped, notes = comm_plans.uv_plan(plan, plain=plain)
        if not chans:
            self.w.alert("Nothing for the radio", f"{label} has no nets the UV-PRO can do.\n\n"
                         + "\n".join(f"{n}: {why}" for n, why in skipped[:15]))
            return
        per = self.sess.per
        n_groups = self.sess.groups
        link = uc.plan_links(self.w.cfg).get(key)
        if link:
            g0 = link["group"]                                  # where this plan went before
        else:                                                   # the first empty group, never one in use
            after = [(self.shown + k) % n_groups for k in range(n_groups)]
            g0 = next((x for x in after if self._looks_empty(x)), None)
        left = chans[per:]
        chans = chans[:per]
        lines = [f"{len(chans)} channels:"]
        for name, c in chans[:14]:
            tx = "" if c["tx_hz"] == c["rx_hz"] else f" {(c['tx_hz'] - c['rx_hz']) / 1e6:+.3f}"
            tone = f" {uc.tone_text(c['tx_tone'])}" if c["tx_tone"] else ""
            ro = " · receive only" if c["rx_only"] else ""
            shown = f"{c['name']} = {name}" if plain else name
            lines.append(f"  {shown}: {c['rx_hz'] / 1e6:.4f}{tx}{tone}{ro}")
        if len(chans) > 14:
            lines.append(f"  …and {len(chans) - 14} more")
        if left:
            lines.append(f"{len(left)} more don't fit in one group of {per}: left out")
        if skipped:
            lines.append("Not on the radio:")
            lines += [f"  {n}: {why}" for n, why in skipped[:10]]
        notes = [x for x in notes if "name cut" not in x]          # the names are right above
        if notes:
            lines += [f"  {x}" for x in notes[:6]]
        lines.append("\nThis fills the editor only -- look it over, then Write to radio.")
        sig = comm_plans.uv_sig(chans)
        nets = {name: [i, c["rx_hz"]] for i, (name, c) in enumerate(chans)}

        box = Adw.PreferencesGroup()
        pick = Adw.ComboRow(title="Into group", model=Gtk.StringList.new(self._group_labels()),
                            selected=g0 if g0 is not None else self.shown)
        pick.set_subtitle_lines(0)
        box.add(pick)

        def what_goes(_r=None, _p=None):
            g = pick.get_selected()
            pick.set_subtitle(self._replaces(g, link))
        pick.connect("notify::selected", what_goes)
        what_goes()

        def answer(rid):
            if rid != "load":
                return
            g = pick.get_selected()
            self.pending[g] = [c for _n, c in chans] + [None] * (per - len(chans))
            self.pending_name[g] = uc.clean_name("NETS" if plain else plan["name"])
            self._plan_pending[g] = (key, sig, nets)
            if g in self.radio:
                self.show(g)
            else:
                self._picked_group(g)
        head = "\n".join(lines)
        if g0 is None and not link:
            head = "Every group has channels in it -- pick the one to replace.\n\n" + head
        self.w.ask(f"{label} → a channel group", head, answer,
                   [("cancel", "Cancel", None), ("load", "Load into the editor", "suggested")], default="load",
                   extra=box, parent=self.win)

    def _read_all(self, then):
        """Read the groups not read yet (so 'empty' means empty), then go on. Back on the group shown."""
        todo = [g for g in range(self.sess.groups) if g not in self.radio]
        if not todo:
            then()
            return
        shown = self.shown

        def go():
            out = {g: self.sess.read_group(g) for g in todo}
            self.sess.switch(self.sess.start)
            return out

        def done(res, err):
            if err:
                self._say(f"Couldn't read every group: {self._why(err)}")
                return
            self.radio.update(res)
            self.show(shown)
            then()
        self._do(f"Reading groups {', '.join(f'{g + 1:02d}' for g in todo)} to find an empty one…", go, done)

    def _replaces(self, g, link=None):
        """What putting a plan in group g would replace -- said plainly when it's in use."""
        if link and link.get("group") == g:
            return "The group this plan went to before: it's updated."
        if g in self.radio or g in self.pending:
            used = sum(1 for c in self._channels(g) if c)
            if not used:
                return "Empty."
            tags = [w for w in uc.TAGS if (t := uc.tag_of(self.w.cfg, w)) and t["group"] == g]
            warn = f" -- including your {' and '.join(tags)} channel" if tags else ""
            return f"Replaces its {used} channel{'s' if used != 1 else ''}{warn}."
        if self._looks_empty(g):
            return "Looks empty (not read from the radio yet)."
        return "Has a name, so probably has channels -- not read from the radio yet."

    def _plans_behind(self):
        """A plan changed since its group was written: say so, offer to update it."""
        import comm_plans
        links = uc.plan_links(self.w.cfg)
        for lb, key, plan, plain in self._plans():
            link = links.get(key)
            if not link:
                continue
            chans, _s, _n = comm_plans.uv_plan(plan, plain=plain)
            if comm_plans.uv_sig(chans[:self.sess.per]) != link.get("sig"):
                self.w.toast_action(f"Group {link['group'] + 1:02d} is behind {lb}", "Update",
                                    lambda lb=lb, key=key, plan=plan, plain=plain:
                                    self._plan_preview(lb, key, plan, plain))
                return

    def _looks_empty(self, g):
        if g in self.pending:
            return not any(self.pending[g])
        if g in self.radio:
            return all(uc.is_empty(r) for r in self.radio[g])
        return not self.sess.names.get(g)      # not read yet: a group with no name is taken as empty

    def export_csv(self):
        grp = self.shown
        name = self.pending_name.get(grp, self.sess.names.get(grp, "")) or "unnamed"
        dlg = Gtk.FileDialog(title=f"Export group {grp + 1:02d}", initial_name=f"uvpro-group-{grp + 1:02d}-{name}.csv"
                             .replace(" ", "-"))

        def saved(d, res):
            try:
                path = d.save_finish(res).get_path()
                Path(path).write_text(uc.to_csv(self._channels(grp)))
            except GLib.Error:
                return
            except OSError as e:
                self.w.alert("Not saved", str(e))
                return
            self.w.toast(f"Saved {Path(path).name}")
        dlg.save(self.win, None, saved)

    def restore(self):
        dlg = Gtk.FileDialog(title="Restore a group from a backup")
        folder = uc.backup_dir()
        try:
            from gi.repository import Gio
            if folder.exists():
                dlg.set_initial_folder(Gio.File.new_for_path(str(folder)))
        except (ImportError, AttributeError):
            pass

        def picked(d, res):
            try:
                path = d.open_finish(res).get_path()
                grp, name, chans = uc.load_backup(path)
            except GLib.Error:
                return
            except (OSError, ValueError, KeyError) as e:
                self.w.alert("Not a channel backup", f"Pick a group-NN….json from the backups. ({e})")
                return
            if grp is None or not 0 <= grp < self.sess.groups:
                self.w.alert("Not a channel backup", "That file doesn't say which group it is.")
                return

            def answer(rid):
                if rid == "load":
                    self.pending[grp] = list(chans) + [None] * (self.sess.per - len(chans))
                    self.pending_name[grp] = name
                    if grp not in self.radio:
                        self._picked_group(grp)
                    else:
                        self.show(grp)
            n = sum(1 for c in chans if c)
            self.w.ask(f"Restore group {grp + 1:02d}?", f"{n} channels, name '{name or '(none)'}', from "
                       f"{Path(path).parent.name}.\n\nThis fills the editor only; Write to radio puts it back.",
                       answer, [("cancel", "Cancel", None), ("load", "Load into the editor", "suggested")],
                       default="load", parent=self.win)
        dlg.open(self.win, None, picked)


def uvpro_mac(cfg):
    """The UV-PRO's Bluetooth address from the TNC list, or None."""
    import tnc
    for _name, p in tnc.profiles(cfg).items():
        if p.get("preset") == "uvpro-bt" and p.get("mac"):
            return p["mac"].upper()
    return None
