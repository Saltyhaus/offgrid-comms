"""
Radio profiles: the radios in config.json ("radios"), shown and edited
with pick-lists of what's actually plugged in -- serial ports by their
stable /dev/serial/by-id name, sound cards by card name, rigs from
Hamlib's own list. Opened from Systems.
"""

import threading

from gi.repository import Adw, GLib, Gtk

import copy
import os
import time

import config as cfgmod
import iface_profiles as ip
import radio_devices as rd
import radio_iface as ri
import rig_search

BAUDS = [4800, 9600, 19200, 38400, 57600, 115200]


class ProfilesWindow:
    def __init__(self, w):
        self.w = w
        self.ports, self.cards, self.rigs = [], [], []
        ip.migrate(w.cfg)
        self.profs = copy.deepcopy(ip.profiles(w.cfg))    # interface profiles, edited here until Save
        self.win = Adw.Window(transient_for=w.win, modal=True, title="Radio profiles",
                              default_width=600, default_height=780)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self.scroller = Gtk.ScrolledWindow(vexpand=True)
        self.scroller.set_child(Gtk.Label(label="Looking for radios and sound cards…", margin_top=40))
        tv.set_content(self.scroller)
        self.win.set_content(tv)
        self.win.present()
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self):
        ports, cards, rigs = rd.serial_ports(), rd.sound_cards(), rd.rig_list()
        GLib.idle_add(self._scanned, ports, cards, rigs)

    def _scanned(self, ports, cards, rigs):
        self.ports, self.cards, self.rigs = ports, cards, rigs
        self.build()

    # ------------------------------------------------------------ layout

    def build(self):
        page = Adw.PreferencesPage()
        radios = self.w.cfg["radios"]
        g = Adw.PreferencesGroup(
            title="Radios",
            description="Ports and sound cards are picked by name, so a radio keeps working after moving to "
                        "another USB socket. Changes apply the next time HF starts.")
        self.forms = {}
        for name, rc in radios.items():
            g.add(self._radio_row(name, rc))
        page.add(g)

        g = Adw.PreferencesGroup(title="Add a radio",
                                 description="Pick its rig (type to search), then its port and sound card.")
        if self.rigs:
            self.add_rig = rig_search.RigRow(self.rigs, placeholder="Pick the rig… (tap to search)")
        else:
            self.add_rig = Adw.EntryRow(title="Hamlib model number (rigctl -l)")
        g.add(self.add_rig)
        self.new_name = Adw.EntryRow(title="Name (blank = the rig's)", show_apply_button=True)
        self.new_name.connect("apply", lambda _r: self.add_radio())
        g.add(self.new_name)
        ab = Gtk.Button(label="Add", halign=Gtk.Align.START, margin_top=8)
        ab.add_css_class("suggested-action")
        ab.connect("clicked", lambda _b: self.add_radio())
        g.add(ab)
        page.add(g)
        self.scroller.set_child(page)

    def _summary(self, name, rc):
        model = next((t for n, t in self.rigs if n == rc.get("hamlib_model")), f"Hamlib {rc.get('hamlib_model')}")
        dev = rc.get("device") or ""
        plugged = dev and any(p == dev for p, _f in self.ports)
        return f"{model} · {'plugged in' if plugged else 'not plugged in'}"

    def _radio_row(self, name, rc):
        ex = Adw.ExpanderRow(title=name, subtitle=self._summary(name, rc))
        if name == self.w._radio:
            lbl = Gtk.Label(label="In use", valign=Gtk.Align.CENTER)
            lbl.add_css_class("accent")
            ex.add_suffix(lbl)
        else:
            b = Gtk.Button(label="Use", valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b: self.use(name))
            ex.add_suffix(b)
        f = {}

        if self.rigs:
            f["model"] = rig_search.RigRow(self.rigs, current=rc.get("hamlib_model"),
                                           placeholder=f"Hamlib {rc.get('hamlib_model')} (not in this computer's list)")
        else:
            f["model"] = Adw.EntryRow(title="Hamlib model number (rigctl -l)")
            f["model"].set_text(str(rc.get("hamlib_model") or ""))
        ex.add_row(f["model"])
        if rc.get("hamlib_model") == 2050:          # Hamlib's one Lab599 model: which radio it really is
            f["lab599"] = Adw.ComboRow(title="Lab599 model", subtitle="TX-500MP: band buttons, tuner and SWR",
                                       model=Gtk.StringList.new(["TX-500 (Discovery, Pro, Altai)", "TX-500MP"]),
                                       selected=1 if rc.get("lab599") == "mp" else 0)
            ex.add_row(f["lab599"])

        work = copy.deepcopy(rc)                   # the form works on a copy until Save
        ri.migrate(work)
        f["work"] = work
        # Dec 21: the interface is one of your interface profiles (Systems > Interfaces) -- the box or
        # cable, set up once; the rows below edit that profile, for every radio that uses it
        f["iface"] = Adw.ComboRow(title="Interface", subtitle="The box or cable this radio is on")
        ex.add_row(f["iface"])
        f["note"] = Adw.ActionRow(title="")
        f["note"].set_subtitle_lines(0)
        f["note"].add_css_class("dim-label")
        ex.add_row(f["note"])

        f["port_opts"] = [(p, n) for p, n in self.ports]
        f["port"] = Adw.ComboRow(title="CAT serial port", model=Gtk.StringList.new([]))
        ex.add_row(f["port"])
        f["path"] = Adw.EntryRow(title="…or type a path (e.g. /dev/ttyUSB0, /dev/rfcomm0)")
        ex.add_row(f["path"])

        f["baud"] = Adw.ComboRow(title="Speed", model=Gtk.StringList.new([str(b) for b in BAUDS]))
        ex.add_row(f["baud"])

        f["card_opts"] = [("", "Default sound card (mercury.audio_device)")] + ri.label_cards(self.cards)
        f["card"] = Adw.ComboRow(title="Sound card", model=Gtk.StringList.new([]))
        ex.add_row(f["card"])

        f["ptt"] = Adw.ComboRow(title="PTT", model=Gtk.StringList.new([lb for _k, lb in ri.PTTS]))
        ex.add_row(f["ptt"])
        f["ptt_port_opts"] = [("", "The CAT port")] + [(p, n) for p, n in self.ports]
        f["ptt_port"] = Adw.ComboRow(title="PTT line on", model=Gtk.StringList.new([]))
        ex.add_row(f["ptt_port"])
        f["cm108"] = Adw.ActionRow(title="CM108 PTT")
        f["cm108"].set_subtitle_lines(0)
        ex.add_row(f["cm108"])
        f["rts"] = Adw.ComboRow(title="RTS at rest", model=Gtk.StringList.new([lb for _v, lb in ri.LINE_STATES]))
        ex.add_row(f["rts"])
        f["dtr"] = Adw.ComboRow(title="DTR at rest", model=Gtk.StringList.new([lb for _v, lb in ri.LINE_STATES]))
        ex.add_row(f["dtr"])

        adv = Adw.ExpanderRow(title="Advanced", subtitle="Handshake, stop bits, other Hamlib settings")
        f["handshake"] = Adw.ComboRow(title="Handshake", model=Gtk.StringList.new([lb for _v, lb in ri.HANDSHAKES]))
        adv.add_row(f["handshake"])
        f["stop_bits"] = Adw.ComboRow(title="Stop bits", model=Gtk.StringList.new([lb for _v, lb in ri.STOP_BITS]))
        adv.add_row(f["stop_bits"])
        f["conf"] = Adw.EntryRow(title="Other Hamlib settings (key=value,key=value)")
        adv.add_row(f["conf"])
        ex.add_row(adv)
        mode = Adw.ActionRow(title="Mode and TX audio source",
                             subtitle="Set by the radio's DATA and VOICE setups (Radio settings > SETUPS), "
                                      "not here.")
        mode.set_subtitle_lines(0)
        mode.add_css_class("dim-label")
        ex.add_row(mode)

        self.forms[name] = f
        self._fill_iface_combo(name)
        self._fill_iface(name)
        f["iface"].connect("notify::selected", lambda *_a: self._iface_picked(name))
        for k in ("ptt", "card"):
            f[k].connect("notify::selected", lambda *_a: self._shown(name))

        f["rigport"] = Adw.SpinRow.new_with_range(1024, 65535, 1)
        f["rigport"].set_title("Rig control port (rigctld)")
        f["rigport"].set_value(int(rc.get("rigctld_port") or 4532))
        ex.add_row(f["rigport"])

        bar = Gtk.Box(spacing=8, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        for label, cb in (("Test CAT", lambda _b: self.test_cat(name)),
                          ("Test PTT", lambda _b: self.test_ptt(name)),
                          ("Test tone", lambda _b: self.w.open_level_check())):
            btn = Gtk.Button(label=label)
            btn.connect("clicked", cb)
            bar.append(btn)
        spacer = Gtk.Box(hexpand=True)
        bar.append(spacer)
        if name != self.w._radio:
            rm = Gtk.Button(label="Remove")
            rm.add_css_class("destructive-action")
            rm.connect("clicked", lambda _b: self.remove(name))
            bar.append(rm)
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda _b: self.save(name))
        bar.append(save)
        ex.add_row(bar)
        return ex

    # ------------------------------------------------------------ the interface rows

    @staticmethod
    def _combo(row, opts, value, missing):
        """Fill a ComboRow from [(value, label)], adding the saved value if it isn't plugged in."""
        opts = list(opts)
        if value and value not in [v for v, _n in opts]:
            opts.insert(0 if not opts or opts[0][0] else 1, (value, missing(value)))
        if not opts:
            opts = [("", "Nothing plugged in")]
        row.set_model(Gtk.StringList.new([n for _v, n in opts]))
        row.set_selected(next((i for i, (v, _n) in enumerate(opts) if v == value), 0))
        return opts

    @staticmethod
    def _pick(row, opts, value):
        row.set_selected(next((i for i, (v, _l) in enumerate(opts) if v == (value or "")), 0))

    def _iface_names(self):
        return list(self.profs)

    def _fill_iface_combo(self, name):
        f = self.forms[name]
        names = self._iface_names()
        f["iface_names"] = names
        f["iface"].set_model(Gtk.StringList.new(names + ["New interface…"]))
        cur = f["work"].get("iface_profile")
        f["iface"].set_selected(names.index(cur) if cur in names else len(names))

    def _fill_iface(self, name):
        f = self.forms[name]
        work = f["work"]
        prof = work.get("iface_profile")
        others = [r for r, rc in self.w.cfg["radios"].items() if r != name and rc.get("iface_profile") == prof]
        f["note"].set_title(ri.LABELS.get(work.get("interface"), "Custom") +
                            (f" · also on {', '.join(others)}" if others else ""))
        f["note"].set_subtitle(ri.NOTES.get(work.get("interface"), "") +
                               ("\nChanges here change it for them too." if others else ""))
        cur = work.get("device") or ""
        f["port_show"] = self._combo(f["port"], f["port_opts"], cur,
                                     lambda v: f"{rd.friendly_port(v)} · not plugged in")
        f["path"].set_text(cur if cur and cur not in [p for p, _n in self.ports] else "")
        b = int(work.get("baud") or 38400)
        f["baud"].set_selected(BAUDS.index(b) if b in BAUDS else BAUDS.index(38400))
        f["card_show"] = self._combo(f["card"], f["card_opts"], work.get("mercury_audio") or "",
                                     lambda v: f"{v} · not plugged in")
        self._pick(f["ptt"], ri.PTTS, work.get("ptt") or "cat")
        pp = work.get("ptt_port") or ""
        f["ptt_port_show"] = self._combo(f["ptt_port"], f["ptt_port_opts"], "" if pp == "auto" else pp,
                                         lambda v: f"{rd.friendly_port(v)} · not plugged in")
        for k, opts in (("rts", ri.LINE_STATES), ("dtr", ri.LINE_STATES), ("handshake", ri.HANDSHAKES),
                        ("stop_bits", ri.STOP_BITS)):
            v = work.get(k) or ""
            f[k + "_opts"] = self._combo(f[k], opts, v, lambda x: x)   # a value Hamlib knows that the list doesn't
        f["conf"].set_text(work.get("hamlib_conf") or "")
        self._shown(name)

    def _shown(self, name):
        """Only the rows that matter for this PTT method."""
        f = self.forms[name]
        ptt = ri.PTTS[min(f["ptt"].get_selected(), len(ri.PTTS) - 1)][0]
        f["ptt_port"].set_visible(ptt in ("rts", "dtr"))
        f["rts"].set_visible(ptt != "rts")
        f["dtr"].set_visible(ptt != "dtr")
        f["cm108"].set_visible(ptt == "cm108")
        if ptt == "cm108":
            i = f["card"].get_selected()
            card = f["card_show"][i][0] if i < len(f["card_show"]) else ""
            dev = ri.cm108_for_card(card)
            ok, why = ri.cm108_access(dev)
            f["cm108"].set_subtitle(
                ("Pick the sound card above: its own PTT is found with it." if not card else
                 f"Keys {dev} (GPIO3), found with the sound card." if ok else
                 why + (" -- Test PTT offers to set it up." if dev else "")))

    def _iface_picked(self, name):
        """Picked in the Interface list. The rest waits for GTK to finish the pick: refilling that
        same list from inside its own notify::selected crashed the app on every switch (Dec 26)."""
        if getattr(self, "_filling", False):
            return
        GLib.idle_add(self._iface_switch, name)

    def _iface_switch(self, name):
        self._iface_switch_now(name)
        return False

    def _iface_switch_now(self, name):
        f = self.forms[name]
        i = f["iface"].get_selected()
        names = f.get("iface_names") or []
        old = f["work"].get("iface_profile")
        if i >= len(names):                           # New interface…
            self._new_iface(name)
            return
        new = names[i]
        if new == old:
            return
        try:
            self._take(name)                          # what's in the form now stays with the old interface
            if old in self.profs:
                self.profs[old].update({k: copy.deepcopy(f["work"].get(k)) for k in ip.KEYS})
        except ValueError:
            pass
        self._load_profile(name, new)

    def _load_profile(self, name, pname):
        f = self.forms[name]
        prof = self.profs[pname]
        for k in ip.KEYS:
            if k in prof:
                f["work"][k] = copy.deepcopy(prof[k])
        f["work"]["interface"] = prof.get("type") or "custom"
        f["work"]["iface_profile"] = pname
        self._filling = True
        try:
            self._fill_iface_combo(name)
        finally:
            self._filling = False
        self._fill_iface(name)

    def _new_iface(self, name):
        """A new interface profile from a type (and, for a LiNK500 plugged in, what it found)."""
        f = self.forms[name]
        types = Gtk.DropDown(model=Gtk.StringList.new([lb for _i, lb, _d, _n in ri.PRESETS]))
        nm = Adw.EntryRow(title="Name")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(types)
        lb = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        lb.append(nm)
        box.append(lb)

        def picked(*_a):
            t = ri.IDS[types.get_selected()]
            if not nm.get_text().strip() or getattr(nm, "_auto", False):
                nm.set_text(ip.free_name({"iface_profiles": self.profs}, ip._base_name(t, name)))
                nm._auto = True
        types.connect("notify::selected", picked)
        picked()

        def go(rid):
            if rid != "add":
                self._filling = True
                try:
                    self._fill_iface_combo(name)
                finally:
                    self._filling = False
                return
            t = ri.IDS[types.get_selected()]
            pname = " ".join(nm.get_text().split()) or ip.free_name({"iface_profiles": self.profs}, t)
            if pname in self.profs:
                self.w.alert("Not added", f"There's already an interface called {pname}")
                return
            prof = ip.blank(t)
            if t == "link500":
                found = ip.find_link500(cards=self.cards)
                if found:
                    prof = ip.link500_profile(found[0])
            self.profs[pname] = prof
            self._load_profile(name, pname)
        self.w.ask("New interface", "A box or cable set up once, by name -- any radio can use it.", go,
                   [("cancel", "Cancel", None), ("add", "Add", "suggested")], default="add", extra=box)

    def _take(self, name):
        """The interface rows into the form's working copy."""
        f = self.forms[name]
        work = f["work"]
        typed = f["path"].get_text().strip()
        i = f["port"].get_selected()
        if typed:
            work["device"] = typed
        elif i < len(f["port_show"]):
            work["device"] = f["port_show"][i][0]
        work["baud"] = BAUDS[min(f["baud"].get_selected(), len(BAUDS) - 1)]
        i = f["card"].get_selected()
        if i < len(f["card_show"]):
            work["mercury_audio"] = f["card_show"][i][0] or None
        work["ptt"] = ri.PTTS[min(f["ptt"].get_selected(), len(ri.PTTS) - 1)][0]
        i = f["ptt_port"].get_selected()
        work["ptt_port"] = f["ptt_port_show"][i][0] if work["ptt"] in ("rts", "dtr") and \
            i < len(f["ptt_port_show"]) else ("auto" if work["ptt"] == "cm108" else "")
        for k in ("rts", "dtr", "handshake", "stop_bits"):
            opts = f[k + "_opts"]
            work[k] = opts[min(f[k].get_selected(), len(opts) - 1)][0]
        conf = f["conf"].get_text().strip()
        bad = [p for p in conf.split(",") if p.strip() and "=" not in p]
        if bad:
            raise ValueError(f"other Hamlib settings are key=value pairs, comma-separated ({bad[0].strip()!r})")
        work["hamlib_conf"] = ",".join(f"{k}={v}" for k, v in ri._parse_conf(conf))
        if work["ptt"] == "cm108" and not work.get("mercury_audio"):
            raise ValueError("CM108 PTT keys from the sound card's own GPIO: pick the sound card")
        work.setdefault("interfaces", {})[work.get("interface") or "custom"] = ri.snapshot(work)
        pname = work.get("iface_profile")
        if pname in getattr(self, "profs", {}):
            self.profs[pname].update({k: copy.deepcopy(work.get(k)) for k in ip.KEYS})
            self.profs[pname]["type"] = work.get("interface") or "custom"
        return work

    # ------------------------------------------------------------ actions

    def _read_form(self, name):
        f = self.forms[name]
        rc = copy.deepcopy(self._take(name))
        if isinstance(f["model"], rig_search.RigRow):
            if f["model"].model is not None and f["model"].model != rc.get("hamlib_model"):
                rc["rigctld_extra_args"] = []           # the old rig's options don't fit the new one
                rc.update(handshake="", stop_bits="", hamlib_conf="")
                rd.tune(rc, f["model"].model)
                ri.migrate(rc)                          # the new rig's known serial settings, into their rows
        else:
            try:
                rc["hamlib_model"] = int(f["model"].get_text().strip())
            except ValueError:
                raise ValueError("the Hamlib model has to be a number (see rigctl -l)")
        if "lab599" in f and rc.get("hamlib_model") == 2050:
            if f["lab599"].get_selected() == 1:
                rc["lab599"] = "mp"
            else:
                rc.pop("lab599", None)
        port = int(f["rigport"].get_value())
        clash = [n for n, r in self.w.cfg["radios"].items() if n != name and int(r.get("rigctld_port") or 0) == port]
        if clash:
            raise ValueError(f"rig control port {port} is already {clash[0]}'s")
        rc["rigctld_port"] = port
        return rc

    def save(self, name):
        try:
            rc = self._read_form(name)
        except ValueError as e:
            self.w.alert("Not saved", str(e).capitalize())
            return
        self.w.cfg["radios"][name] = rc
        # the interface profiles as edited here; every radio on the same box follows
        ip.profiles(self.w.cfg).update(copy.deepcopy(self.profs))
        if rc.get("iface_profile"):
            ip.store(self.w.cfg, name)
        cfgmod.save_config(self.w.cfg, changed=["radios", "iface_profiles"])
        self.w._log(f"[ui] radio profile {name} saved")
        busy = self.w.stack.mercury_running or self.w.stack.modem73_running or self.w._lent
        self.w.toast(f"{name} saved" + (" -- applies the next time HF starts" if busy and name == self.w._radio else ""))
        self.build()

    def use(self, name):
        self.w.refresh_radio_list(select=name)
        self.build()

    def remove(self, name):
        def go():
            self.w.cfg["radios"].pop(name, None)
            cfgmod.save_config(self.w.cfg, changed=["radios"])
            self.w.refresh_radio_list()
            self.build()
        self.w.confirm(f"Remove {name}?", "Its profile is deleted from config.json.", go, yes="Remove",
                       destructive=True)

    def add_radio(self):
        if isinstance(self.add_rig, rig_search.RigRow):
            if self.add_rig.model is None:
                self.w.toast("Pick the rig first")
                self.add_rig.open()
                return
            model, title = self.add_rig.model, self.add_rig.rig_title
        else:
            try:
                model, title = int(self.add_rig.get_text().strip()), ""
            except ValueError:
                self.w.toast("The Hamlib model is a number (rigctl -l)")
                return
        name = " ".join(self.new_name.get_text().split()) or (rd.short_name(title) if title else "")
        if not name:
            self.w.toast("Give it a name")
            return
        if model == 2050 and not getattr(self, "_lab599_asked", False):
            import tx500_gtk

            def picked(mp):
                self._lab599_asked, self._lab599_mp = True, mp
                if mp and not " ".join(self.new_name.get_text().split()):
                    self.new_name.set_text("TX-500MP")
                try:
                    self.add_radio()
                finally:
                    self._lab599_asked = False
            tx500_gtk.ask_model(self.w, picked, parent=getattr(self, "win", None))
            return
        if name in self.w.cfg["radios"]:
            self.w.toast(f"There's already a {name}")
            return
        self.w.cfg["radios"][name] = rd.for_model(model, rd.free_port(self.w.cfg["radios"]))
        if model == 2050 and getattr(self, "_lab599_mp", False):
            self.w.cfg["radios"][name]["lab599"] = "mp"
        self._lab599_mp = False
        if not self.w.cfg.get("last_radio"):
            self.w.cfg["last_radio"] = name
        cfgmod.save_config(self.w.cfg, changed=["radios", "last_radio"])
        self.w.refresh_radio_list(select=name)
        self.w.toast(f"{name} added -- open it, pick its port and sound card, then Save")
        self.build()

    def test_cat(self, name):
        try:
            rc = self._read_form(name)
        except ValueError as e:
            self.w.alert("Can't test", str(e).capitalize())
            return
        st = self.w.stack
        port = (rc.get("rigctld_port") if st.rigctld and st.rigctld.is_running and st.rigctld_radio == name
                else None)
        self.w.toast(f"Asking the {name} for its frequency…")

        def work():
            ok, text = rd.test_cat(rc, port)
            GLib.idle_add(self._tested, name, ok, text)
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ Test PTT

    def test_ptt(self, name):
        """Key the radio for 2 s through rigctld, with the PTT settings in the form. Asks every time."""
        import emcon
        try:
            rc = self._read_form(name)
        except ValueError as e:
            self.w.alert("Can't test", str(e).capitalize())
            return
        st = self.w.stack
        if (st.mercury_running or st.modem73_running) and st.rigctld_radio == name:
            self.w.alert("HF is on", f"Stop HF first: Mercury could be sending on the {name} at the same time.")
            return
        lvl = getattr(self.w, "_emcon", 0)
        if lvl >= 4:
            self.w.alert("Not at this EMCON", f"{emcon.label(lvl)}: nothing goes on the air.")
            return
        ptt = rc.get("ptt") or "cat"
        if ptt == "vox":
            self.w.alert("Nothing to key", "With VOX there's no PTT line: the radio keys on the audio. Use Test "
                                           "tone, with the radio's VOX on.")
            return
        from systems_page import port_open
        running = port_open(rc["rigctld_port"])
        dev = rc.get("device") or ""
        if not running and (not dev or not os.path.exists(dev)):
            self.w.alert("Can't test", f"The {name}'s CAT port isn't plugged in ({dev or 'none picked'}). PTT "
                                       "goes through rig control, which needs it.")
            return
        if ptt == "cm108" and not running:
            hid = ri.cm108_for_card(rc.get("mercury_audio") or "")
            ok, why = ri.cm108_access(hid)
            if not ok and hid and os.path.exists(hid):
                self._offer_rule(name, why)
                return
            if not ok:
                self.w.alert("No CM108 PTT", why.capitalize())
                return
        how = {"cat": "over CAT", "rts": "on the RTS line", "dtr": "on the DTR line",
               "cm108": "on the sound card's GPIO (CM108)"}.get(ptt, ptt)
        warn = f"\n\n{emcon.label(lvl)}: this goes on the air." if lvl >= 2 else ""
        through = ("\n\nRig control is already running for it, so this keys with its SAVED settings -- Save "
                   "and restart it to test changes." if running else "")
        self.w.ask(
            "Dummy load or antenna ready?",
            f"Keys the {name} {how} for {ri.TEST_S:g} seconds, then releases it. Watch its TX light.\n\n"
            f"Make sure a dummy load or a tuned antenna is connected, and the frequency is clear.{warn}{through}",
            lambda rid: rid == "key" and self._key(name, rc, running),
            [("no", "Cancel", None), ("key", "Key it", "destructive")], default="no")

    def _key(self, name, rc, running):
        self.w.toast(f"Keying the {name} for {ri.TEST_S:g} s…")

        def work():
            temp, port = None, int(rc["rigctld_port"])
            try:
                if not running:
                    from process_manager import RigctldProcess
                    from systems_page import port_open
                    cmd = ["rigctld", "-m", str(rc["hamlib_model"]), "-r", rc["device"], "-s", str(rc["baud"]),
                           "-t", str(port)] + rd.serial_args(rc)
                    temp = RigctldProcess(f"rigctld ({name}, Test PTT)", cmd)
                    if not temp.start():
                        GLib.idle_add(self._keyed, name, False, "rigctld didn't start", temp)
                        return
                    for _ in range(30):
                        if port_open(port):
                            break
                        time.sleep(0.2)
                    else:
                        GLib.idle_add(self._keyed, name, False, "rigctld didn't open its port", temp)
                        return
                ok, msg = ri.key_test(port)
            finally:
                if temp is not None:
                    temp.stop()
            GLib.idle_add(self._keyed, name, ok, msg, temp)
        threading.Thread(target=work, daemon=True).start()

    def _keyed(self, name, ok, msg, temp):
        log = list(getattr(temp, "log", []) or [])[-3:] if temp is not None and not ok else []
        self.w._log(f"[ui] Test PTT {name}: {msg}")
        self.w.alert(f"{name}: Test PTT" + ("" if ok else " failed"),
                     msg[0].upper() + msg[1:] + ("\n\n" + "\n".join(log) if log else ""))
        return False

    def _offer_rule(self, name, why):
        def go():
            def work():
                ok, msg = ri.install()
                GLib.idle_add(lambda: (self.w._log(f"[ui] CM108 rule: {msg}"),
                                       self.w.toast(f"{msg[0].upper() + msg[1:]} -- unplug and replug the sound card, "
                                                    "then Test PTT") if ok else self.w.alert("Not set up", msg),
                                       False)[2])
            threading.Thread(target=work, daemon=True).start()
        self.w.confirm("One password, once", f"{why[0].upper() + why[1:]}.\n\nOffGrid saves a rule ({ri.RULE_PATH}) "
                       "that lets you key C-Media (CM108) and AIOC sound cards -- your system asks for your password.",
                       go, yes="Set it up")

    def _tested(self, name, ok, text):
        if ok:
            self.w.toast(f"{name} answered: {text}")
        else:
            self.w.alert(f"No answer from the {name}", f"{text}\n\nCheck the cable, that the radio is on, the "
                                                       "rig and the speed (and that no other program has the port).")
