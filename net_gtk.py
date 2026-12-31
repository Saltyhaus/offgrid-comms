"""
The NET tab in Messages (Dec 26): Mercury's broadcast chat. The sidebar has
what the Net is doing, Start/Stop (when it's set to start by hand), I'm here,
and the stations heard; the content pane is the one public conversation.
net_app.py runs it; net.py is the protocol.
"""
from datetime import datetime

import os
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, GObject, Gtk, Pango

import net
import net_app

PUBLIC = ("Public: everyone on this frequency can read the Net, and anyone can type any callsign. "
          "Plain text, no delivery check, nothing private.")


def _clear(box):
    c = box.get_first_child()
    while c:
        n = c.get_next_sibling()
        box.remove(c)
        c = n


class NetPanels:
    def __init__(self, w):
        self.w = w

        # ---- sidebar
        self.side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.status = Gtk.Label(xalign=0, wrap=True, margin_start=12, margin_end=12, css_classes=["caption"])
        self.side.append(self.status)
        row = Gtk.Box(spacing=6, margin_start=12, margin_end=12, homogeneous=True)
        self.go_btn = Gtk.Button(label="Start", css_classes=["suggested-action"])
        self.go_btn.connect("clicked", lambda _b: self._go())
        row.append(self.go_btn)
        self.here_btn = Gtk.Button(label="I'm here", tooltip_text="Tell every Mercury on this frequency you're "
                                   "on the Net (your callsign and frequency; the grid only if set in Systems)")
        self.here_btn.connect("clicked", lambda _b: self._here())
        row.append(self.here_btn)
        self.side.append(row)
        self.side.append(Gtk.Label(label="HEARD", xalign=0, margin_start=12, margin_top=8,
                                   css_classes=["caption", "dimmed"]))
        self.heard = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["navigation-sidebar"])
        self.heard.set_placeholder(Gtk.Label(label="No one heard yet", margin_top=12, css_classes=["dimmed"]))
        self.side.append(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.heard))
        sb = Gtk.Button(label="Net settings…", css_classes=["flat"], margin_start=12, margin_end=12,
                        margin_bottom=8)
        sb.connect("clicked", lambda _b: self._settings())
        self.side.append(sb)

        # ---- content
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        ch = Gtk.Box(spacing=8, margin_start=6, margin_end=8, margin_top=6, margin_bottom=6)
        self.back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back", valign=Gtk.Align.CENTER,
                               css_classes=["flat"])
        self.back.connect("clicked", lambda _b: self.w.mail_split.set_show_content(False))
        ch.append(self.back)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.title = Gtk.Label(label="NET", xalign=0, css_classes=["heading"])
        tb.append(self.title)
        self.sub = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["caption", "dimmed"])
        tb.append(self.sub)
        ch.append(tb)
        more = Gtk.MenuButton(icon_name="view-more-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                              tooltip_text="Save or clear the Net")
        mp = Gtk.Popover()
        mb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=4, margin_end=4, margin_top=4,
                     margin_bottom=4)
        for label, icon, fn, bad in (("Save chat…", "document-save-symbolic", self._save_chat, False),
                                     ("Clear the Net…", "user-trash-symbolic", self._clear_lines, True),
                                     ("Clear stations heard…", "edit-clear-all-symbolic", self._clear_heard, True)):
            b = Gtk.Button(child=Adw.ButtonContent(icon_name=icon, label=label), css_classes=["flat"])
            if bad:
                b.add_css_class("destructive-action")
            b.connect("clicked", lambda _b, fn=fn: (mp.popdown(), fn()))
            mb.append(b)
        mp.set_child(mb)
        more.set_popover(mp)
        ch.append(more)
        self.content.append(ch)
        note = Gtk.Label(label="⚠ " + PUBLIC, wrap=True, xalign=0, margin_start=12, margin_end=12,
                         margin_bottom=6, css_classes=["caption", "warning"])
        self.content.append(note)
        self.content.append(Gtk.Separator())
        self.tsc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.thread = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=10, margin_end=10,
                              margin_top=8, margin_bottom=8)
        self.tsc.set_child(Adw.Clamp(maximum_size=1100, tightening_threshold=900, child=self.thread))
        self.content.append(self.tsc)
        bar = Gtk.Box(spacing=6, css_classes=["compose"])
        self.entry = Gtk.Entry(hexpand=True)
        self.entry.connect("activate", lambda _e: self._send())
        self.entry.connect("changed", lambda _e: self._count())
        self.count = Gtk.Label(label="", css_classes=["caption", "dimmed"])
        self.send_btn = Gtk.Button(label="SEND", css_classes=["suggested-action"])
        self.send_btn.connect("clicked", lambda _b: self._send())
        for x in (self.entry, self.count, self.send_btn):
            bar.append(x)
        self.content.append(bar)
        self.w.mail_split.bind_property("collapsed", self.back, "visible", GObject.BindingFlags.SYNC_CREATE)
        self._shown = 0

    # ------------------------------------------------------------ state

    def showing(self):
        w = self.w
        return (getattr(w, "_band", None) == "net" and not getattr(w, "_msg_all", False)
                and w.view.get_visible_child_name() == "mail")

    def unread(self):
        st = getattr(self.w, "net_store", None)
        return st.unread if st else 0

    def refresh(self):
        w = self.w
        if not hasattr(w, "net_store"):
            net_app.setup(w)
        c = net_app.nc(w)
        on = net_app.running(w)
        self.status.set_label(net_app.status_text(w))
        manual = c.get("start") == "manual" or w._net_want is False
        can = bool(c.get("enabled")) and w.stack.mercury_running
        self.go_btn.set_visible(can and (manual or on))
        self.go_btn.set_label("Stop" if on else "Start")
        self.go_btn.set_css_classes(["destructive-action"] if on else ["suggested-action"])
        why = net_app.why_not_send(w)
        self.here_btn.set_sensitive(why is None)
        self.send_btn.set_sensitive(why is None)
        self.here_btn.set_tooltip_text(why or "Tell every Mercury on this frequency you're on the Net")
        self.sub.set_label(why or f"Mercury broadcast · as {net_app.mycall(w) or '?'}")
        self.entry.set_placeholder_text(why or f"Net line ({net.limit(net_app.mycall(w))} characters)")
        self._count()
        self._heard()
        self._lines()
        if self.showing():
            w.net_store.unread = 0

    def _heard(self):
        _clear(self.heard)
        for call, h in self.w.net_store.heard_list():
            bits = [h.get("what", "")]
            if h.get("grid"):
                bits.append(h["grid"])
            if h.get("freq_hz"):
                bits.append(f"{h['freq_hz'] / 1e6:.3f} MHz")
            if h.get("service") and h.get("service") != "chat":
                bits.append(h["service"])
            r = Adw.ActionRow(title=call, subtitle=" · ".join(b for b in bits if b) + " · " + net_app.age(h["t"]))
            b = Gtk.Button(icon_name="mail-reply-sender-symbolic", tooltip_text=f"Answer {call} on the Net",
                           valign=Gtk.Align.CENTER, css_classes=["flat"])
            b.connect("clicked", lambda _b, c=call: self._answer(c))
            r.add_suffix(b)
            self._menu_on(r, lambda wd, c=call: self._menu(wd, [
                ("Answer on the Net", "mail-reply-sender-symbolic", lambda: self._answer(c), False),
                ("Remove from heard", "list-remove-symbolic", lambda: self._forget(c), False),
                (f"Ignore {c}", "action-unavailable-symbolic", lambda: self._ignore(c), True)]))
            self.heard.append(r)

    def _lines(self):
        lines = self.w.net_store.lines
        if len(lines) == self._shown and self.thread.get_first_child() is not None:
            return
        self._shown = len(lines)
        _clear(self.thread)
        if not lines:
            self.thread.append(Gtk.Label(label="Nothing on the Net yet. Lines anyone sends on this frequency "
                                         "show up here.", wrap=True, margin_top=20, css_classes=["dimmed"]))
        me = net_app.mycall(self.w)
        home = ((self.w.cfg.get("mercury") or {}).get("peers") or [""])[0].upper()
        for it in lines[-200:]:
            out = it["dir"] == "out"
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.END if out else Gtk.Align.START,
                          margin_start=60 if out else 0, margin_end=0 if out else 60, css_classes=["card"])
            who = it.get("call") or "?"
            if not out:
                head = Gtk.Box(spacing=6, margin_top=6, margin_start=10, margin_end=10)
                head.append(Gtk.Label(label=who, xalign=0, css_classes=["caption", "heading"]))
                to = net.addressed(it["text"], [me, home])
                if to:
                    # Dec 27, to match HBlinkX: a line that starts with your call (or home's) is to you
                    head.append(Gtk.Label(label="TO YOU" if to == me.upper() else "TO HOME",
                                          css_classes=["rig-tag", "lit-amber" if to == me.upper()
                                                       else "dim"]))
                box.append(head)
            box.append(Gtk.Label(label=it["text"], wrap=True, xalign=0, selectable=True,
                                 margin_top=2 if not out else 6, margin_start=10, margin_end=10))
            meta = datetime.fromtimestamp(it["t"]).strftime("%m-%d %H:%M")
            if out:
                meta += "  sent" if who == me else f"  as {who}"
            box.append(Gtk.Label(label=meta, xalign=1 if out else 0, margin_bottom=6, margin_start=10,
                                 margin_end=10, css_classes=["caption", "dimmed"]))
            items = [("Copy text", "edit-copy-symbolic",
                      lambda it=it: Gdk.Display.get_default().get_clipboard().set(it["text"]), False)]
            if not out and it.get("call"):
                items.append(("Answer on the Net", "mail-reply-sender-symbolic",
                              lambda c=it["call"]: self._answer(c), False))
            items.append(("Delete", "user-trash-symbolic", lambda it=it: self._delete(it), True))
            if not out and it.get("call"):
                items.append((f"Ignore {it['call']}", "action-unavailable-symbolic",
                              lambda c=it["call"]: self._ignore(c), True))
            self._menu_on(box, lambda wd, items=items: self._menu(wd, items))
            self.thread.append(box)

        def bottom():
            a = self.tsc.get_vadjustment()
            a.set_value(a.get_upper())
            return False
        GLib.idle_add(bottom)

    def _count(self):
        me = net_app.mycall(self.w)
        n = len(net.clean_text(self.entry.get_text()))
        lim = net.limit(me)
        self.count.set_label(f"{n}/{lim}" if n else "")
        (self.count.add_css_class if n > lim else self.count.remove_css_class)("error")

    # ------------------------------------------------------------ menus

    @staticmethod
    def _menu_on(widget, open_menu):
        """Long-press (tablet) or right-click (laptop)."""
        lp = Gtk.GestureLongPress()
        lp.connect("pressed", lambda _g, _x, _y: open_menu(widget))
        widget.add_controller(lp)
        rc = Gtk.GestureClick(button=3)
        rc.connect("pressed", lambda _g, _n, _x, _y: open_menu(widget))
        widget.add_controller(rc)

    def _menu(self, widget, items):
        pop = Gtk.Popover()
        pop.set_parent(widget)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=4, margin_end=4,
                      margin_top=4, margin_bottom=4)
        for label, icon, fn, bad in items:
            b = Gtk.Button(child=Adw.ButtonContent(icon_name=icon, label=label), css_classes=["flat"])
            if bad:
                b.add_css_class("destructive-action")
            b.connect("clicked", lambda _b, fn=fn: (pop.popdown(), fn()))
            box.append(b)
        pop.set_child(box)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    # ------------------------------------------------------------ managing

    def _changed(self, note):
        st = self.w.net_store
        st.save()
        self.w._log(f"[net] {note}")
        self._shown = -1
        self.refresh()

    def _delete(self, it):
        self.w.net_store.delete_line(it)
        self._changed("deleted a line")

    def _forget(self, call):
        self.w.net_store.forget(call)
        self._changed(f"{call} taken off heard")

    def _ignore(self, call):
        self.w.confirm(f"Ignore {call}?",
                       f"Hides {call}'s Net lines and takes it off heard, on this station only -- they're still "
                       "on the air. Undo it in Systems > The Net.",
                       lambda: net_app.ignore(self.w, call), yes="Ignore", destructive=True)

    def _clear_lines(self):
        n = len(self.w.net_store.lines)
        if not n:
            self.w.toast("The Net is empty already")
            return
        self.w.confirm("Clear the Net?", f"Deletes all {n} lines on this station. Save chat first to keep "
                       "them.", lambda: (self.w.net_store.clear_lines(), self._changed("cleared the Net")),
                       yes="Clear", destructive=True)

    def _clear_heard(self):
        self.w.confirm("Clear stations heard?", "They come back as they're heard again.",
                       lambda: (self.w.net_store.clear_heard(), self._changed("cleared stations heard")),
                       yes="Clear", destructive=True)

    def _save_chat(self):
        st = self.w.net_store
        if not st.lines:
            self.w.toast("Nothing on the Net to save")
            return
        dlg = Gtk.FileDialog(title="Save the Net",
                             initial_name=f"net-{time.strftime('%Y-%m-%d')}.txt")

        def saved(d, res):
            try:
                path = d.save_finish(res).get_path()
            except GLib.Error:
                return
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(st.export_text(f"The Net, as heard by {net_app.mycall(self.w) or 'this station'}"))
            except OSError as e:
                self.w.alert("Not saved", str(e))
                return
            self.w._log(f"[net] saved {len(st.lines)} lines to {path}")
            self.w.toast(f"Saved to {os.path.basename(path)}")
        dlg.save(self.w.win, None, saved)

    # ------------------------------------------------------------ actions

    def _go(self):
        if net_app.running(self.w):
            net_app.stop_by_hand(self.w)
        else:
            net_app.start_by_hand(self.w)
        self.refresh()

    def _send(self):
        ok, msg = net_app.send(self.w, self.entry.get_text())
        if ok:
            self.entry.set_text("")
        else:
            self.w.toast(msg)

    def _here(self):
        ok, msg = net_app.here(self.w)
        self.w.toast(msg)

    def _answer(self, call):
        t = self.entry.get_text()
        if not t.startswith(call):
            self.entry.set_text(f"{call} {t}".rstrip() + " ")
        self.entry.grab_focus()
        self.entry.set_position(-1)
        self.w.mail_split.set_show_content(True)

    def _settings(self):
        sp = getattr(self.w, "systems", None)
        if sp is not None:
            self.w.view.set_visible_child_name("systems")
            sp.open_section("net")
