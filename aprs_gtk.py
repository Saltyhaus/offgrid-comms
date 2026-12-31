"""
APRS chat inside Messages: the VHF side of the HF | VHF switch at the top
of the conversation list. The list (conversations, plus Heard) goes in the
sidebar, the open conversation or the heard list in the content pane. The
link itself lives in the main window (gtk_app), so messages keep coming in
whatever is on screen.
"""

import time
from datetime import datetime

from gi.repository import Adw, Gdk, GLib, GObject, Gtk, Pango

import aprs

HEARD = "\x00heard"
PACKETS = "\x00packets"


def _age(t):
    s = time.time() - t
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} d ago"


def _clear(box):
    c = box.get_first_child()
    while c:
        n = c.get_next_sibling()
        box.remove(c)
        c = n


class AprsPanels:
    def __init__(self, w):
        self.w = w
        self.peer = None
        self.view = None                     # None | peer | HEARD

        # ---- sidebar
        self.side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.status = Gtk.Label(xalign=0, wrap=True, margin_start=12, margin_end=12, margin_bottom=4)
        self.status.add_css_class("caption")
        self.status.add_css_class("dimmed")
        self.side.append(self.status)
        self.on_btn = Gtk.Button(label="Turn on APRS", margin_start=12, margin_end=12, margin_bottom=6)
        self.on_btn.add_css_class("suggested-action")
        self.on_btn.add_css_class("pill")
        self.on_btn.connect("clicked", lambda _b: self.w._vhf_clicked("aprs"))
        self.side.append(self.on_btn)
        self.pos_btn = Gtk.Button(label="Send my position", margin_start=12, margin_end=12, margin_bottom=6)
        self.pos_btn.add_css_class("pill")
        self.pos_btn.connect("clicked", lambda _b: self.w.aprs_position_now())
        self.side.append(self.pos_btn)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.add_css_class("navigation-sidebar")
        self.list.connect("row-activated", lambda _l, r: self.show_heard() if r.key == HEARD
                          else self.show_packets() if r.key == PACKETS else self.open(r.key))
        self.side.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.list))
        self.new_e = Gtk.Entry(placeholder_text="New: callsign (e.g. N7CALL-7)", margin_start=12, margin_end=12,
                               margin_top=6, margin_bottom=10)
        self.new_e.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "list-add-symbolic")
        self.new_e.connect("activate", lambda _e: self._new())
        self.new_e.connect("icon-press", lambda *_a: self._new())
        self.new_e.set_visible(False)          # starting a chat is on the + menu at the top of Messages now
        self.side.append(self.new_e)

        # ---- content: a conversation, or the heard list
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        ch = Gtk.Box(spacing=8, margin_start=6, margin_end=8, margin_top=6, margin_bottom=6)
        self.back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back", valign=Gtk.Align.CENTER)
        self.back.add_css_class("flat")
        self.back.connect("clicked", lambda _b: self.w.mail_split.set_show_content(False))
        ch.append(self.back)
        self.badge = Gtk.Box(valign=Gtk.Align.CENTER, visible=False)       # Console: what it is (Dec 20)
        ch.append(self.badge)
        self.head = ch
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.title = Gtk.Label(xalign=0)
        self.title.add_css_class("heading")
        self.sub = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.sub.add_css_class("caption")
        self.sub.add_css_class("dimmed")
        tb.append(self.title)
        tb.append(self.sub)
        import msg_rows
        self.tags = msg_rows.tag_box()                  # Console: under the callsign
        tb.append(self.tags)
        ch.append(tb)
        self.clr = Gtk.Button(icon_name="edit-clear-all-symbolic", tooltip_text="Clear this conversation",
                              valign=Gtk.Align.CENTER)
        self.clr.add_css_class("flat")
        self.clr.connect("clicked", lambda _b: self.peer and self.w.aprs_clear(self.peer))
        ch.append(self.clr)
        self.content.append(ch)
        self.content.append(Gtk.Separator())
        self.stack = Gtk.Stack()
        self.tsc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.thread = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=10, margin_end=10,
                              margin_top=8, margin_bottom=8)
        self.tsc.set_child(Adw.Clamp(maximum_size=1100, tightening_threshold=900, child=self.thread))
        self.stack.add_named(self.tsc, "thread")
        hsc = Gtk.ScrolledWindow(vexpand=True)
        self.heard = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, margin_top=8, margin_start=8,
                                 margin_end=8, margin_bottom=8)
        self.heard.add_css_class("boxed-list")
        self.heard.set_placeholder(Gtk.Label(label="Nothing heard yet.", margin_top=20, margin_bottom=20))
        hsc.set_child(self.heard)
        self.stack.add_named(hsc, "heard")
        # raw packets: everything heard and sent, newest first
        pbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        pbar = Gtk.Box(spacing=6, margin_start=8, margin_end=8, margin_top=6)
        self.pk_filter = Gtk.SearchEntry(placeholder_text="Filter: callsign or text", hexpand=True)
        self.pk_filter.connect("search-changed", lambda _e: self.refresh_packets())
        pbar.append(self.pk_filter)
        self.pk_mine = Gtk.ToggleButton(label="Mine", tooltip_text="Only packets from or to this station")
        self.pk_mine.connect("toggled", lambda _b: self.refresh_packets())
        pbar.append(self.pk_mine)
        cp = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copy what's shown")
        cp.connect("clicked", lambda _b: self._copy_packets())
        pbar.append(cp)
        pbox.append(pbar)
        self.pk_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                    wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=10, right_margin=10,
                                    top_margin=6, bottom_margin=6)
        pbox.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.pk_view))
        self.stack.add_named(pbox, "packets")
        self.content.append(self.stack)
        bar = Gtk.Box(spacing=6)
        bar.add_css_class("compose")
        self.entry = Gtk.Entry(hexpand=True, placeholder_text="APRS message (67 characters a part)")
        self.entry.connect("activate", lambda _e: self._send())
        self.entry.connect("changed", lambda _e: self._count())
        self.count = Gtk.Label(label="")
        self.count.add_css_class("caption")
        self.count.add_css_class("dimmed")
        sb = Gtk.Button(icon_name="mail-send-symbolic", tooltip_text="Send on APRS")
        sb.add_css_class("suggested-action")
        sb.connect("clicked", lambda _b: self._send())
        pb = Gtk.Button(icon_name="mark-location-symbolic",
                        tooltip_text="Send my position -- a position report everyone on APRS sees (aprs.fi too), "
                                     "not a private message")
        pb.add_css_class("flat")
        pb.connect("clicked", lambda _b: self.w.aprs_position_now(self.peer))
        for x in (pb, self.entry, self.count, sb):
            bar.append(x)
        self.compose = bar
        self.content.append(bar)
        self.w.mail_split.bind_property("collapsed", self.back, "visible", GObject.BindingFlags.SYNC_CREATE)

    # ------------------------------------------------------------ views

    def unread(self):
        return sum(u for _p, _l, u in self.w.aprs_store.conversations())

    def refresh(self):
        w, st = self.w, self.w.aprs_store
        on = w._vhf_state() == "aprs"
        console = getattr(w, "_console", False)
        self.status.set_label(w.aprs_status_text())
        # Console (Dec 20): the strip above says where the radio is; POSITION sits in the tab row
        self.status.set_visible(not console)
        self.on_btn.set_visible(not on)
        self.pos_btn.set_visible(on and not console)
        if hasattr(w, "msg_pos_btn"):
            w.msg_pos_btn.set_sensitive(on)
        _clear(self.list)
        if console:
            self._refresh_console(st)
            return
        n = len(st.heard)
        row = Gtk.ListBoxRow()
        row.key = HEARD
        b = Gtk.Box(spacing=8, margin_top=6, margin_bottom=6, margin_start=6)
        b.append(Gtk.Image.new_from_icon_name("network-receive-symbolic"))
        b.append(Gtk.Label(label=f"Heard ({n})", xalign=0, hexpand=True))
        row.set_child(b)
        self.list.append(row)
        if self.view == HEARD:
            self.list.select_row(row)
        stats = getattr(w, "aprs_stats", None) or {}
        row = Gtk.ListBoxRow()
        row.key = PACKETS
        b = Gtk.Box(spacing=8, margin_top=6, margin_bottom=6, margin_start=6)
        b.append(Gtk.Image.new_from_icon_name("utilities-terminal-symbolic"))
        b.append(Gtk.Label(label=f"Packets ({len(stats.get('log', []))})", xalign=0, hexpand=True))
        row.set_child(b)
        self.list.append(row)
        if self.view == PACKETS:
            self.list.select_row(row)
        for peer, last, unread in st.conversations():
            row = Gtk.ListBoxRow()
            row.key = peer
            from ui_common import row_menu      # here: ui_common imports this module
            row_menu(row, [("Delete conversation…", lambda p=peer: self.delete_peer(p), True)])
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=4, margin_bottom=4, margin_start=6)
            top = Gtk.Label(xalign=0)
            top.set_markup(("<b>" if unread else "") + GLib.markup_escape_text(peer)
                           + (f"  •{unread}</b>" if unread else ""))
            sub = Gtk.Label(label=f"{_age(last['t'])} · {last['text']}", xalign=0,
                            ellipsize=Pango.EllipsizeMode.END)
            sub.add_css_class("caption")
            sub.add_css_class("dimmed")
            b.append(top)
            b.append(sub)
            row.set_child(b)
            self.list.append(row)
            if peer == self.view:
                self.list.select_row(row)
        if self.view == HEARD:
            self._heard()
        elif self.view == PACKETS:
            self._packets()
        else:
            self._thread()
        w._update_band_dots()

    def _refresh_console(self, st):
        """Dec 20: conversations first, in the shared row design (msg_rows); Heard and Packets under a
        RADIO caption at the bottom."""
        import msg_rows
        w = self.w
        convs = st.conversations()
        if convs:
            self.list.append(msg_rows.caption_row("APRS"))
        for peer, last, unread in convs:
            row = Gtk.ListBoxRow()
            row.key = peer
            from ui_common import row_menu      # here: ui_common imports this module
            row_menu(row, [("Delete conversation…", lambda p=peer: self.delete_peer(p), True)])
            chat = any(it.get("kind") != "pos" for it in st.thread(peer))
            row.set_child(msg_rows.body("aprs" if chat else "pos", peer, last.get("text", ""),
                                        datetime.fromtimestamp(last["t"]), bool(unread)))
            self.list.append(row)
            if peer == self.view:
                self.list.select_row(row)
        self.list.append(msg_rows.caption_row("RADIO"))
        stats = getattr(w, "aprs_stats", None) or {}
        for key, icon, label in ((HEARD, "network-receive-symbolic", f"Heard ({len(st.heard)})"),
                                 (PACKETS, "utilities-terminal-symbolic", f"Packets ({len(stats.get('log', []))})")):
            row = Gtk.ListBoxRow()
            row.key = key
            b = Gtk.Box(spacing=12, margin_top=4, margin_bottom=4, margin_start=10)
            b.append(Gtk.Image.new_from_icon_name(icon))
            b.append(Gtk.Label(label=label, xalign=0, hexpand=True, css_classes=["dimmed"]))
            row.set_child(b)
            self.list.append(row)
            if self.view == key:
                self.list.select_row(row)
        if self.view == HEARD:
            self._heard()
        elif self.view == PACKETS:
            self._packets()
        else:
            self._thread()
        w._update_band_dots()

    def _lcd_head(self, peer):
        """Console (Dec 20): the header as a slim screen -- a badge, the callsign, VHF · APRS."""
        import msg_rows
        console = getattr(self.w, "_console", False)
        (self.head.add_css_class if console else self.head.remove_css_class)("conv-lcd")
        (self.title.add_css_class if console else self.title.remove_css_class)("conv-lcd-title")
        self.badge.set_visible(console and peer is not None)
        self.tags.set_visible(console and peer is not None)
        if console and peer is not None:
            chat = any(it.get("kind") != "pos" for it in self.w.aprs_store.thread(peer))
            msg_rows.set_badge(self.badge, "aprs" if chat else "pos")
            h = self.w.aprs_store.heard.get(peer) or {}
            tags = [("VHF · APRS", "lit-green")]
            if h.get("t"):
                tags.append((_age(h["t"]).upper().replace(" AGO", ""), "dim"))
            if h.get("km") is not None:
                tags.append((f"{h['km']} KM {h['dir']}", "plain"))
            msg_rows.set_tags(self.tags, tags)
        self.sub.set_visible(not (console and peer is not None))

    def delete_peer(self, peer):
        w, st = self.w, self.w.aprs_store
        items = st.thread(peer)
        unsent = st.unsent(peer)
        box = None
        cancel = None
        if unsent:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            cancel = Gtk.CheckButton(label=f"Also cancel {len(unsent)} unsent message{'s' if len(unsent) != 1 else ''} "
                                           "(otherwise they keep retrying)")
            box.append(cancel)

        def go():
            gone = st.remove_peer(peer, keep_unsent=not (cancel and cancel.get_active()))
            w._log(f"[aprs] deleted conversation {peer} ({len(gone)} item(s))")
            if self.view == peer:
                self.view, self.peer = HEARD, None
            self.refresh()

            def undo():
                st.restore(gone)
                self.refresh()
            w.toast_undo(f"{peer} deleted", undo)
        w.ask(f"Delete the conversation with {peer}?",
              f"{len(items)} message{'s' if len(items) != 1 else ''} on this station only. Nothing is sent.",
              lambda rid: rid == "yes" and go(), [("no", "Cancel", None), ("yes", "Delete", "destructive")],
              default="no", extra=box)

    def _thread(self):
        st = self.w.aprs_store
        self.stack.set_visible_child_name("thread")
        self.compose.set_visible(bool(self.peer))
        self.clr.set_visible(bool(self.peer))
        _clear(self.thread)
        if not self.peer:
            self.title.set_label("APRS")
            self.sub.set_label("Pick a conversation or Heard -- or start one with + at the top")
            self._lcd_head(None)
            return
        h = st.heard.get(self.peer) or {}
        where = f" · {h['km']} km {h['dir']}" if h.get("km") is not None else ""
        self.title.set_label(self.peer)
        self.sub.set_label(f"VHF APRS · heard {_age(h['t'])}{where}" if h.get("t") else "VHF APRS · not heard yet")
        self._lcd_head(self.peer)
        if self.w._mail_page_showing("vhf", self.peer):
            st.mark_read(self.peer)
        warn = st.radio_ack_warning(self.peer)
        if warn:
            wl = Gtk.Label(label="⚠ " + warn, wrap=True, xalign=0, margin_bottom=4)
            wl.add_css_class("caption")
            wl.add_css_class("warning")
            self.thread.append(wl)
        for it in st.thread(self.peer):
            out = it["dir"] == "out"
            if it.get("kind") == "pos":
                self.thread.append(self._pos_line(it))
                continue
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.END if out else Gtk.Align.START,
                          margin_start=60 if out else 0, margin_end=0 if out else 60)
            box.add_css_class("card")
            box.append(Gtk.Label(label=it["text"], wrap=True, xalign=0, selectable=True, margin_top=6,
                                 margin_start=10, margin_end=10))
            meta = datetime.fromtimestamp(it["t"]).strftime("%m-%d %H:%M")
            if it.get("of"):
                meta += f"  ({it['part']}/{it['of']})"
            if out:
                meta += "  " + aprs.STATE_TEXT.get(it["state"], it["state"])
            m = Gtk.Label(label=meta, xalign=1 if out else 0, margin_bottom=6, margin_start=10, margin_end=10)
            m.add_css_class("caption")
            m.add_css_class("dimmed")
            box.append(m)
            if out and it["state"] in ("failed", "rejected", "sending", "digipeated", "held"):
                row = Gtk.Box(spacing=6, halign=Gtk.Align.END, margin_end=8, margin_bottom=6)
                if it["state"] in ("failed", "rejected"):
                    rb = Gtk.Button(label="Retry")
                    rb.connect("clicked", lambda _b, i=it["id"]: self.w.aprs_retry(i))
                    row.append(rb)
                db = Gtk.Button(label="Delete" if it["state"] in ("failed", "rejected") else "Stop and delete")
                db.add_css_class("flat")
                db.connect("clicked", lambda _b, i=it["id"]: self.w.aprs_delete(i))
                row.append(db)
                box.append(row)
            # long-press (tablet) or right-click (laptop): copy / delete
            lp = Gtk.GestureLongPress()
            lp.connect("pressed", lambda _g, _x, _y, it=it, b=box: self._menu(b, it))
            box.add_controller(lp)
            rc = Gtk.GestureClick(button=3)
            rc.connect("pressed", lambda _g, _n, _x, _y, it=it, b=box: self._menu(b, it))
            box.add_controller(rc)
            self.thread.append(box)

        def bottom():
            a = self.tsc.get_vadjustment()
            a.set_value(a.get_upper())
            return False
        GLib.idle_add(bottom)

    def _pos_line(self, it):
        """A quiet centred line: 📍 Position · DM12ab · 3.2 km NW · time · Map."""
        row = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, margin_top=2, margin_bottom=2)
        lb = Gtk.Label(label=f"{it['text']} · {datetime.fromtimestamp(it['t']).strftime('%m-%d %H:%M')}")
        lb.add_css_class("caption")
        lb.add_css_class("dimmed")
        row.append(lb)
        if it.get("lat") is not None:
            url = f"https://www.openstreetmap.org/?mlat={it['lat']:.5f}&mlon={it['lon']:.5f}#map=14/{it['lat']:.5f}/{it['lon']:.5f}"
            mb = Gtk.Button(label="Map", tooltip_text="Open on OpenStreetMap (needs internet)")
            mb.add_css_class("flat")
            mb.add_css_class("caption")
            mb.connect("clicked", lambda _b, u=url: Gtk.UriLauncher.new(u).launch(self.w.win, None, None))
            row.append(mb)
        rc = Gtk.GestureClick(button=3)
        rc.connect("pressed", lambda _g, _n, _x, _y, it=it, b=row: self._menu(b, it))
        row.add_controller(rc)
        lp = Gtk.GestureLongPress()
        lp.connect("pressed", lambda _g, _x, _y, it=it, b=row: self._menu(b, it))
        row.add_controller(lp)
        return row

    def _menu(self, widget, it):
        pop = Gtk.Popover()
        pop.set_parent(widget)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=4, margin_end=4,
                      margin_top=4, margin_bottom=4)
        sending = it["dir"] == "out" and it["state"] in ("sending", "digipeated", "held")
        items = [("Copy text", "edit-copy-symbolic",
                  lambda: Gdk.Display.get_default().get_clipboard().set(it["text"]))]
        if it["dir"] == "out" and it["state"] in ("failed", "rejected"):
            items.insert(0, ("Retry", "view-refresh-symbolic", lambda: self.w.aprs_retry(it["id"])))
        items.append(("Delete" + (" (stop sending)" if sending else ""), "user-trash-symbolic",
                      lambda: self.w.aprs_delete(it["id"])))
        for label, icon, fn in items:
            b = Gtk.Button(child=Adw.ButtonContent(icon_name=icon, label=label))
            b.add_css_class("flat")
            if label.startswith("Delete"):
                b.add_css_class("destructive-action")
            b.connect("clicked", lambda _b, fn=fn: (pop.popdown(), fn()))
            box.append(b)
        pop.set_child(box)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    def _heard(self):
        self.stack.set_visible_child_name("heard")
        self.compose.set_visible(False)
        self.title.set_label("Heard on APRS")
        self.sub.set_label("The last week -- tap ✉ to message a station")
        _clear(self.heard)
        for call, h in self.w.aprs_store.heard_list()[:200]:
            bits = [_age(h["t"]), f"{h.get('count', 1)}×"]
            if h.get("km") is not None:
                bits.append(f"{h['km']} km {h['dir']}")
            if h.get("radio_acks"):
                bits.append(f"⚠ its radio ({h['radio_acks']}) acks for it")
            if h.get("via"):
                bits.append(f"via iGate {h['via']}")
            elif h.get("path"):
                bits.append(h["path"])
            r = Adw.ActionRow(title=call, subtitle=" · ".join(bits))
            r.set_subtitle_lines(2)
            b = Gtk.Button(icon_name="mail-send-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Message")
            b.add_css_class("flat")
            b.connect("clicked", lambda _b, c=call: self.open(c))
            r.add_suffix(b)
            self.heard.append(r)

    # ------------------------------------------------------------ actions

    def open(self, peer):
        self.peer = self.view = peer
        self.w.mail_split.set_show_content(True)
        self.refresh()
        self.entry.grab_focus()

    def show_packets(self):
        self.view = PACKETS
        self.w.mail_split.set_show_content(True)
        self.refresh()

    def _packets(self):
        self.stack.set_visible_child_name("packets")
        self.compose.set_visible(False)
        self.clr.set_visible(False)
        self.title.set_label("Packets")
        self.refresh_packets()

    def _packet_lines(self):
        log = (getattr(self.w, "aprs_stats", None) or {}).get("log", [])
        q = self.pk_filter.get_text().strip().upper()
        out = []
        for e in reversed(log):
            if self.pk_mine.get_active() and not e.get("mine"):
                continue
            if q and q not in e["line"].upper():
                continue
            tag = {"rx": "RF in ", "tx": "RF out", "is": "IS out"}.get(e["dir"], e["dir"])
            out.append(f"{datetime.fromtimestamp(e['t']).strftime('%H:%M:%S')} {tag}  {e['line']}")
        return out

    def refresh_packets(self):
        if self.view != PACKETS:
            return False
        lines = self._packet_lines()
        st = getattr(self.w, "aprs_stats", None) or {}
        mins = max(1, (time.time() - st["log"][0]["t"]) / 60) if st.get("log") else 1
        rate = sum(1 for e in st.get("log", []) if e["dir"] == "rx") / mins
        self.sub.set_label(f"{len(lines)} shown · {rate:.1f} heard/min · newest first")
        self.pk_view.get_buffer().set_text("\n".join(lines) or "Nothing yet -- packets show here as they're heard "
                                                                "or sent.")
        return False

    def _copy_packets(self):
        Gdk.Display.get_default().get_clipboard().set("\n".join(self._packet_lines()))
        self.w.toast("Packets copied")

    def show_heard(self):
        self.view = HEARD
        self.w.mail_split.set_show_content(True)
        self.refresh()

    def _new(self):
        try:
            c = aprs.norm_call(self.new_e.get_text())
        except aprs.Bad as e:
            self.w.toast(str(e))
            return
        self.new_e.set_text("")
        self.open(c)

    def _count(self):
        t = self.entry.get_text()
        n = len(aprs.clean_text(t))
        parts = len(aprs.split_text(t)) if n else 0
        self.count.set_label((f"{n}" + (f" · {parts} parts" if parts > 1 else "")) if n else "")

    def _send(self):
        text = self.entry.get_text()
        if not self.peer or not aprs.clean_text(text):
            return
        if self.w.aprs_send(self.peer, text):
            self.entry.set_text("")
