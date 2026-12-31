"""The Check radio window: radio_check.items() as a list with a light per row."""

import threading

from gi.repository import Adw, GLib, Gtk

import radio_check
from ui_common import Light


def show(w, radio):
    if not radio:
        w.toast("Pick a radio first")
        return None
    win = Adw.Window(transient_for=w.win, modal=True, title=f"Check {radio}", default_width=480,
                     default_height=420)
    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    again = Gtk.Button(label="Check again")
    hb.pack_start(again)
    tv.add_top_bar(hb)
    page = Adw.PreferencesPage()
    group = Adw.PreferencesGroup(title=radio, description="Checking…")
    page.add(group)
    tv.set_content(page)
    win.set_content(tv)
    rows = []

    def fill(items):
        for r in rows:
            group.remove(r)
        rows.clear()
        bad = 0
        for it in items:
            row = Adw.ActionRow(title=it["what"], subtitle=GLib.markup_escape_text(it["detail"]),
                                subtitle_lines=0)
            colour = {True: "green", False: "red", None: "gray"}[it["ok"]]
            bad += it["ok"] is False
            row.add_prefix(Light(colour))
            group.add(row)
            rows.append(row)
        group.set_description("All good" if not bad else f"{bad} thing{'s' if bad != 1 else ''} to fix")
        again.set_sensitive(True)
        win.items = items                       # for the tests

    def run():
        again.set_sensitive(False)
        group.set_description("Checking…")
        st = w.stack
        rc = w.cfg["radios"].get(radio) or {}
        from systems_page import port_open
        up = port_open(rc.get("rigctld_port", 4532))
        cmd = st.mercury.cmd if (st.mercury_running and getattr(st, "rigctld_radio", None) == radio) else None

        def work():
            try:
                items = radio_check.items(w.cfg, radio, rigctld_up=up, mercury_cmd=cmd)
            except Exception as e:                       # never leave the window spinning
                items = [{"what": "Check", "ok": False, "detail": str(e)}]
            GLib.idle_add(lambda: (fill(items), False)[1])
        threading.Thread(target=work, daemon=True).start()

    again.connect("clicked", lambda _b: run())
    win.present()
    run()
    return win
