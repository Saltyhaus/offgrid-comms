"""
Systems > Radios and TNCs > Interfaces (Dec 21): your Digirigs, cables and LiNK500s, set up once by
name. A radio picks one in Radio profiles; the same box can serve any radio (one at a time).
"""

import copy
import threading

from gi.repository import Adw, GLib, Gtk

import config as cfgmod
import iface_profiles as ip
import radio_devices as rd
import radio_iface as ri


class InterfacesWindow:
    def __init__(self, w):
        self.w = w
        self.ports, self.cards = [], []
        ip.migrate(w.cfg)
        self.win = Adw.Window(transient_for=w.win, modal=True, title="Interfaces",
                              default_width=600, default_height=760)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self.scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scroller.set_child(Gtk.Label(label="Looking for what's plugged in…", margin_top=40))
        tv.set_content(self.scroller)
        self.win.set_content(tv)
        self.win.present()
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self):
        ports, cards = rd.serial_ports(), rd.sound_cards()
        try:
            l5 = ip.find_link500(cards=cards)
        except Exception:          # noqa: BLE001 -- detection never stops the window
            l5 = []
        GLib.idle_add(self._scanned, ports, cards, l5)

    def _scanned(self, ports, cards, l5):
        self.ports, self.cards, self.l5 = ports, cards, l5
        self.build()

    # ------------------------------------------------------------ layout

    def build(self):
        page = Adw.PreferencesPage()
        profs = ip.profiles(self.w.cfg)
        g = Adw.PreferencesGroup(
            title="Your interfaces",
            description="The boxes and cables between a radio and this computer, set up once. Pick one for a "
                        "radio in Radio profiles -- a change here changes it for every radio that uses it.")
        if not profs:
            g.add(Adw.ActionRow(title="None yet", subtitle="Add one below, or plug it in and press Find"))
        self.forms = {}
        for name, prof in profs.items():
            g.add(self._row(name, prof))
        page.add(g)

        g = Adw.PreferencesGroup(title="Add")
        found = [f for f in (self.l5 or []) if not any(p.get("device") == f["device"] for p in profs.values())]
        for f in found:
            r = Adw.ActionRow(title="LiNK500 plugged in",
                              subtitle=f"CAT on {rd.friendly_port(f['device'])}" +
                                       (f" · sound card {ri.card_id(f['card'])}" if f["card"] else "") +
                                       " · PTT over CAT, RTS and DTR held off")
            r.set_subtitle_lines(0)
            b = Gtk.Button(label="Add it", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
            b.connect("clicked", lambda _b, f=f: self.add_found(f))
            r.add_suffix(b)
            g.add(r)
        self.new_type = Adw.ComboRow(title="Type", model=Gtk.StringList.new([lb for _i, lb, _d, _n in ri.PRESETS]))
        g.add(self.new_type)
        self.new_name = Adw.EntryRow(title="Name (blank = the type's)")
        g.add(self.new_name)
        bar = Gtk.Box(spacing=8, margin_top=8)
        add = Gtk.Button(label="Add", css_classes=["suggested-action"])
        add.connect("clicked", lambda _b: self.add_new())
        bar.append(add)
        find = Gtk.Button(label="Find plugged in")
        find.connect("clicked", lambda _b: (self.scroller.set_child(Gtk.Label(label="Looking…", margin_top=40)),
                                            threading.Thread(target=self._scan, daemon=True).start()))
        bar.append(find)
        g.add(bar)
        page.add(g)
        self.scroller.set_child(page)

    def _row(self, name, prof):
        here = ip.plugged(prof, self.ports)
        ex = Adw.ExpanderRow(title=name, subtitle=ip.summary(name, prof, self.w.cfg))
        dot = Gtk.Label(label="PLUGGED IN" if here else "NOT HERE", valign=Gtk.Align.CENTER,
                        css_classes=["rig-tag", "lit-green" if here else "dim"])
        ex.add_suffix(dot)
        f = {"prof": copy.deepcopy(prof)}
        note = Adw.ActionRow(title=ri.LABELS.get(prof.get("type"), "Custom"),
                             subtitle=ri.NOTES.get(prof.get("type"), ""))
        note.set_subtitle_lines(0)
        note.add_css_class("dim-label")
        ex.add_row(note)

        f["port_opts"] = [("", "None (audio only)")] + list(self.ports)
        cur = prof.get("device") or ""
        if cur and cur not in [p for p, _n in f["port_opts"]]:
            f["port_opts"].insert(1, (cur, f"{rd.friendly_port(cur)} · not plugged in"))
        f["port"] = Adw.ComboRow(title="CAT serial port",
                                 model=Gtk.StringList.new([n for _p, n in f["port_opts"]]),
                                 selected=next((i for i, (p, _n) in enumerate(f["port_opts"]) if p == cur), 0))
        ex.add_row(f["port"])
        f["card_opts"] = [("", "Default sound card")] + ri.label_cards(self.cards)
        cc = prof.get("mercury_audio") or ""
        if cc and cc not in [a for a, _n in f["card_opts"]]:
            f["card_opts"].insert(1, (cc, f"{ri.card_id(cc)} · not plugged in"))
        f["card"] = Adw.ComboRow(title="Sound card", model=Gtk.StringList.new([n for _a, n in f["card_opts"]]),
                                 selected=next((i for i, (a, _n) in enumerate(f["card_opts"]) if a == cc), 0))
        ex.add_row(f["card"])
        f["ptt"] = Adw.ComboRow(title="PTT", model=Gtk.StringList.new([lb for _k, lb in ri.PTTS]),
                                selected=next((i for i, (k, _l) in enumerate(ri.PTTS)
                                               if k == (prof.get("ptt") or "cat")), 0))
        ex.add_row(f["ptt"])
        for k, title in (("rts", "RTS at rest"), ("dtr", "DTR at rest")):
            f[k] = Adw.ComboRow(title=title, model=Gtk.StringList.new([lb for _v, lb in ri.LINE_STATES]),
                                selected=next((i for i, (v, _l) in enumerate(ri.LINE_STATES)
                                               if v == (prof.get(k) or "")), 0))
            ex.add_row(f[k])
        more = Adw.ActionRow(title="Handshake, stop bits, Hamlib settings, PTT on another port",
                             subtitle="In Radio profiles, from a radio that uses it -- with Test CAT and Test PTT")
        more.set_subtitle_lines(0)
        more.add_css_class("dim-label")
        ex.add_row(more)

        bar = Gtk.Box(spacing=8, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        rn = Gtk.Button(label="Rename…")
        rn.connect("clicked", lambda _b: self.rename(name))
        bar.append(rn)
        rm = Gtk.Button(label="Remove", css_classes=["destructive-action"])
        rm.connect("clicked", lambda _b: self.remove(name))
        bar.append(rm)
        bar.append(Gtk.Box(hexpand=True))
        sv = Gtk.Button(label="Save", css_classes=["suggested-action"])
        sv.connect("clicked", lambda _b: self.save(name))
        bar.append(sv)
        ex.add_row(bar)
        self.forms[name] = f
        return ex

    # ------------------------------------------------------------ actions

    def _commit(self, keys=("iface_profiles", "radios")):
        cfgmod.save_config(self.w.cfg, changed=list(keys))

    def save(self, name):
        f = self.forms[name]
        p = dict(f["prof"])
        p["device"] = f["port_opts"][f["port"].get_selected()][0]
        p["mercury_audio"] = f["card_opts"][f["card"].get_selected()][0] or None
        p["ptt"] = ri.PTTS[f["ptt"].get_selected()][0]
        for k in ("rts", "dtr"):
            p[k] = ri.LINE_STATES[f[k].get_selected()][0]
        if p["ptt"] == "cm108" and not p["mercury_audio"]:
            self.w.alert("Not saved", "CM108 PTT keys from the sound card's own GPIO: pick the sound card")
            return
        ip.save_profile(self.w.cfg, name, p)
        self._commit()
        u = ip.users(self.w.cfg, name)
        self.w._log(f"[ui] interface {name} saved" + (f" (used by {', '.join(u)})" if u else ""))
        self.w.toast(f"{name} saved" + (" -- applies the next time HF starts" if u else ""))
        self.build()

    def add_found(self, found):
        name = ip.free_name(self.w.cfg, "LiNK500")
        ip.profiles(self.w.cfg)[name] = ip.link500_profile(found)
        self._commit(("iface_profiles",))
        self.w._log(f"[ui] interface {name} added: CAT {found['device']}, sound card {found['card'] or 'none'}")
        self.w.toast(f"{name} added -- pick it for a radio in Radio profiles")
        self.build()

    def add_new(self):
        t = ri.IDS[self.new_type.get_selected()]
        name = " ".join(self.new_name.get_text().split()) or ip.free_name(self.w.cfg, ip._base_name(t, "Radio"))
        if name in ip.profiles(self.w.cfg):
            self.w.alert("Not added", f"There's already an interface called {name}")
            return
        prof = ip.blank(t)
        if t == "link500" and self.l5:
            prof = ip.link500_profile(self.l5[0])
        ip.profiles(self.w.cfg)[name] = prof
        self._commit(("iface_profiles",))
        self.w.toast(f"{name} added -- open it to pick its port and sound card")
        self.build()

    def rename(self, name):
        e = Adw.EntryRow(title="New name")
        e.set_text(name)
        lb = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        lb.append(e)

        def go(rid):
            if rid != "ok":
                return
            try:
                ip.rename(self.w.cfg, name, e.get_text())
            except ValueError as err:
                self.w.alert("Not renamed", str(err).capitalize())
                return
            self._commit()
            self.build()
        self.w.ask(f"Rename {name}", "", go, [("cancel", "Cancel", None), ("ok", "Rename", "suggested")],
                   default="ok", extra=lb)

    def remove(self, name):
        try:
            u = ip.users(self.w.cfg, name)
            if u:
                raise ValueError(f"{', '.join(u)} use{'s' if len(u) == 1 else ''} it -- pick another interface "
                                 "in Radio profiles first")
        except ValueError as err:
            self.w.alert("Can't remove", str(err))
            return

        def go():
            ip.remove(self.w.cfg, name)
            self._commit(("iface_profiles",))
            self.build()
        self.w.confirm(f"Remove {name}?", "Only the profile goes -- nothing on the box changes.", go,
                       yes="Remove", destructive=True)


def open_window(w):
    return InterfacesWindow(w)
