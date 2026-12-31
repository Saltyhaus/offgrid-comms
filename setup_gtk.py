"""
First-run setup: a few short pages that make a new OffGrid station work.

    Welcome   new station / from a station kit / restore a backup
    Features  what you'll use: Basic / Field / Everything
    Computer  what this computer has, for those parts only: packages,
              programs (✓ installed + version, or how to get them;
              Install… for mercury-connector and Reticulum/MeshChatX),
              Bluetooth, GPS
    Callsign  this station (with its SSID)
    Home      home's callsign (filled in by a kit)
    Radio     which radio, Test CAT right there, optional TNC set-up
    Plan      home's plan (from the kit or a .fsp file), your own
              (MARSEC, ARES-style, Plain or custom names), or none
    Done      "Give this to home: CALL.pub", and what to do next

Runs by itself when this computer has no callsign yet; Systems > Station >
Set up again… runs it any time (nothing is changed until Finish).
"""

import callhint  # noqa: E402
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from gi.repository import Adw, Gio, GLib, Gtk

import comm_plans
import config as cfgmod
import features
import fsp
import keys
import settings_share
import station_kit as sk

CALL_RE = re.compile(r"^[A-Z0-9]{3,10}(-[0-9]{1,2})?$")


def _label(text, css=None, **kw):
    kw.setdefault("xalign", 0)
    lb = Gtk.Label(label=text, wrap=True, **kw)
    if css:
        lb.add_css_class(css)
    return lb


class SetupWindow:
    PAGES = ("welcome", "features", "check", "call", "home", "radio", "plan", "done")

    def __init__(self, w, first_run=False):
        self.w = w
        self.first_run = first_run
        self.kit = None
        self.kit_trusted = False
        self.plan_file = None                 # (plan, env) from a .fsp picked on the Plan page
        mc = w.cfg["mercury"]
        self.win = Adw.Window(transient_for=w.win, modal=True, title="Set up OffGrid",
                              default_width=600, default_height=660)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, vexpand=True)
        tv.set_content(self.stack)
        bar = Gtk.Box(spacing=8, margin_top=8, margin_bottom=10, margin_start=14, margin_end=14)
        self.back = Gtk.Button(label="Back")
        self.back.connect("clicked", lambda _b: self._go(-1))
        self.step = _label("", "dim-label", hexpand=True, xalign=0.5)
        self.next = Gtk.Button(label="Next")
        self.next.add_css_class("suggested-action")
        self.next.connect("clicked", lambda _b: self._go(1))
        for x in (self.back, self.step, self.next):
            bar.append(x)
        tv.add_bottom_bar(bar)
        self.win.set_content(tv)

        # ---- pages
        self.call_e = Gtk.Entry(text=mc.get("mycall") or "", placeholder_text=f"e.g. {callhint.ex(mc, 5)}")
        self.home_e = Gtk.Entry(text=(mc.get("peers") or [""])[0], placeholder_text=f"e.g. {callhint.base(mc)}")
        self.home_name_e = Gtk.Entry(text=(mc.get("station_names") or {}).get((mc.get("peers") or [""])[0], ""),
                                     placeholder_text="Home (optional)")
        radios = list(w.cfg.get("radios") or {})
        self.radios = radios
        self.radio_dd = Gtk.DropDown.new_from_strings(radios or ["(none yet)"])
        if w.cfg.get("last_radio") in radios:
            self.radio_dd.set_selected(radios.index(w.cfg["last_radio"]))
        self.plan_choice = "none"
        self.style_dd = Gtk.DropDown.new_from_strings(["MARSEC (family / vessel style)",
                                                       "ARES-style (Standby / Alert / Activated)",
                                                       "Plain (Normal / Elevated / High)", "Custom names"])
        self.custom_e = [Gtk.Entry(placeholder_text=f"Level {i}") for i in (1, 2, 3)]
        self.pass_e = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="Passphrase of the plan file")
        self.preset_dd = Gtk.DropDown.new_from_strings([f"{t} -- {d}" for t, d, _k in features.PRESETS.values()])
        self.preset_dd.set_selected(1)
        self.pages = {}
        for name in self.PAGES:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=16, margin_bottom=16,
                          margin_start=22, margin_end=22)
            getattr(self, f"_page_{name}")(box)
            sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=box)
            self.stack.add_named(sc, name)
            self.pages[name] = box
        self.i = 0
        self._show()
        self.win.present()

    # ------------------------------------------------------------ pages

    def _page_welcome(self, b):
        b.append(_label("Welcome to OffGrid Comms", "title-1"))
        b.append(_label("A field station: HF mail to home and your other stations, email and text through "
                        "home, VHF APRS, the mesh, and a security plan everyone shares."))
        b.append(_label("How are you setting up this computer?", "heading", margin_top=10))

        def choice(title, sub, label, fn, main=False):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=4)
            card.add_css_class("card")
            inner = Gtk.Box(spacing=12, margin_top=10, margin_bottom=10, margin_start=12, margin_end=12)
            txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            txt.append(_label(title, "heading"))
            txt.append(_label(sub, "dim-label"))
            inner.append(txt)
            bt = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
            if main:
                bt.add_css_class("suggested-action")
            bt.connect("clicked", lambda _b: fn())
            inner.append(bt)
            card.append(inner)
            b.append(card)
            return card
        choice("A new station", "Walks you through it: this computer, callsign, home, radio, plan.",
               "Start", lambda: self._go(1), main=True)
        choice("From a station kit", "Home (HBlinkX, or another OffGrid station) exported one file with its "
               "callsign and key, the other stations, the plan and settings. It fills in most of this.",
               "Import a kit…", self._pick_kit)
        self.kit_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        b.append(self.kit_box)
        choice("Restore a backup", "This computer becomes a station you backed up before -- its settings, "
               "key, plans, Pat, Reticulum and MeshChatX identity.", "Restore…",
               lambda: (self.win.close(), __import__("backup_gtk").restore(self.w)))

    # -- what this computer has

    def _page_check(self, b):
        b.append(_label("This computer", "title-2"))
        b.append(_label("What OffGrid uses here. Nothing on this list stops you -- each line says what it's "
                        "for. Fix what you need now, or later in Systems > Status and updates.", "dim-label"))
        self.check_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.check_list.add_css_class("boxed-list")
        b.append(self.check_list)
        b.append(_label("Programs", "heading", margin_top=6))
        import programs_gtk
        self.progs = programs_gtk.ProgramsList(self.w, cfg_fn=self._cfg_with_preset)
        b.append(self.progs.box)
        row = Gtk.Box(spacing=8)
        self.check_again = Gtk.Button(label="Check again")
        self.check_again.connect("clicked", lambda _b: self._run_checks())
        self.install_btn = Gtk.Button(label="Install missing packages…")
        self.install_btn.add_css_class("suggested-action")
        self.install_btn.connect("clicked", lambda _b: self._install_missing())
        row.append(self.check_again)
        row.append(self.install_btn)
        b.append(row)

    def _checks(self):
        """[(state, title, text)] state: ok / warn / info. Runs off the main loop."""
        import deps
        cfg = self.w.cfg
        mc = cfg["mercury"]
        out = []
        _ = mc
        miss = deps.missing()
        self._missing_pkgs = [p for p, _w in miss]
        if miss:
            out.append(("warn", "Packages", "; ".join(f"{p} ({', '.join(w)})" for p, w in miss)))
        else:
            out.append(("ok", "Packages", "everything OffGrid uses is installed"))
        bt = "info", "Bluetooth", "no Bluetooth tools -- only needed for Bluetooth TNCs"
        if shutil.which("bluetoothctl"):
            try:
                r = subprocess.run(["bluetoothctl", "show"], capture_output=True, text=True, timeout=4)
                if "Powered: yes" in r.stdout:
                    bt = "ok", "Bluetooth", "on"
                elif "Controller" in r.stdout:
                    bt = "info", "Bluetooth", "off -- turn it on for a Bluetooth TNC"
                else:
                    bt = "info", "Bluetooth", "no adapter found -- only needed for Bluetooth TNCs"
            except (OSError, subprocess.SubprocessError):
                pass
        out.append(bt)
        gps = None
        try:
            r = subprocess.run(["systemctl", "is-active", "gpsd"], capture_output=True, text=True, timeout=4)
            gps = r.stdout.strip() == "active"
        except (OSError, subprocess.SubprocessError):
            pass
        out.append(("ok", "GPS", "gpsd is running") if gps else
                   ("info", "GPS", "no gpsd -- fine: positions and the clock work without it (grid square typed "
                                   "in). Got a USB GPS? Optional > GPS support > Install… below"))
        try:
            keys.station_pub()
            out.append(("ok", "Station key", "ready"))
        except Exception as e:
            out.append(("warn", "Station key", f"can't make one: {e}"))
        return out

    def _cfg_with_preset(self):
        import copy
        c = copy.deepcopy(self.w.cfg)
        features.apply_preset(c, list(features.PRESETS)[self.preset_dd.get_selected()])
        return c

    def _preset_hint(self):
        c = self._cfg_with_preset()
        off = [features.FEATURES[k][0] for k in features.FEATURES if not features.on(c, k)]
        self.preset_hint.set_label("Off: " + ", ".join(off) if off else "Everything is on.")

    def _run_checks(self):
        self.progs.refresh()
        c = self.check_list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.check_list.remove(c)
            c = n
        self.check_list.append(Adw.ActionRow(title="Looking…"))
        self.install_btn.set_visible(False)

        def work():
            res = self._checks()
            GLib.idle_add(self._show_checks, res)
        threading.Thread(target=work, daemon=True).start()

    def _show_checks(self, res):
        c = self.check_list.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.check_list.remove(c)
            c = n
        icons = {"ok": "object-select-symbolic", "warn": "dialog-warning-symbolic", "info": "dialog-information-symbolic"}
        for state, title, text in res:
            r = Adw.ActionRow(title=title, subtitle=GLib.markup_escape_text(str(text)))
            r.set_subtitle_lines(0)
            im = Gtk.Image.new_from_icon_name(icons[state])
            if state == "warn":
                im.add_css_class("warning")
            elif state == "ok":
                im.add_css_class("success")
            r.add_prefix(im)
            self.check_list.append(r)
        self.install_btn.set_visible(bool(getattr(self, "_missing_pkgs", [])))
        return False

    def _install_missing(self):
        pkgs = getattr(self, "_missing_pkgs", [])
        if not pkgs or not shutil.which("pkexec"):
            self.w.alert("Install by hand", "In a terminal: sudo apt install " + " ".join(pkgs))
            return

        def go(rid):
            if rid != "install":
                return
            self.install_btn.set_sensitive(False)
            self.install_btn.set_label("Installing…")

            def work():
                try:
                    r = subprocess.run(["pkexec", "apt-get", "install", "-y", *pkgs], capture_output=True,
                                       text=True, timeout=900)
                    ok, msg = r.returncode == 0, (r.stderr or r.stdout).strip().splitlines()[-1:] or [""]
                except (OSError, subprocess.SubprocessError) as e:
                    ok, msg = False, [str(e)]
                GLib.idle_add(self._installed, ok, msg[0])
            threading.Thread(target=work, daemon=True).start()
        self.w.ask("Install packages?", "apt will install: " + " ".join(pkgs) + "\n\nYour system password is "
                   "asked for next.", go, [("cancel", "Cancel", None), ("install", "Install", "suggested")],
                   default="cancel")

    def _installed(self, ok, msg):
        self.install_btn.set_sensitive(True)
        self.install_btn.set_label("Install missing packages…")
        self.w._log(f"[setup] apt install: {'done' if ok else 'failed'} {msg}")
        if not ok:
            self.w.alert("Not installed", msg or "apt didn't finish")
        self._run_checks()
        return False

    def _page_call(self, b):
        b.append(_label("This station's callsign", "title-2"))
        c = callhint.base(None, self.home_e.get_text(), self.call_e.get_text())
        b.append(_label("Your callsign with an SSID for this computer -- each station needs its own "
                        f"({c}-2, {c}-3...). It's who this station is on HF mail and APRS."))
        b.append(self.call_e)

    def _page_home(self, b):
        b.append(_label("Home", "title-2"))
        b.append(_label("The station your mail goes through -- the shack (HBlinkX), or whichever station is the "
                        "hub. Its callsign, and a name for it if you like."))
        b.append(self.home_e)
        b.append(self.home_name_e)

    def _page_radio(self, b):
        b.append(_label("Radio", "title-2"))
        b.append(_label("The HF radio this computer uses. Its serial port, sound card and rig control are set "
                        "in Radio profiles -- Test CAT there checks it."))
        b.append(self.radio_dd)
        # no radio yet (a new or reset station): pick your rig from Hamlib's list, right here
        self.rigs = []
        self.add_box = Gtk.Box(spacing=8)
        import rig_search
        self.add_dd = rig_search.RigRow([], placeholder="Pick your rig… (tap to search)", title="Your rig")
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], hexpand=True)
        lb.append(self.add_dd)
        self.add_box.append(lb)
        ab = Gtk.Button(label="Add this radio")
        ab.add_css_class("suggested-action")
        ab.connect("clicked", lambda _b: self._add_radio())
        self.add_box.append(ab)

        def load():
            import radio_devices
            rigs = radio_devices.rig_list()
            GLib.idle_add(self._rigs_loaded, rigs)
        threading.Thread(target=load, daemon=True).start()
        b.append(self.add_box)
        bx = Gtk.Box(spacing=8)
        self.cat_btn = Gtk.Button(label="Test CAT")
        self.cat_btn.add_css_class("suggested-action")
        self.cat_btn.connect("clicked", lambda _b: self._test_cat())
        bx.append(self.cat_btn)
        pb = Gtk.Button(label="Radio profiles…")
        pb.connect("clicked", lambda _b: self.w.open_profiles())
        bx.append(pb)
        b.append(bx)
        self.cat_lbl = _label("Plug the radio in and press Test CAT: it reads the dial frequency. If it can't, "
                              "Radio profiles sets the rig, port and speed.", "dim-label")
        b.append(self.cat_lbl)
        b.append(_label("VHF (optional)", "heading", margin_top=10))
        b.append(_label("A TNC for APRS chat and the mesh: a Mobilinkd TNC4, a Kenwood TH-D74/D75, a BTECH UV-PRO "
                        "or other KISS radio. One button finds, pairs and tests it.", "dim-label"))
        tb = Gtk.Button(label="Set up a TNC…", halign=Gtk.Align.START)
        tb.connect("clicked", lambda _b: self._set_up_tnc())
        b.append(tb)

    def _page_plan(self, b):
        b.append(_label("Security plan", "title-2"))
        b.append(_label("What the alert levels mean, where to go, check-ins and EMCON. Everyone on one plan "
                        "sees the same level names."))
        self.plan_radios = {}
        first = None
        for key, title, sub in (("kit", "Use home's plan (from the kit)", "Signed by home; needs its passphrase"),
                                ("file", "Use home's plan file (.fsp)…", "Exported from HBlinkX or a master station"),
                                ("own", "Start my own", "Pick the level names; fill in the rest later"),
                                ("none", "No plan for now", "The Plan & Nets page shows EMCON only")):
            rb = Gtk.CheckButton(label=f"{title}\n{sub}")
            if first:
                rb.set_group(first)
            else:
                first = rb
            rb.connect("toggled", lambda r, k=key: r.get_active() and self._plan_pick(k))
            self.plan_radios[key] = rb
            b.append(rb)
        self.own_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=28)
        self.own_box.append(self.style_dd)
        cbox = Gtk.Box(spacing=6)
        for e in self.custom_e:
            cbox.append(e)
        self.own_box.append(cbox)
        self.style_dd.connect("notify::selected", lambda *_a: cbox.set_visible(self.style_dd.get_selected() == 3))
        cbox.set_visible(False)
        b.append(self.own_box)
        self.pass_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=28)
        self.file_lbl = _label("", "dim-label")
        self.pass_box.append(self.file_lbl)
        self.pass_box.append(self.pass_e)
        b.append(self.pass_box)
        self.plan_radios["none"].set_active(True)

    def _page_features(self, b):
        b.append(_label("What you'll use", "title-2"))
        b.append(_label("Pick a starting point. The next page only checks for the programs these parts need -- "
                        "leave out the mesh and nothing about Reticulum comes up. Systems > Features switches "
                        "each part on or off later."))
        b.append(self.preset_dd)
        self.preset_hint = _label("", "dim-label")
        b.append(self.preset_hint)
        self.preset_dd.connect("notify::selected", lambda *_a: self._preset_hint())

    def _page_done(self, b):
        b.append(_label("Almost done", "title-2"))
        self.summary = _label("")
        b.append(self.summary)
        b.append(_label("Give this to home", "heading", margin_top=10))
        b.append(_label("Home adds this station's public key to the plan (HBlinkX: Plans > Security plan > "
                        "Keys), so it trusts your notices and check-ins. The key's six words, to read out if "
                        "you're checking by voice:", "dim-label"))
        self.words = _label("", "title-4", selectable=True)
        b.append(self.words)
        sb = Gtk.Button(label="Save the .pub file…", halign=Gtk.Align.START)
        sb.connect("clicked", lambda _b: self._save_pub())
        b.append(sb)
        b.append(_label("After Finish", "heading", margin_top=10))
        b.append(_label("1. Home adds the .pub above.\n"
                        "2. Systems > Station > Back up… -- your first backup, to a USB stick you keep.\n"
                        "3. Messages > HOME: send \"test\" and watch it go to ✓✓ delivered.\n"
                        "4. Radio > VHF > APRS, if you set up a TNC: the Heard list should fill.",
                        "dim-label"))

    def _reload_radios(self, select=None):
        """The radio list again (after adding one here or in Radio profiles)."""
        radios = list(self.w.cfg.get("radios") or {})
        self.radios = radios
        self.radio_dd.set_model(Gtk.StringList.new(radios or ["(none yet -- add one below)"]))
        want = select if select in radios else self.w.cfg.get("last_radio")
        if want in radios:
            self.radio_dd.set_selected(radios.index(want))
        self.radio_dd.set_sensitive(bool(radios))
        self.cat_btn.set_sensitive(bool(radios))
        self.add_box.set_visible(not radios)

    def _rigs_loaded(self, rigs):
        self.rigs = rigs
        self.add_dd.set_rigs(rigs)
        if not rigs:
            self.add_dd.set_subtitle("No rig list (rigctl missing) -- use Radio profiles…")
        return False

    def _add_radio(self):
        import radio_devices as rd
        if not self.rigs or self.add_dd.model is None:
            if not self.rigs:
                self.w.open_profiles()
            else:
                self.cat_lbl.set_label("Pick your rig first (tap it and type, e.g. 991).")
                self.add_dd.open()
            return
        model, title = self.add_dd.model, self.add_dd.rig_title
        if model == 2050 and getattr(self, "_lab599_mp", None) is None:
            import tx500_gtk

            def picked(mp):
                self._lab599_mp = mp
                try:
                    self._add_radio()
                finally:
                    self._lab599_mp = None
            tx500_gtk.ask_model(self.w, picked)
            return
        mp = model == 2050 and bool(getattr(self, "_lab599_mp", None))
        if mp:
            title = "TX-500MP"
        radios = self.w.cfg.setdefault("radios", {})
        base = name = rd.short_name(title)
        n = 2
        while name in radios:
            name = f"{base} {n}"
            n += 1
        radios[name] = rd.for_model(model, rd.free_port(radios))
        if mp:
            radios[name]["lab599"] = "mp"
        self.w.cfg["last_radio"] = name
        cfgmod.save_config(self.w.cfg, changed=["radios", "last_radio"])
        self.w.refresh_radio_list(select=name)
        self._reload_radios(select=name)
        self.cat_lbl.set_label(f"{name} added. Radio profiles opens next: pick its serial port and sound card, "
                               "Save, then Test CAT here.")
        self.w.open_profiles()

    def _test_cat(self):
        if not self.radios:
            self.cat_lbl.set_label("No radio yet -- add one in Radio profiles.")
            return
        import radio_devices
        name = self.radios[self.radio_dd.get_selected()]
        radio = (self.w.cfg.get("radios") or {}).get(name) or {}
        self.cat_btn.set_sensitive(False)
        self.cat_lbl.set_label(f"Asking {name}…")

        def work():
            try:
                ok, txt = radio_devices.test_cat(radio)
            except Exception as e:
                ok, txt = False, str(e)
            GLib.idle_add(self._cat_done, name, ok, txt)
        threading.Thread(target=work, daemon=True).start()

    def _cat_done(self, name, ok, txt):
        self.cat_btn.set_sensitive(True)
        self.cat_lbl.set_label(f"✓ {name} answers: {txt}" if ok else
                               f"✗ {name}: {txt} -- check the rig, port and speed in Radio profiles")
        self.w._log(f"[setup] Test CAT {name}: {'ok ' if ok else ''}{txt}")
        return False

    def _set_up_tnc(self):
        self.w.open_tncs()
        t = getattr(self.w, "_tncs", None)
        if t and hasattr(t, "set_up"):
            GLib.idle_add(lambda: (t.set_up(), False)[1])

    # ------------------------------------------------------------ moving

    def _show(self):
        name = self.PAGES[self.i]
        self.stack.set_visible_child_name(name)
        self.back.set_sensitive(self.i > 0)
        self.step.set_label(f"{self.i + 1} of {len(self.PAGES)}")
        self.next.set_label("Finish" if name == "done" else "Next")
        if name == "plan":
            self.plan_radios["kit"].set_sensitive(bool(self.kit and self.kit.get("plan")))
            if self.kit and self.kit.get("plan") and self.plan_choice == "none":
                self.plan_radios["kit"].set_active(True)
            self._plan_pick(self.plan_choice)
        if name == "features":
            self._preset_hint()
        if name == "radio":
            self._reload_radios()
        if name == "done":
            self._summary()
        if name == "check" and getattr(self, "_checked_for", None) != self.preset_dd.get_selected():
            self._checked_for = self.preset_dd.get_selected()
            self._run_checks()

    def _go(self, d):
        name = self.PAGES[self.i]
        if d > 0:
            err = self._check(name)
            if err:
                self.w.alert("One thing first", err)
                return
            if name == "done":
                self._finish()
                return
        self.i = max(0, min(len(self.PAGES) - 1, self.i + d))
        self._show()

    def _check(self, name):
        if name == "welcome" and self.kit and not self.kit_trusted:
            return "Compare home's six words and tap Same words, or set up by hand (Clear the kit)."
        if name == "call":
            c = self.call_e.get_text().strip().upper()
            if not CALL_RE.match(c):
                return f"A callsign like {callhint.ex(None, 5, self.home_e.get_text())}."
            self.call_e.set_text(c)
        if name == "home":
            h = self.home_e.get_text().strip().upper()
            if not CALL_RE.match(h):
                return f"Home's callsign, like {callhint.base(None, self.call_e.get_text())}."
            if h == self.call_e.get_text().strip().upper():
                return "Home is another station -- this one is " + h + "."
            self.home_e.set_text(h)
        if name == "plan":
            if self.plan_choice == "kit" and not self.pass_e.get_text() and '"offgrid-sealed/' in self.kit["plan"][:200]:
                return "The plan in the kit is locked: type its passphrase."
            if self.plan_choice == "file" and not self.plan_file:
                return "Pick the plan file first."
            if self.plan_choice == "own" and self.style_dd.get_selected() == 3 and \
                    not all(e.get_text().strip() for e in self.custom_e):
                return "Three level names for your own scale."
        return None

    # ------------------------------------------------------------ kit

    def _pick_kit(self):
        import plans_gtk
        dlg = Gtk.FileDialog(title="Import a station kit")
        usb = plans_gtk._usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))

        def done(d, res):
            try:
                path = d.open_finish(res).get_path()
                kit = sk.loads(open(path).read())
            except GLib.Error:
                return
            except (OSError, UnicodeDecodeError, sk.Bad) as e:
                self.w.alert("Not a station kit", str(e).capitalize())
                return
            self.kit, self.kit_trusted = kit, False
            self._show_kit()
        dlg.open(self.win, None, done)

    def _show_kit(self):
        c = self.kit_box.get_first_child()
        while c:
            n = c.get_next_sibling()
            self.kit_box.remove(c)
            c = n
        if not self.kit:
            return
        k = self.kit
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6)
        card.add_css_class("card")
        for line in sk.describe(k):
            card.append(_label(line, margin_start=12, margin_end=12, margin_top=4))
        card.append(_label(f"Home's key -- compare these six words with home's (HBlinkX: Plans > Security plan "
                           f"> Keys; OffGrid: Systems > Station key):", "dim-label", margin_start=12,
                           margin_end=12, margin_top=8))
        card.append(_label(sk.home_words(k), "title-4", selectable=True, margin_start=12, margin_end=12))
        row = Gtk.Box(spacing=8, margin_start=12, margin_bottom=10, margin_top=4)
        ok = Gtk.Button(label="✓ Same words" if self.kit_trusted else "Same words -- trust it")
        ok.add_css_class("suggested-action")
        ok.set_sensitive(not self.kit_trusted)
        ok.connect("clicked", lambda _b: self._kit_ok())
        clr = Gtk.Button(label="Clear the kit")
        clr.connect("clicked", lambda _b: (setattr(self, "kit", None), self._show_kit()))
        row.append(ok)
        row.append(clr)
        card.append(row)
        self.kit_box.append(card)
        h = k["home"]
        self.home_e.set_text(h["call"])
        self.home_name_e.set_text(h["name"])
        mine = {s["call"] for s in k["stations"]}
        if not self.call_e.get_text() and mine:
            self.call_e.set_placeholder_text("e.g. " + ", ".join(sorted(mine)[:3]) + " -- or a new one")

    def _kit_ok(self):
        self.kit_trusted = True
        self._show_kit()

    # ------------------------------------------------------------ plan

    def _plan_pick(self, key):
        self.plan_choice = key
        self.own_box.set_visible(key == "own")
        self.pass_box.set_visible(key in ("kit", "file"))
        if key == "kit":
            self.file_lbl.set_label("The plan in the kit" + (" is locked: its passphrase" if self.kit and
                                    '"offgrid-sealed/' in self.kit.get("plan", "")[:200] else "") + ".")
        if key == "file":
            self.file_lbl.set_label(f"{self.plan_file[2]}" if self.plan_file else "No file picked yet.")
            if not self.plan_file:
                self._pick_plan()

    def _pick_plan(self):
        import plans_gtk
        dlg = Gtk.FileDialog(title="Home's plan file (.fsp)")
        usb = plans_gtk._usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))

        def done(d, res):
            try:
                path = d.open_finish(res).get_path()
            except GLib.Error:
                return
            self.plan_file = (path, None, path.rsplit("/", 1)[-1])
            self.file_lbl.set_label(self.plan_file[2] + " -- its passphrase if it's locked:")
        dlg.open(self.win, None, done)

    # ------------------------------------------------------------ done

    def _summary(self):
        me, home = self.call_e.get_text().strip().upper(), self.home_e.get_text().strip().upper()
        plan = {"kit": "home's plan from the kit", "file": "home's plan file",
                "own": ["MARSEC", "ARES-style", "Plain", "your own names"][self.style_dd.get_selected()] + " (your own plan)",
                "none": "no plan for now"}[self.plan_choice]
        radio = self.radios[self.radio_dd.get_selected()] if self.radios else "(none)"
        preset = list(features.PRESETS.values())[self.preset_dd.get_selected()][0]
        self.summary.set_label(f"This station: {me}\nHome: {home}\nRadio: {radio}\nPlan: {plan}\n"
                               f"Features: {preset}" + ("\nFrom the station kit: stations, names, comm plans"
                                                        + (", settings" if self.kit.get("settings") else "")
                                                        if self.kit else ""))
        try:
            self.words.set_label(keys.fingerprint(keys.station_pub()))
        except Exception as e:                       # no python3-cryptography
            self.words.set_label(f"(no station key: {e})")

    def _save_pub(self):
        me = self.call_e.get_text().strip().upper()
        dlg = Gtk.FileDialog(title="Save the public key", initial_name=f"{me}.pub")

        def done(d, res):
            try:
                path = d.save_finish(res).get_path()
                with open(path, "w") as f:
                    f.write(keys.pub_file_text(me, keys.station_pub()))
            except GLib.Error:
                return
            except OSError as e:
                self.w.alert("Not saved", str(e))
                return
            self.w.toast(f"Saved {me}.pub -- add it on home")
        dlg.save(self.win, None, done)

    def _finish(self):
        """Apply everything, in order; say what didn't work."""
        cfg, w = self.w.cfg, self.w
        mc = cfg["mercury"]
        me, home = self.call_e.get_text().strip().upper(), self.home_e.get_text().strip().upper()
        notes, problems = [], []
        mc["mycall"] = me
        cfg["callsign"] = me.split("-")[0]
        mc["peers"] = [home]
        fs = [c for c in (mc.get("field_stations") or []) if c.upper() not in (home,)]
        if me not in [c.upper() for c in fs]:
            fs.append(me)
        mc["field_stations"] = fs
        if self.home_name_e.get_text().strip():
            mc.setdefault("station_names", {})[home] = self.home_name_e.get_text().strip()
        if self.radios:
            cfg["last_radio"] = self.radios[self.radio_dd.get_selected()]
        changed = {"mercury", "callsign", "last_radio", "features"}
        if self.kit:
            if self.kit_trusted:
                sk.trust_home(self.kit)
            ch, n2 = sk.apply(self.kit, cfg, me, trusted=self.kit_trusted)
            changed |= set(ch)
            notes += n2
        features.apply_preset(cfg, list(features.PRESETS)[self.preset_dd.get_selected()])
        cfg["setup_done"] = int(time.time())
        changed.add("setup_done")
        cfgmod.save_config(cfg, changed=sorted(changed))
        # the plan
        try:
            pub = keys.station_pub()
        except Exception:
            pub = ""
        try:
            if self.plan_choice == "kit":
                saved = sk.apply_plan(self.kit, self.pass_e.get_text() or None, me, pub)
                notes.append(f"plan {saved['name']} v{saved['version']}")
            elif self.plan_choice == "file":
                p, env = fsp.read_file(self.plan_file[0], self.pass_e.get_text() or None)
                v = fsp.verdict(p, env, me, pub)
                saved = fsp.use(p)
                fsp.save_state(fsp.switch_active(fsp.load_state(), saved["_id"]))
                if v["state"] in ("verified", "mine"):
                    keys.trust_from_plan(saved, v["call"])
                else:
                    problems.append(f"the plan file isn't signed by a key this station trusts ({v['text']}) -- "
                                    "it's in Plans; check home's key there")
                notes.append(f"plan {saved['name']}")
            elif self.plan_choice == "own":
                style = ["marsec", "ares", "plain", "custom"][self.style_dd.get_selected()]
                plan = fsp.template(style if style != "custom" else "plain", name="My Plan", author=me)
                if style == "custom":
                    plan["scale"] = {"preset": "custom", "title": "Level"}
                    for lv, e in zip(plan["levels"], self.custom_e):
                        lv["name"] = e.get_text().strip()
                    plan = fsp.validate(plan)
                saved = fsp.save(plan)
                if pub:
                    saved = fsp.set_key(saved, me, "master", pub)
                fsp.save_state(fsp.switch_active(fsp.load_state(), saved["_id"]))
                notes.append(f"own plan ({style})")
        except fsp.NeedPassphrase:
            problems.append("the plan is locked and the passphrase was empty -- import it later in Plans")
        except (OSError, ValueError, TypeError, keys.KeyError_) as e:
            problems.append(f"the plan didn't import: {e} -- try again in Plans")
        for n in notes:
            w._log(f"[setup] {n}")
        w._log(f"[setup] {me}, home {home}, done")
        self.win.close()
        msg = "OffGrid restarts to use the new settings."
        if problems:
            msg = "Set up, with one thing to finish:\n\n• " + "\n• ".join(problems) + "\n\n" + msg
        w.ask("Set up", msg, lambda _r: w.restart_app(), [("ok", "Restart now", "suggested")], default="ok")


# ------------------------------------------------------------ making a kit

def make_kit(w):
    """Systems > Station > Make a station kit: this station as home, for a
    new field station. The plan goes in locked with a passphrase."""
    cfg = w.cfg
    mc = cfg["mercury"]
    me = (mc.get("mycall") or "").upper()
    try:
        pub = keys.station_pub()
    except Exception as e:
        w.alert("No station key", str(e))
        return
    plans = fsp.load_all()
    plan = fsp.active(plans, fsp.load_state())
    cps = comm_plans.load_all()
    names = mc.get("station_names") or {}
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.append(_label(f"Home in the kit: {me} (this station), with its key. Stations: "
                      + (", ".join(c for c in mc.get("field_stations") or [] if c.upper() != me) or "none") + "."))
    plan_cb = Gtk.CheckButton(label=f"Security plan: {plan['name']} (locked)" if plan else "Security plan (none active)",
                              active=bool(plan), sensitive=bool(plan))
    pw = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="Passphrase to lock the plan")
    cp_cb = Gtk.CheckButton(label="Comm plans: " + (", ".join(p["name"] for p in cps) or "none"),
                            active=bool(cps), sensitive=bool(cps))
    import mercury_crypto
    try:
        my_enc = mercury_crypto.station_pub()
    except mercury_crypto.Bad:
        my_enc = None
    enc_keys = ([(me, my_enc)] if my_enc else []) + [(c, p) for c, p, _f in mercury_crypto.peers() if c != me]
    enc_cb = Gtk.CheckButton(label="Encryption keys (public): " + (", ".join(c for c, _p in enc_keys) or "none"),
                             active=bool(enc_keys), sensitive=bool(enc_keys))
    have = settings_share.available(cfg)
    part_cbs = {}
    for part, title, _d in settings_share.PARTS:
        if part == "stations":
            continue
        cb = Gtk.CheckButton(label=f"{title}: {have.get(part, '')}", active=part in ("radios", "setups", "mercury"))
        part_cbs[part] = cb
    for x in (plan_cb, pw, cp_cb, enc_cb):
        box.append(x)
    box.append(_label("Settings:", "heading"))
    for cb in part_cbs.values():
        box.append(cb)
    box.append(_label(settings_share.NEVER + " Give the kit by USB, not over the air; tell the passphrase "
                      "separately.", "dim-label"))

    def go(rid):
        if rid != "save":
            return
        if plan_cb.get_active() and len(pw.get_text()) < 8:
            w.alert("Passphrase", "At least 8 characters to lock the plan (or untick it).")
            return
        plan_text = None
        if plan_cb.get_active():
            fd, path = tempfile.mkstemp(suffix=".fsp")
            os.close(fd)
            try:
                fsp.export(plan, path, call=me, passphrase=pw.get_text())
                plan_text = open(path).read()
            finally:
                os.unlink(path)
        parts = [p for p, cb in part_cbs.items() if cb.get_active()]
        settings = settings_share.collect(cfg, parts, call=me) if parts else None
        try:
            kit = sk.build(me, pub, [(c, names.get(c, "")) for c in mc.get("field_stations") or [] if c.upper() != me],
                           plan_text=plan_text, comm_plan_list=cps if cp_cb.get_active() else None,
                           settings=settings, home_name=names.get(me) or "Home",
                           mercury_keys=enc_keys if enc_cb.get_active() else None)
        except sk.Bad as e:
            w.alert("Not made", str(e))
            return
        import plans_gtk
        dlg = Gtk.FileDialog(title="Save the station kit", initial_name=sk.file_name(kit))
        usb = plans_gtk._usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))

        def saved(d, res):
            try:
                out = d.save_finish(res).get_path()
                fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(sk.dumps(kit))
            except GLib.Error:
                return
            except OSError as e:
                w.alert("Not saved", str(e))
                return
            w.toast(f"Saved {os.path.basename(out)}")
            w._log(f"[kit] made {out}")
        dlg.save(w.win, None, saved)
    w.ask("Make a station kit", "One file that sets up a new field station: on it, OffGrid's setup > "
          "Import a station kit.", go, [("cancel", "Cancel", None), ("save", "Save…", "suggested")],
          default="save", extra=box)
