"""
OffGrid Comms -- Systems tab.

  Radio setup   DATA | VOICE for each radio, using radio_profile.py (the same
                tool as Shack Services on the hamshack). There's no
                shack-mode out here, so this page does the handover itself:
                if Mercury or modem73 is using that radio it offers to stop
                them first, so nothing queued goes out mid-change. If no
                rigctld is up for the radio it starts one just for the switch.
  Audio         Level check (also in the ☰ menu).
  Status        one light per part of the stack.

Setups are stored in ~/.local/share/radio-profile/<radio>/ -- copy data.json
and voice.json from the hamshack to use the same ones out here.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

import config as cfgmod
import features
import standin
import keys
import gps_clock
import gps_push
import other_apps
import themes
import mercury_check
import mercury_holder
import signal_log
import updates
import radio_devices
from process_manager import ManagedProcess, RigctldProcess  # noqa: F401

HERE = Path(__file__).resolve().parent
RADIO_PROFILE = HERE / "radio_profile.py"
PROFILE_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "radio-profile"
PROFILE_IDS = {1035: "ft991a", 2045: "kx3", 2050: "tx500"}   # hamlib model -> radio_profile radio
SETUPS = ("data", "voice")


def parse_plan(text):
    """The change lines from `radio_profile ... --dry-run` output
    ([] = already matches, None = couldn't tell)."""
    if "nothing to change" in text:
        return []
    lines = text.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if "change(s) to" in l) + 1
    except StopIteration:
        return None
    out = []
    for l in lines[start:]:
        if l.startswith("(dry run"):
            break
        if l.strip():
            out.append(" ".join(l.split()))
    return out


def profile_state(pid):
    d = PROFILE_HOME / pid
    saved = [n for n in SETUPS if (d / f"{n}.json").exists()]
    try:
        cur = json.loads((d / "current.json").read_text())
        return saved, cur.get("name"), cur.get("time")
    except (OSError, ValueError):
        return saved, None, None


def port_open(port, host="127.0.0.1"):
    try:
        with socket.create_connection((host, int(port)), timeout=0.5):
            return True
    except OSError:
        return False


class SystemsPage:
    def __init__(self, win, light_cls):
        self.w = win
        self.Light = light_cls
        self.setup = {}           # radio -> {"row", "btns": {name: btn}}
        self.busy = set()
        self.status = {}          # key -> (row, light)
        self._temp_rigctld = None
        self._ver = None              # (light, subtitle, mismatch) once checked
        self._ver_key = None          # (binary, mtime): re-ask -V only when the binary changes
        self._ver_checked = 0         # last home check (monotonic)
        self._ver_running = False
        self._ver_warned = False
        self._holder_checked = 0.0       # last /proc scan (monotonic)
        self._holder = ("gray", "…", [])
        self._alone_since = None         # connector running but not holding Mercury, since
        self._warned_foreign = set()     # pids already toasted about
        self._upd_started = time.monotonic()
        self._upd_checked = None         # monotonic of the last update check
        self._upd_running = False
        self._upd = None
        self.gps = {"present": False, "fix": 0}     # last read, for the window too
        self.clock = None
        self._gc_checked = -1e9
        self._gc_running = False

    # ------------------------------------------------------------ layout

    SECTIONS = [
        ("station", "Station", "Log, plans, stations and their names, station key, share settings",
         "user-info-symbolic"),
        ("radios", "Radios and TNCs", "Radio profiles, DATA/VOICE setups, TNCs, level check",
         "network-wireless-symbolic"),
        ("aprs", "APRS", "Callsign, frequency, position reports, iGate", "mark-location-symbolic"),
        ("radioinfo", "Radio info", "Tunes, SWR and power on transmit, and the meter tables, per radio",
         "network-cellular-signal-excellent-symbolic"),
        ("net", "The Net", "Mercury's public chat on the frequency: on or off, when it starts, I'm here",
         "user-available-symbolic"),
        ("mesh", "Mesh (Reticulum)", "What starts when OffGrid opens, MeshChatX, propagation node, network status",
         "network-workgroup-symbolic"),
        ("home", "Home and relay", "Relay for other stations, take over as home", "go-home-symbolic"),
        ("gps", "GPS and clock", "Grid square, location with messages, clock", "find-location-symbolic"),
        ("maps", "Maps", "Street maps for the Map page: areas, download, USB", "ogc-map-symbolic"),
        ("look", "Look", "Theme and text size", "applications-graphics-symbolic"),
        ("features", "Features", "Basic / Field / Everything, and each part on or off",
         "view-app-grid-symbolic"),
        ("status", "Status and updates", "What's running, packages, versions, update",
         "emblem-system-symbolic"),
    ]

    def build(self):
        """Systems: a short list; each item opens its own page."""
        self.pages = {k: Adw.PreferencesPage() for k, _t, _s, _i in self.SECTIONS}
        page = self.pages["station"]

        g = Adw.PreferencesGroup(title="Station")
        lr = Adw.ActionRow(title="Log", subtitle="Everything OffGrid and the radio programs say")
        lb = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        lb.connect("clicked", lambda _b: self.w.show_log())
        lr.add_suffix(lb)
        lr.set_activatable_widget(lb)
        g.add(lr)
        pr = Adw.ActionRow(title="Plans", subtitle="Security plan, comm plans (nets, templates) and PACE")
        pb = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        pb.connect("clicked", lambda _b: self.w.open_plans())
        pr.add_suffix(pb)
        pr.set_activatable_widget(pb)
        g.add(pr)
        nr = Adw.ActionRow(title="Stations", subtitle="This computer's field stations and your names for them: "
                                                      "add, rename, take off")
        nb = Gtk.Button(label="Edit", valign=Gtk.Align.CENTER)
        nb.connect("clicked", lambda _b: self.w.edit_station_names())
        nr.add_suffix(nb)
        nr.set_activatable_widget(nb)
        g.add(nr)
        r = Adw.ActionRow(title="Setup and station kits",
                          subtitle="Run the first-run setup again (nothing changes until Finish), or make a kit "
                                   "file that sets up a new field station from this one")
        for label, fn in (("Set up…", self.w.open_setup), ("Make a kit…", self.w.make_kit)):
            b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b, fn=fn: fn())
            r.add_suffix(b)
        g.add(r)
        import backup_gtk
        # two rows of two (Dec 18: four buttons squeezed the title into a one-word column)
        self.backup_row = Adw.ActionRow(title="Back up or restore this station",
                                        subtitle=backup_gtk.last_backup_text(self.w.cfg)
                                        + " · a backup holds the station key: keep it, don't share it")
        care = Adw.ActionRow(title="Check or reset",
                             subtitle="Check: what a backup can't carry (pairings, ports, sound cards, programs). "
                                      "Reset: start this station over")
        for row, label, fn in ((self.backup_row, "Back up…", lambda: backup_gtk.backup(self.w,
                                                                                      then=self._backup_row_text)),
                               (self.backup_row, "Restore…", lambda: backup_gtk.restore(self.w)),
                               (care, "Check…", lambda: backup_gtk.check_computer(self.w)),
                               (care, "Reset…", lambda: backup_gtk.reset(self.w))):
            b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
            if label == "Reset…":
                b.add_css_class("destructive-action")
            b.connect("clicked", lambda _b, fn=fn: fn())
            row.add_suffix(b)
        g.add(self.backup_row)
        g.add(care)
        self.key_row = Adw.ActionRow(title="Station key", subtitle=self._key_subtitle())
        kb = Gtk.Button(label="Show", valign=Gtk.Align.CENTER)
        kb.connect("clicked", lambda _b: self.show_key())
        self.key_row.add_suffix(kb)
        self.key_row.set_activatable_widget(kb)
        g.add(self.key_row)
        r = Adw.ActionRow(title="Share settings",
                          subtitle="Radio profiles, DATA/VOICE setups, Mercury and more -- pick what goes, "
                                   "to a file or over HF. Never ports, sound cards or passwords")
        for label, fn in (("Import…", self.w.open_settings_file), ("Export…", self.w.export_settings)):
            b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b, fn=fn: fn())
            r.add_suffix(b)
        g.add(r)
        page.add(g)

        # Mesh: the groups the Radios page built (Dec 20 -- they were at the bottom of Radios and TNCs)
        for g in getattr(self.w, "mesh_groups", []):
            old = g.get_ancestor(Adw.PreferencesPage)
            if old is not None:
                old.remove(g)
            self.pages["mesh"].add(g)

        page = self.pages["radios"]
        g = Adw.PreferencesGroup(title="Radios and TNCs")
        r = Adw.ActionRow(title="Radio profiles",
                          subtitle="Rig, serial port, sound card and rig control port for each radio")
        b = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda _b: self.w.open_profiles())
        r.add_suffix(b)
        r.set_activatable_widget(b)
        g.add(r)
        r = Adw.ActionRow(title="Interfaces",
                          subtitle="Digirigs, CAT cables, LiNK500 -- set up once by name, picked per radio")
        b = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda _b: __import__("ifaces_gtk").open_window(self.w))
        r.add_suffix(b)
        r.set_activatable_widget(b)
        g.add(r)
        r = Adw.ActionRow(title="TNCs",
                          subtitle="VHF/UHF KISS TNCs for APRS and the mesh: Set up, Test, Test PTT")
        b = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda _b: self.w.open_tncs())
        r.add_suffix(b)
        r.set_activatable_widget(b)
        g.add(r)
        page.add(g)
        self.radios_group, self.ctl_rows = g, {}

        g = Adw.PreferencesGroup(
            title="Radio setup",
            description="Switch a radio between your saved data and voice setups. Save each one first "
                        "from the ⋯ menu, with the radio set up the way you want it.")
        import data_setup
        self.auto_data = Adw.SwitchRow(
            title=data_setup.SWITCH, subtitle=data_setup.SWITCH_NOTE,
            active=data_setup.enabled(self.w.cfg))
        self.auto_data.connect("notify::active", lambda r, _p: self.w.set_auto_data(r.get_active()))
        g.add(self.auto_data)
        for radio, rc in self.w.cfg["radios"].items():
            g.add(self._setup_row(radio, rc))
        self.setup_group = g
        page.add(g)

        g = Adw.PreferencesGroup(title="Audio")
        r = Adw.ActionRow(title="Level check",
                          subtitle="Sound card level and tone for Mercury -- run it with the HF stack stopped")
        b = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda _b: self.w.open_level_check())
        r.add_suffix(b)
        r.set_activatable_widget(b)
        g.add(r)
        fold = Adw.SwitchRow(
            title="Lighter listening",
            subtitle="Mercury's cheaper search for incoming signals: about 40 % less CPU while it listens, the "
                     "same calls heard in Mercury's tests. Mercury 1.9.29 and newer; used the next time it starts.",
            active=bool(self.w.cfg["mercury"].get("rx_acq_fold")))
        fold.connect("notify::active", lambda r, _p: self.w.set_rx_acq_fold(r.get_active()))
        g.add(fold)
        self.fold_row = fold
        page.add(g)

        page = self.pages["status"]
        g = Adw.PreferencesGroup(title="Status")
        for key, title in (("rigctld", "rigctld"), ("mercury", "Mercury"), ("connector", "mercury-connector"),
                           ("holder", "Using Mercury"),
                           ("modem73", "modem73"), ("rnsd", "rnsd"), ("nomadnet", "Propagation node (NomadNet)"),
                           ("meshchatx", "MeshChatX"),
                           ("anytone", "TNC"), ("mercury_version", "Mercury version"),
                           ("gps", "GPS"), ("clock", "Clock"), ("packages", "Packages")):
            row = Adw.ActionRow(title=title, subtitle="…")
            light = self.Light()
            row.add_prefix(light)
            g.add(row)
            self.status[key] = (row, light)
        pr = Adw.ActionRow(title="Programs", subtitle="Mercury, the connector, Pat, Reticulum, MeshChatX, WS, JS8Call, "
                                                      "GridTracker: installed (and which version), or how to get them")
        pb = Gtk.Button(label="Check…", valign=Gtk.Align.CENTER)
        pb.connect("clicked", lambda _b: __import__("programs_gtk").open_window(self.w))
        pr.add_suffix(pb)
        g.add(pr)
        page.add(g)

        self.pages["look"].add(self._look_group())
        self.pages["aprs"].add(self._aprs_group())
        self._net_grps = self._net_groups()
        for grp in self._net_grps:
            self.pages["net"].add(grp)
        self.pages["home"].add(self._relay_group())
        self.pages["features"].add(self._features_group())
        self.pages["gps"].add(self._gps_group())
        import maps_gtk
        self.maps = maps_gtk.MapsSettings(self.w)
        for grp in self.maps.groups():
            self.pages["maps"].add(grp)

        g = Adw.PreferencesGroup(title="Versions and updates")
        r = Adw.ActionRow(title="OffGrid Comms", subtitle="checking for updates…")
        self.upd_light = self.Light()
        r.add_prefix(self.upd_light)
        self.upd_btn = Gtk.Button(label="Update", valign=Gtk.Align.CENTER, visible=False)
        self.upd_btn.add_css_class("suggested-action")
        self.upd_btn.connect("clicked", lambda _b: self._ask_update())
        r.add_suffix(self.upd_btn)
        b = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Check now")
        b.add_css_class("flat")
        b.connect("clicked", lambda _b: self._check_updates(force=True))
        r.add_suffix(b)
        g.add(r)
        self.upd_row = r
        self.ver_rows = {}
        for key, title in (("connector", "mercury-connector"), ("pat", "Pat")):
            vr = Adw.ActionRow(title=title, subtitle="…")
            g.add(vr)
            self.ver_rows[key] = vr
        page.add(g)
        self._read_versions()

        a = Gio.SimpleAction.new("save-setup", GLib.VariantType.new("s"))
        a.connect("activate", lambda _a, p: self.save_setup(*p.get_string().split("|", 1)))
        self.w.app.add_action(a)
        a = Gio.SimpleAction.new("starter-setups", GLib.VariantType.new("s"))
        a.connect("activate", lambda _a, p: self.starter_setups(p.get_string()))
        self.w.app.add_action(a)

        root = Adw.PreferencesPage()
        g = Adw.PreferencesGroup()
        self.section_rows = {}
        for key, title, sub, icon in self.SECTIONS:
            r = Adw.ActionRow(title=title, subtitle=sub, activatable=True)
            r.add_prefix(Gtk.Image.new_from_icon_name(icon))
            r.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            r.connect("activated", lambda _r, k=key: self.open_section(k))
            g.add(r)
            self.section_rows[key] = r
        root.add(g)
        self.nav = Adw.NavigationView()
        self.nav.add(Adw.NavigationPage(title="Systems", tag="root", child=root))
        self.refresh()
        return self.nav

    def open_section(self, key):
        """Show one Systems page (also from elsewhere: open_section('aprs'))."""
        title = next(t for k, t, _s, _i in self.SECTIONS if k == key)
        if key == "net":
            self._net_rebuild()
        if key == "radioinfo":
            if not hasattr(self, "radio_info"):
                import radio_info_page
                self.radio_info = radio_info_page.RadioInfo(self, self.pages["radioinfo"])
            self.radio_info.fill()
        page = self.pages[key]
        dash = getattr(self.w, "station_dash", None)
        if dash is not None and not dash.tab["setup"].get_active():   # Console: to the Setup tab
            dash.tab["setup"].set_active(True)
        if page.get_parent() is not None:              # already shown once: take it back
            old = page.get_parent()
            while old is not None and not isinstance(old, Adw.ToolbarView):
                old = old.get_parent()
            if old is not None:
                old.set_content(None)
        self.nav.pop_to_tag("root")
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        tv.add_top_bar(hb)
        tv.set_content(page)
        self.nav.push(Adw.NavigationPage(title=title, tag=key, child=tv))

    def _section_badges(self):
        """Root-list subtitles that say when something needs you."""
        if not hasattr(self, "section_rows"):
            return
        sub = next(s for k, _t, s, _i in self.SECTIONS if k == "status")
        warn = []
        if getattr(self, "_deps", None):
            warn.append("packages missing")
        if getattr(self, "upd_btn", None) and self.upd_btn.get_visible():
            warn.append("update waiting")
        self.section_rows["status"].set_subtitle(("⚠ " + ", ".join(warn)) if warn else sub)

    def _setup_row(self, radio, rc):
        import radio_profile
        pid = radio_profile.profile_id(rc)
        row = Adw.ActionRow(title=radio, subtitle="")
        box = Gtk.Box(valign=Gtk.Align.CENTER)
        box.add_css_class("linked")
        btns = {}
        for name in SETUPS:
            b = Gtk.Button(label=name.upper())
            b.add_css_class("setup-btn")
            b.connect("clicked", lambda _b, r=radio, n=name: self.clicked(r, n))
            box.append(b)
            btns[name] = b
        row.add_suffix(box)
        if pid:
            menu = Gio.Menu()
            for name in SETUPS:
                menu.append(f"Save {radio} setup as {name.upper()}…",
                            f"app.save-setup({GLib.Variant('s', f'{radio}|{name}').print_(False)})")
            if pid in ("tx500", "tx500mp"):
                menu.append("Load Lab599's starting DATA and VOICE…",
                            f"app.starter-setups({GLib.Variant('s', radio).print_(False)})")
            mb = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu, valign=Gtk.Align.CENTER,
                                tooltip_text="Save setups")
            mb.add_css_class("flat")
            row.add_suffix(mb)
        self.setup[radio] = {"row": row, "btns": btns, "pid": pid}
        return row

    # ------------------------------------------------------------ refresh

    CONTROLS = {2050: ("controls", "Battery, clock, DIG gain and power, receive helpers, memory channels")}

    def _sync_control_rows(self):
        """A '<radio> controls' row for each radio OffGrid has extra controls for (the TX-500)."""
        if not hasattr(self, "ctl_rows"):
            return
        want = {r: rc for r, rc in self.w.cfg["radios"].items() if rc.get("hamlib_model") in self.CONTROLS}
        if getattr(self.w, "radio_panel", None):
            self.w.radio_panel.sync()                 # the picked radio may have become (or stopped being) a TX-500
        for r in list(self.ctl_rows):
            if r not in want:
                self.radios_group.remove(self.ctl_rows.pop(r))
        for r, rc in want.items():
            if r not in self.ctl_rows:
                what, sub = self.CONTROLS[rc["hamlib_model"]]
                row = Adw.ActionRow(title=f"{r} {what}", subtitle=sub)
                b = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, name=r: self.open_controls(name))
                row.add_suffix(b)
                row.set_activatable_widget(b)
                self.radios_group.add(row)
                self.ctl_rows[r] = row

    def open_controls(self, radio):
        import tx500_gtk
        return tx500_gtk.open_window(self.w, radio)

    def _sync_setup_rows(self):
        """Radios added or removed in Radio profiles."""
        self._sync_control_rows()
        radios = self.w.cfg["radios"]
        for radio in list(self.setup):
            if radio not in radios:
                self.setup_group.remove(self.setup.pop(radio)["row"])
        for radio, rc in radios.items():
            if radio not in self.setup:
                self.setup_group.add(self._setup_row(radio, rc))

    def refresh(self):
        self._sync_setup_rows()
        for radio in self.setup:
            self._refresh_setup(radio)
        st = self.w.stack

        def proc(p):
            return bool(p and p.is_running)
        rig = proc(st.rigctld) or proc(self._temp_rigctld)
        rig_for = st.rigctld_radio if proc(st.rigctld) else ("radio setup" if rig else "")
        items = {
            "rigctld": (rig, f"running for {rig_for}" if rig else "stopped"),
            "mercury": (st.mercury_running, "running" if st.mercury_running else "stopped"),
            "connector": (st.connector_running, "running" if st.connector_running else
                          ("paused (Mercury lent out)" if st.mail_paused else "stopped")),
            "modem73": (st.modem73_running, "running" if st.modem73_running else "stopped"),
            "meshchatx": (proc(st.meshchatx), "running" if proc(st.meshchatx) else "stopped"),
        }
        rn = getattr(self.w.lights.get("rnsd"), "_color", "gray")
        items["rnsd"] = (rn == "green", {"green": "up", "red": "not running"}.get(rn, "unknown"))
        nn = getattr(self.w, "_nn_state", None)            # the Radio page's NomadNet row keeps it current
        if nn:
            import nomadnet_svc
            st_, mode = nn
            how = {"button": "when you press Start", "offgrid": "with OffGrid",
                   "login": "with the computer"}[mode]
            items["nomadnet"] = (st_["active"], ("not set up on this computer" if not st_["installed"] else
                                                 f"{'running' if st_['active'] else 'stopped'} · starts {how}"))
        self._check_mercury_version()
        bound = self.w.anytone.is_bound()
        items["anytone"] = (bound, f"{self.w.anytone.name}: {self.w.anytone.device_path}" if bound else f"{self.w.anytone.name}: not connected")
        for key, (on, text) in items.items():
            row, light = self.status[key]
            light.set_color("green" if on else ("red" if text == "not running" else "gray"))
            row.set_subtitle(text)
        if time.time() >= getattr(self, "_deps_next", 0):
            import deps
            self._deps = deps.missing()
            self._deps_next = time.time() + 600
        if hasattr(self, "igate_row"):
            self.igate_row.set_subtitle(self.w.igate_status())
        self._section_badges()
        row, light = self.status["packages"]
        if self._deps:
            light.set_color("orange")
            row.set_subtitle("Missing: " + "; ".join(f"{p} ({', '.join(w)})" for p, w in self._deps)
                             + " -- ./update.sh offers to install them")
            row.set_subtitle_lines(0)
        else:
            light.set_color("green")
            row.set_subtitle("all installed")
        self._refresh_holder()
        self._refresh_gps_clock()
        self._check_updates()
        row, light = self.status["mercury_version"]
        if self._ver:
            light.set_color(self._ver[0])
            row.set_subtitle(self._ver[1])
        else:
            row.set_subtitle("checking…")

    # ------------------------------------------------------------ GPS and clock

    LIGHT = {"green": "green", "orange": "orange", "grey": "gray"}

    def _refresh_gps_clock(self, now=None):
        """Every 15 s, off the main thread (gpsd can take a second or two).
        No GPS is grey and quiet, never a warning."""
        now = time.monotonic() if now is None else now
        if self._gc_running or now - self._gc_checked < 15:
            self._show_gps_clock()
            return
        self._gc_checked, self._gc_running = now, True

        def work():
            g, c = gps_clock.gps_status(), gps_clock.clock_status()
            GLib.idle_add(self._gps_clock_read, g, c)
        threading.Thread(target=work, daemon=True).start()

    def _gps_clock_read(self, g, c):
        g = self._radio_gps(g)
        self.gps, self.clock, self._gc_running = g, c, False
        self._show_gps_clock()
        self._push_js8_grid()
        if hasattr(self.w, "_update_status_line"):
            self.w._update_status_line()

    def _radio_gps(self, g):
        """No fix here and Systems > GPS says use the radio's: a UV-PRO's fresh fix instead."""
        if (g or {}).get("fix", 0) >= 2 or not (self.w.cfg.get("gps") or {}).get("radio_gps"):
            return g
        pos = self.w.uvpro_gps() if hasattr(self.w, "uvpro_gps") else None
        if not pos:
            return g
        out = dict(g or {})
        out.update(present=True, fix=3 if pos.get("alt_m") else 2, lat=pos["lat"], lon=pos["lon"],
                   grid=gps_clock.maidenhead(pos["lat"], pos["lon"], 6), source=self.w.anytone.name)
        if pos.get("acc"):
            out["acc"] = pos["acc"]
        return out

    def grid(self):
        return self.gps.get("grid") if self.gps else None

    # ------------------------------------------------------------ the Net (net.py)

    def _net_groups(self):
        import net_app
        c = net_app.nc(self.w)
        g = Adw.PreferencesGroup(
            title="The Net",
            description="Mercury's broadcast chat: short plain-text lines everyone on this frequency hears, "
                        "the same lines Mercury's own app sends, so stations on stock Mercury join in too. "
                        "No delivery check and nothing private -- mail stays mail. It runs while Mercury does, "
                        "on the NET tab in Messages.")
        on = Adw.SwitchRow(title="Net on", subtitle="Listen on Mercury's broadcast port (receiving never "
                           "transmits)", active=bool(c.get("enabled")))
        on.connect("notify::active", lambda r, _p: self._net_set("enabled", r.get_active()))
        g.add(on)
        start = Adw.ComboRow(title="Starts", subtitle="By hand: Start and Stop on the NET tab",
                             model=Gtk.StringList.new(["When Mercury starts", "By hand"]),
                             selected=1 if c.get("start") == "manual" else 0)
        start.connect("notify::selected",
                      lambda r, _p: self._net_set("start", "manual" if r.get_selected() == 1 else "auto"))
        g.add(start)
        g2 = Adw.PreferencesGroup(
            title="I'm here",
            description="Only when you press it: your callsign, the dial frequency and 2300 Hz, on the "
                        "robust mode every Mercury hears. Never by itself -- an automatic beacon may be "
                        "limited to some band segments. Off at EMCON 4, like every other send.")
        grid = Adw.SwitchRow(title="Add the grid square",
                             subtitle="Four characters (about 70 x 100 miles). Off: no location on the air",
                             active=bool(c.get("grid")))
        grid.connect("notify::active", lambda r, _p: self._net_set("grid", r.get_active()))
        g2.add(grid)
        keeps = ["day", "week", "month", "forever"]
        g3 = Adw.PreferencesGroup(title="Keeping",
                                  description="Lines and stations heard older than this go. Save chat (on the "
                                              "NET tab) keeps a copy as a text file.")
        keep = Adw.ComboRow(title="Keep the Net for",
                            model=Gtk.StringList.new(["A day", "A week", "A month", "As long as it's here"]),
                            selected=keeps.index(c.get("keep", "week")) if c.get("keep", "week") in keeps else 1)
        keep.connect("notify::selected", lambda r, _p: self._net_keep(keeps[r.get_selected()]))
        g3.add(keep)
        ign = c.get("ignore") or []
        ig = Adw.ExpanderRow(title="Ignored callsigns",
                             subtitle=(", ".join(ign) if ign else "None -- long-press a line or a station to ignore it"))
        for call in ign:
            r = Adw.ActionRow(title=call)
            b = Gtk.Button(label="Unignore", valign=Gtk.Align.CENTER, css_classes=["flat"])
            b.connect("clicked", lambda _b, cc=call: self._net_unignore(cc))
            r.add_suffix(b)
            ig.add_row(r)
        g3.add(ig)
        self.net_rows = {"enabled": on, "start": start, "grid": grid, "keep": keep, "ignore": ig}
        return [g, g2, g3]

    def _net_keep(self, keep):
        import net_app
        self._net_set("keep", keep)
        st = getattr(self.w, "net_store", None)
        if st is not None:
            st.keep = keep
            st.save()
            net_app._refresh(self.w)

    def _net_unignore(self, call):
        import net_app
        net_app.ignore(self.w, call, on=False)
        self._net_rebuild()

    def _net_rebuild(self):
        page = self.pages["net"]
        for grp in getattr(self, "_net_grps", []):
            page.remove(grp)
        self._net_grps = self._net_groups()
        for grp in self._net_grps:
            page.add(grp)

    def _net_set(self, key, value):
        import net_app
        c = net_app.nc(self.w)
        if c.get(key) == value:
            return
        c[key] = value
        import config as cfgmod
        cfgmod.save_config(self.w.cfg, changed=["net"])
        self.w._log(f"[net] {key}: {value}")
        net_app.tick(self.w)
        panels = getattr(self.w, "net_panels", None)
        if panels is not None:
            panels.refresh()

    def _gps_group(self):
        gc = self.w.cfg.setdefault("gps", {})
        g = Adw.PreferencesGroup(
            title="GPS",
            description="Only does anything when a GPS is plugged in. Set per computer.")
        show = Adw.SwitchRow(title="Grid square in the status line", active=bool(gc.get("show_grid")))
        show.connect("notify::active", lambda r, _p: self._set_gps("show_grid", r.get_active()))
        g.add(show)
        send = Adw.SwitchRow(title="Send the grid square to WS (WSJT-X) and JS8Call",
                             subtitle="Written into their settings when opened from Other apps; JS8Call also "
                                      "live through its API (port 2442). Leave off if something else already "
                                      "sets their grid.",
                             active=bool(gc.get("send_grid")))
        send.connect("notify::active", lambda r, _p: self._set_gps("send_grid", r.get_active()))
        g.add(send)
        levels = [k for k, _l in gps_clock.LOCATION_LEVELS]
        for key, title, sub, labels in (
                ("loc_hf", "Location in HF mail", "To your stations and home",
                 ["Off", "Grid square", "Exact position"]),
                ("loc_outside", "Location in email and texts", "To family and anyone else",
                 ["Off", "Grid square", "Exact position + map link"])):
            row = Adw.ComboRow(title=title, subtitle=sub, model=Gtk.StringList.new(labels))
            cur = gc.get(key) or ("exact" if key == "loc_hf" else "off")
            row.set_selected(levels.index(cur) if cur in levels else 0)
            row.connect("notify::selected", lambda r, _p, key=key: (self._set_gps(key, levels[r.get_selected()]),
                                                                     self.w.reset_location_pins()))
            g.add(row)
        rg = Adw.SwitchRow(title="Use a UV-PRO's GPS when this computer has none",
                           subtitle="Only while it's connected, locked, and its fix is under 5 minutes old.",
                           active=bool(gc.get("radio_gps")))
        rg.connect("notify::active", lambda r, _p: self._set_gps("radio_gps", r.get_active()))
        g.add(rg)
        ap = Adw.SwitchRow(title="Home may put my HF position on APRS",
                           subtitle="Your say, sent with each HF position. Home only forwards it if this is on "
                                    "and home is set to: to its own APRS server, or to APRS-IS, where it's public "
                                    "(aprs.fi) and stays in its history. Off: home keeps it to itself.",
                           active=bool(gc.get("aprs_ok")))
        ap.connect("notify::active", lambda r, _p: self._set_gps("aprs_ok", r.get_active()))
        g.add(ap)
        return g

    def _set_gps(self, key, value):
        gc = self.w.cfg.setdefault("gps", {})
        if gc.get(key) == value:
            return
        gc[key] = value
        cfgmod.save_config(self.w.cfg, changed=["gps"])
        self._js8_sent = None
        self.w._update_status_line()

    _js8_sent = None

    def _push_js8_grid(self):
        """While JS8Call runs, keep its grid matching the GPS (only if switched on)."""
        gc = self.w.cfg.get("gps") or {}
        grid = self.grid()
        if not (gc.get("send_grid") and grid) or grid == self._js8_sent:
            return
        if "js8call" not in other_apps.running():
            self._js8_sent = None
            return
        port = int(gc.get("js8_api_port") or 2442)

        def work():
            ok, text = gps_push.js8_set_grid(grid, port=port)
            GLib.idle_add(self._js8_pushed, grid, ok, text)
        threading.Thread(target=work, daemon=True).start()

    def _js8_pushed(self, grid, ok, text):
        if ok:
            self._js8_sent = grid
            self.w._log(f"[gps] {text}")
        elif self._js8_sent != "failed":
            self._js8_sent = "failed"          # say it once, not every 15 s
            self.w._log(f"[gps] {text} -- turn the API on in JS8Call (Settings > Reporting) for live updates")

    def _show_gps_clock(self):
        lent = bool(getattr(self.w, "_lent", False))
        rows = {"gps": gps_clock.gps_row(self.gps)}
        if self.clock:
            rows["clock"] = gps_clock.clock_row(self.clock, lent)
        for key, (colour, text, value) in rows.items():
            row, light = self.status[key]
            light.set_color(self.LIGHT.get(colour, "gray"))
            row.set_subtitle(f"{value} · {text}" if text else value)

    def make_signal_group(self):
        """Signal to home -- shown on the Radios page."""
        self.sig_group = Adw.PreferencesGroup(title="Signal to home",
                                              description="What has worked, per band (times in UTC)")
        self.sig_rows = []
        self.refresh_signal()
        return self.sig_group

    # ------------------------------------------------------------ look

    def _look_group(self):
        ui = self.w.cfg.setdefault("ui", {})
        g = Adw.PreferencesGroup(title="Look")
        names = [k for k, _l in themes.CHOICES]
        row = Adw.ComboRow(title="Theme", subtitle="Night is all red on black, for your night vision",
                           model=Gtk.StringList.new([lbl for _k, lbl in themes.CHOICES]))
        cur = themes.name_of(ui.get("theme"))
        row.set_selected(names.index(cur) if cur in names else 0)
        row.connect("notify::selected", lambda r, _p: self._set_ui("theme", names[r.get_selected()]))
        g.add(row)
        sizes = [v for v, _l in themes.SIZES]
        srow = Adw.ComboRow(title="Text size", subtitle="Standard is a bit larger on the tablet",
                            model=Gtk.StringList.new([lbl for _v, lbl in themes.SIZES]))
        cur = ui.get("gtk_scale")
        srow.set_selected(sizes.index(cur) if cur in sizes else 0)
        srow.connect("notify::selected", lambda r, _p: self._set_ui("gtk_scale", sizes[r.get_selected()]))
        g.add(srow)
        return g

    # ------------------------------------------------------------ station key

    def _key_subtitle(self):
        try:
            if keys.have_key():
                return "Fingerprint: " + keys.fingerprint(keys.station_pub(create=False))
        except keys.KeyError_ as e:
            return str(e)
        return "Signs plans from this computer -- made the first time it's needed"

    def show_key(self):
        call = (self.w.cfg.get("mercury", {}).get("mycall") or "this station").upper()
        try:
            pub = keys.station_pub()
        except keys.KeyError_ as e:
            self.w.alert("No station key", str(e))
            return
        self.key_row.set_subtitle(self._key_subtitle())
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        w = Adw.ActionRow(title=GLib.markup_escape_text(keys.fingerprint(pub)), subtitle="Fingerprint words")
        lb.append(w)
        lb.append(Adw.ActionRow(title=keys.fingerprint_hex(pub), subtitle="The same, as numbers"))
        k = Adw.ActionRow(title="Public key", subtitle=pub, subtitle_selectable=True)
        lb.append(k)

        def done(rid):
            if rid == "copy":
                Gdk.Display.get_default().get_clipboard().set(keys.pub_file_text(call, pub))
                self.w.toast("Public key copied")
            elif rid == "save":
                self._save_pub(call, pub)
            elif rid == "new":
                self._new_key()
        self.w.ask(f"{call}'s station key",
                   "Another station compares these six words the first time it trusts a file from here. "
                   "Only the public key is shown or shared; the private part never leaves this computer.",
                   done, [("close", "Close", None), ("new", "New key…", "destructive"), ("copy", "Copy", None),
                          ("save", "Save .pub…", "suggested")], default="close", extra=lb)

    def _save_pub(self, call, pub):
        import plans_gtk
        dlg = Gtk.FileDialog(title="Save the public key", initial_name=f"{call}.pub")
        usb = plans_gtk._usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))

        def done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            try:
                with open(gf.get_path(), "w") as f:
                    f.write(keys.pub_file_text(call, pub))
            except OSError as e:
                self.w.alert("Not saved", str(e))
                return
            self.w.toast(f"Saved {call}.pub -- add it to the plan on the master's computer")
        dlg.save(self.w._top_window(), None, done)

    def _new_key(self):
        def go():
            try:
                pub = keys.new_key()
            except keys.KeyError_ as e:
                self.w.alert("Not changed", str(e))
                return
            self.w._log(f"[keys] new station key: {keys.fingerprint(pub)}")
            self.key_row.set_subtitle(self._key_subtitle())
            self.w.alert("New key made", "Put it in the plan again (Plans > Look > Keys), and share the new "
                                         "version. Other stations will warn that this station's key changed "
                                         "until they check the new words.")
        self.w.confirm("Make a new station key?", "Only for a lost, copied or rebuilt computer. Files this "
                                                  "station signed before stay valid only where the old key is "
                                                  "still trusted.", go, yes="New key", destructive=True)

    def _aprs_group(self):
        a = self.w.cfg.setdefault("aprs", {})
        g = Adw.PreferencesGroup(title="APRS",
                                 description="APRS chat over the TNC (Radios page > VHF > APRS). Everything on "
                                             "APRS is public -- it shows up on aprs.fi.")
        rows = (("call", "Callsign (blank = " + (self.w.cfg["mercury"].get("mycall") or "mercury.mycall") + ")"),
                ("freq_mhz", "Frequency, MHz (TUNE puts the radio here; same as the TNCs window)"),
                ("path", "Path (WIDE1-1,WIDE2-1; blank = direct only)"))
        for key, title in rows:
            r = Adw.EntryRow(title=title, show_apply_button=True)
            r.set_text(str(a.get(key, "") if a.get(key) is not None else ""))
            r.connect("apply", lambda row, k=key: self._set_aprs(k, row))
            g.add(r)

        import aprs
        pc = a.setdefault("position", {})
        modes = [("off", 0, "Off"), ("manual", 0, "By hand only (Messages > VHF > Send my position)"),
                 ("auto", 10, "Every 10 min"), ("auto", 20, "Every 20 min"), ("auto", 30, "Every 30 min"),
                 ("auto", 60, "Every hour")]
        cur = next((i for i, (m, n, _l) in enumerate(modes)
                    if m == pc.get("mode", "off") and (m != "auto" or n == int(pc.get("every_min") or 30))), 0)
        r = Adw.ComboRow(title="Position reports", model=Gtk.StringList.new([lb for _m, _n, lb in modes]))
        r.set_selected(cur)

        def mode(row, _p):
            m, n, _l = modes[row.get_selected()]
            pc["mode"] = m
            if n:
                pc["every_min"] = n
            self._aprs_saved(f"position {m}" + (f" every {n} min" if n else ""))
        r.connect("notify::selected", mode)
        g.add(r)
        syms = aprs.SYMBOLS
        r = Adw.ComboRow(title="Symbol on the map", model=Gtk.StringList.new([n for _s, n in syms]))
        r.set_selected(next((i for i, (sy, _n) in enumerate(syms) if sy == pc.get("symbol", "/[")), 0))
        r.connect("notify::selected", lambda row, _p: (pc.__setitem__("symbol", syms[row.get_selected()][0]),
                                                       self._aprs_saved("symbol")))
        g.add(r)
        r = Adw.SwitchRow(title="Grid square only", subtitle="Send the middle of your grid square (DM12xx), not where you are -- shows on aprs.fi as a box",
                          active=bool(pc.get("grid_only")))
        r.connect("notify::active", lambda row, _p: (pc.__setitem__("grid_only", row.get_active()),
                                                     self._aprs_saved("grid only")))
        g.add(r)
        r = Adw.SwitchRow(title="Follow the plan",
                          subtitle="Automatic positions and the public iGate only at EMCON 1 and level 1; a "
                                   "position sent by hand above that asks first",
                          active=bool(a.get("follow_plan", True)))
        r.connect("notify::active", lambda row, _p: (a.__setitem__("follow_plan", row.get_active()),
                                                     self._aprs_saved("follow the plan")))
        g.add(r)

        ig = a.setdefault("igate", {})
        r = Adw.SwitchRow(title="RX iGate", subtitle="Pass what this station hears up to APRS-IS (receive only "
                                                     "-- nothing from the internet goes on the air)",
                          active=bool(ig.get("on")))
        r.connect("notify::active", lambda row, _p: (ig.__setitem__("on", row.get_active()), self._aprs_saved("igate")))
        g.add(r)
        servers = [("public", "Public APRS-IS (shows on aprs.fi)"), ("custom", "Custom server (your aprsc, the Zima)")]
        r = Adw.ComboRow(title="iGate server", model=Gtk.StringList.new([n for _k, n in servers]))
        r.set_selected(1 if ig.get("server") == "custom" else 0)
        r.connect("notify::selected", lambda row, _p: (ig.__setitem__("server", servers[row.get_selected()][0]),
                                                       self._aprs_saved("igate server")))
        g.add(r)
        r = Adw.EntryRow(title="Custom server (host:port, e.g. 192.168.50.10:14580)", show_apply_button=True)
        r.set_text(f"{ig.get('host')}:{ig.get('port') or 14580}" if ig.get("host") else "")

        def server(row):
            t = row.get_text().strip()
            host, _, port = t.rpartition(":") if ":" in t else (t, "", "14580")
            try:
                port = int(port or 14580)
                if not host or not 0 < port < 65536:
                    raise ValueError
            except ValueError:
                self.w.alert("Not saved", "Host and port, like 192.168.50.10:14580")
                return
            ig.update(host=host, port=port)
            self._aprs_saved("igate custom server")
        r.connect("apply", server)
        g.add(r)
        r = Adw.EntryRow(title="Passcode (blank = worked out from your callsign)", show_apply_button=True)
        r.set_text(str(ig.get("passcode") or ""))
        r.connect("apply", lambda row: (ig.__setitem__("passcode", row.get_text().strip()), self._aprs_saved("passcode")))
        g.add(r)
        r = Adw.SwitchRow(title="Show this iGate on aprs.fi",
                          subtitle="Send this station's position straight to APRS-IS every 30 min while the iGate is "
                                   "connected -- nothing on the air. Follows the plan; Grid square only applies",
                          active=bool(ig.get("beacon")))
        r.connect("notify::active", lambda row, _p: (ig.__setitem__("beacon", row.get_active()),
                                                     setattr(self.w, "_igate_beacon_at", 0),
                                                     self._aprs_saved("igate beacon")))
        g.add(r)
        self.igate_row = Adw.ActionRow(title="iGate", subtitle="off")
        g.add(self.igate_row)
        return g

    def _aprs_saved(self, what):
        cfgmod.save_config(self.w.cfg, changed=["aprs"])
        self.w._log(f"[aprs] settings: {what}")
        if hasattr(self.w, "_igate_check"):
            self.w._igate_check()
            self.igate_row.set_subtitle(self.w.igate_status())

    def _set_aprs(self, key, row):
        import aprs
        v = row.get_text().strip()
        try:
            if key == "call":
                v = aprs.norm_call(v) if v else ""
            elif key == "freq_mhz":
                v = round(float(v), 4)
                if not 28 <= v <= 1300:
                    raise ValueError("that's not a VHF/UHF frequency")
            elif key == "path":
                v = ",".join(x.strip().upper() for x in v.split(",") if x.strip())
                for x in v.split(",") if v else []:
                    aprs.norm_call(x)
        except (ValueError, aprs.Bad) as e:
            self.w.alert("Not saved", str(e).capitalize())
            return
        self.w.cfg.setdefault("aprs", {})[key] = v
        cfgmod.save_config(self.w.cfg, changed=["aprs"])
        row.set_text(str(v))
        self.w._log(f"[aprs] {key} = {v!r}")
        self.w._update_vhf()
        self.w.toast("Saved")

    def _relay_group(self):
        """Relay: a field station that holds mail for another, one hop."""
        mc = self.w.cfg["mercury"]
        me = (mc.get("mycall") or "").upper()
        g = Adw.PreferencesGroup(title="Relay",
                                 description="When home or a direct call doesn't answer, a message can go through "
                                             "another field station instead. One hop: a relay passes mail to the "
                                             "station it's for, never on to home or another relay.")
        opts = [""] + [c.upper() for c in mc.get("field_stations") or [] if c.upper() != me]
        names = ["None"] + opts[1:]
        cur = (mc.get("relay_station") or "").upper()
        if cur and cur not in opts:
            opts.append(cur)
            names.append(cur)
        r = Adw.ComboRow(title="My relay station", subtitle="Offered as \"Send via …\" on unanswered messages",
                         model=Gtk.StringList.new(names))
        r.set_selected(opts.index(cur) if cur in opts else 0)
        r.connect("notify::selected", lambda row, _p: self._set_relay("relay_station", opts[row.get_selected()]))
        g.add(r)
        s = Adw.SwitchRow(title="Relay for other stations",
                          subtitle="Pass on messages other stations send through this one",
                          active=bool(mc.get("relay_for_others")))
        s.connect("notify::active", lambda row, _p: self._set_relay("relay_for_others", row.get_active()))
        g.add(s)
        # Shack in a box: answer as home while the shack is off the air
        self.home_row = Adw.ActionRow()
        self.home_row.set_subtitle_lines(0)
        self.home_btn = Gtk.Button(valign=Gtk.Align.CENTER)
        self.home_btn.connect("clicked", lambda _b: (self.w.hand_back_home() if standin.acting(self.w.cfg["mercury"])
                                                     else self.w.take_over_home()))
        self.home_row.add_suffix(self.home_btn)
        g.add(self.home_row)
        self.refresh_home_row()
        self.relay_grp = g
        g.set_visible(features.on(self.w.cfg, "relay"))
        return g

    def refresh_home_row(self):
        if not hasattr(self, "home_row"):
            return
        mc = self.w.cfg["mercury"]
        home, me = standin.home_call(mc), (mc.get("mycall") or "").upper()
        h = standin.acting(mc)
        self.home_row.set_visible(bool(me) and me != home)
        for c in ("suggested-action", "destructive-action"):
            self.home_btn.remove_css_class(c)
        if h:
            n = len(standin.held(mc))
            self.home_row.set_title(f"Answering as {h}")
            self.home_row.set_subtitle(f"Calls to {h} reach this station; station mail is passed on. "
                                       f"{n} message{'s' if n != 1 else ''} held for home.")
            self.home_btn.set_label("Hand back")
            self.home_btn.add_css_class("suggested-action")
        else:
            self.home_row.set_title(f"Take over as {home}")
            self.home_row.set_subtitle(f"Shack in a box: when {home} is off the air, this station answers for it "
                                       "and holds its mail until you hand back. Never touches the home repeater.")
            self.home_btn.set_label("Take over…")

    def _set_relay(self, key, value):
        mc = self.w.cfg["mercury"]
        if mc.get(key) == value:
            return
        mc[key] = value
        cfgmod.save_config(self.w.cfg, changed=["mercury"])
        self.w._log(f"[relay] {key} = {value!r}")
        self.w._mail_sig = None
        self.w._refresh_mail()

    def _features_group(self):
        g = Adw.PreferencesGroup(title="Features",
                                 description="Switch off what this station doesn't use. Off only hides it -- "
                                             "nothing received or saved is deleted.")
        keys = list(features.PRESETS)
        labels = [f"{t} -- {d}" for t, d, _k in features.PRESETS.values()] + ["Custom (your own mix)"]
        self.preset_row = Adw.ComboRow(title="Preset", model=Gtk.StringList.new(labels))
        cur = features.preset_of(self.w.cfg)
        self.preset_row.set_selected(keys.index(cur) if cur in keys else len(keys))
        self._preset_syncing = False

        def picked(row, _p):
            if self._preset_syncing:
                return
            i = row.get_selected()
            if i >= len(keys):
                return
            features.apply_preset(self.w.cfg, keys[i])
            cfgmod.save_config(self.w.cfg, changed=["features"])
            self._preset_syncing = True
            for k, sw in self.feature_rows.items():
                sw.set_active(features.on(self.w.cfg, k))
            self._preset_syncing = False
            if hasattr(self, "relay_grp"):
                self.relay_grp.set_visible(features.on(self.w.cfg, "relay"))
            self.w._log(f"[ui] features preset {keys[i]}")
            self.w.apply_features()
        self.preset_row.connect("notify::selected", picked)
        g.add(self.preset_row)
        self.feature_rows = {}
        for key, (title, desc) in features.FEATURES.items():
            r = Adw.SwitchRow(title=title, subtitle=GLib.markup_escape_text(desc),   # 'Plan & Nets'
                              active=features.on(self.w.cfg, key))
            r.connect("notify::active", lambda r, _p, k=key: self._set_feature(k, r.get_active()))
            g.add(r)
            self.feature_rows[key] = r
        return g

    def _set_feature(self, key, on):
        if getattr(self, "_preset_syncing", False) or features.on(self.w.cfg, key) == on:
            return
        features.set_on(self.w.cfg, key, on)
        cfgmod.save_config(self.w.cfg, changed=["features"])
        if key == "relay" and hasattr(self, "relay_grp"):
            self.relay_grp.set_visible(on)
        self.w._log(f"[ui] feature {key} {'on' if on else 'off'}")
        self.w.apply_features()
        if hasattr(self, "preset_row"):
            cur, keys = features.preset_of(self.w.cfg), list(features.PRESETS)
            self._preset_syncing = True
            self.preset_row.set_selected(keys.index(cur) if cur in keys else len(keys))
            self._preset_syncing = False

    def _set_ui(self, key, value):
        ui = self.w.cfg.setdefault("ui", {})
        if ui.get(key) == value:
            return
        ui[key] = value
        cfgmod.save_config(self.w.cfg, changed=["ui"])
        self.w.apply_style()

    # ------------------------------------------------------------ signal history

    def refresh_signal(self):
        for r in self.sig_rows:
            self.sig_group.remove(r)
        self.sig_rows = []
        mc = self.w.cfg.get("mercury", {})
        home = (mc.get("peers") or ["HOME"])[0]
        recs = self.w.signal_log.records(peer=home)
        rows = []
        last = signal_log.last_contact(recs)
        if last:
            rows.append(("Last contact", last))
        rows += signal_log.summary(recs)[:4]
        if not rows:
            rows = [("No contacts yet", f"Each call to or from {home} is noted here: band, time, how well each side heard the other, speed")]
        for title, sub in rows:
            r = Adw.ActionRow(title=title, subtitle=sub)
            r.set_subtitle_lines(2)
            self.sig_group.add(r)
            self.sig_rows.append(r)
        return False

    # ------------------------------------------------------------ updates

    def _upd_cfg(self):
        return self.w.cfg.setdefault("updates", {"repo": "~/offgrid-comms-repo", "check_hours": 6, "last_told": ""})

    def _check_updates(self, force=False, now=None):
        """First check a minute after start, then every check_hours. Quiet:
        offline or no login only shows on this row, never a popup."""
        now = time.monotonic() if now is None else now
        if self._upd_running:
            return
        uc = self._upd_cfg()
        every = float(uc.get("check_hours") or 6) * 3600
        due = (now - self._upd_started >= 60) if self._upd_checked is None else (now - self._upd_checked >= every)
        if not (force or due):
            return
        self._upd_running = True
        self._upd_checked = now
        if force:
            self.upd_row.set_subtitle("checking…")

        def work():
            res = updates.check(uc.get("repo") or "~/offgrid-comms-repo")
            GLib.idle_add(self._updates_checked, res, force)
        threading.Thread(target=work, daemon=True).start()

    def _updates_checked(self, res, force=False):
        self._upd_running = False
        self._upd = res
        color, text = updates.describe(res)
        self.upd_light.set_color(color)
        self.upd_row.set_subtitle(text)
        self.upd_btn.set_visible(res.get("state") == "available")
        uc = self._upd_cfg()
        if updates.is_new(res, uc.get("last_told")):
            uc["last_told"] = res["upstream"]
            cfgmod.save_config(self.w.cfg, changed=["updates"])
            self.w.toast(f"OffGrid update available ({res['count']}) -- see Systems")
            self.w._log("[ui] update available: " + "; ".join(res.get("lines", [])[:3]))
        elif force and res.get("state") == "current":
            self.w.toast("OffGrid is up to date")
        return False

    def _read_versions(self):
        mc = self.w.cfg.get("mercury", {})
        cdir = os.path.dirname(os.path.expanduser(mc.get("connector_binary") or "~/mercury-connector/x"))

        def work():
            def run(cmd):
                try:
                    return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
                except (OSError, subprocess.TimeoutExpired):
                    return ""
            conn = run(["git", "-C", cdir, "log", "-1", "--format=%h · %cs"]) or "not found"
            br = run(["git", "-C", cdir, "rev-parse", "--abbrev-ref", "HEAD"])
            pat = (run([self.w.cfg.get("pat", {}).get("binary") or "pat", "version"]).splitlines() or ["not installed"])[0]
            GLib.idle_add(self._versions_read, f"{conn}{' · ' + br if br and br != 'HEAD' else ''}", pat)
        threading.Thread(target=work, daemon=True).start()

    def _versions_read(self, conn, pat):
        self.ver_rows["connector"].set_subtitle(conn)
        self.ver_rows["pat"].set_subtitle(pat)
        return False

    def _ask_update(self):
        res = self._upd or {}
        sh = updates.script(self._upd_cfg().get("repo"))
        if not sh:
            self.w.alert("No update script", "update.sh isn't in the checkout or the app folder.")
            return
        body = "\n".join(res.get("lines", [])) or "Newer OffGrid files are waiting."
        body += ("\n\nThis downloads them, copies them into the app (your settings are kept, the "
                 "old copy is backed up) and runs the tests. The radio keeps running; the update is used "
                 "after a restart.")
        self.w.ask(f"Install {res.get('count', '')} update(s)?", body,
                   lambda rid: self._run_update(sh) if rid == "yes" else None,
                   [("no", "Not now", None), ("yes", "Update", "suggested")], default="yes")

    def _run_update(self, sh):
        self.upd_btn.set_sensitive(False)
        self.upd_row.set_subtitle("updating…")
        env = dict(os.environ, OGC_REPO=os.path.expanduser(self._upd_cfg().get("repo") or "~/offgrid-comms-repo"),
                   OGC_APP=str(HERE))

        def work():
            lines = []
            try:
                p = subprocess.Popen(["bash", str(sh)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, env=env, stdin=subprocess.DEVNULL)
                for line in p.stdout:
                    lines.append(line.rstrip())
                    GLib.idle_add(self.w._log, "[update] " + line.rstrip())
                code = p.wait(timeout=600)
            except (OSError, subprocess.TimeoutExpired) as e:
                code, lines = 1, lines + [str(e)]
            GLib.idle_add(self._update_done, code, lines)
        threading.Thread(target=work, daemon=True).start()

    def _update_done(self, code, lines):
        self.upd_btn.set_sensitive(True)
        self._read_versions()
        self._check_updates(force=True)
        if code != 0:
            self.w.alert("Update didn't finish", "\n".join(lines[-12:]))
            return False
        tests = next((l.strip() for l in lines if l.strip().startswith(("OK", "FAILED", "Ran ", "!! some tests"))), "")
        self.w.ask("Updated", f"{tests}\n\nRestart OffGrid Comms to use it. Restarting stops Mercury and the "
                   "radio software for a moment.", lambda rid: self._restart() if rid == "restart" else None,
                   [("later", "Later", None), ("restart", "Restart now", "suggested")], default="restart")
        return False

    def _backup_row_text(self):
        import backup_gtk
        self.backup_row.set_subtitle(backup_gtk.last_backup_text(self.w.cfg)
                                     + " · a backup holds the station key: keep it, don't share it")

    def _restart(self):
        run = HERE / "run.sh"
        cmd = ["bash", str(run)] if run.exists() else [sys.executable, str(HERE / "main.py")]
        subprocess.Popen(["sh", "-c", 'sleep 4; exec "$@"', "restart", *cmd], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.w.quit_app()

    # ------------------------------------------------------------ who uses Mercury

    HOLDER_EVERY = 5                 # seconds between /proc scans

    def _refresh_holder(self, now=None):
        """The "Using Mercury" light: green when OffGrid's own connector or Pat
        holds Mercury, red when something OffGrid didn't start has it and mail
        is locked out (with a toast the first time), orange when it was lent
        out on purpose with Pause mail."""
        now = time.monotonic() if now is None else now
        st = self.w.stack
        if now - self._holder_checked >= self.HOLDER_EVERY:
            self._holder_checked = now
            hs = mercury_holder.holders(int(self.w.cfg["mercury"]["base_port"])) if st.mercury_running else []
            ours = {}
            if st.connector and st.connector.pid:
                ours[st.connector.pid] = "mercury-connector"
            if st.pat and st.pat.pid:
                ours[st.pat.pid] = "Pat"
            connected = any(h[0] in ours and ours[h[0]] == "mercury-connector" for h in hs)
            if st.connector_running and not connected:
                if self._alone_since is None:
                    self._alone_since = now
            else:
                self._alone_since = None
            alone = 0 if self._alone_since is None else now - self._alone_since
            self._holder = mercury_holder.assess(st.mercury_running, hs, ours, st.mail_paused,
                                                 st.connector_running, alone)
            color, text, foreign = self._holder
            new = [h for h in foreign if h[0] not in self._warned_foreign]
            if color == "red" and new:
                self._warned_foreign.update(h[0] for h in new)
                self.w.toast(f"{mercury_holder.describe(new[0])} has Mercury -- see Systems")
                self.w._log(f"[ui] Using Mercury: {text}")
        row, light = self.status["holder"]
        light.set_color(self._holder[0])
        row.set_subtitle(self._holder[1])

    # ------------------------------------------------------------ Mercury version

    VERSION_RECHECK = 15 * 60        # home's version, at most this often

    def _check_mercury_version(self):
        """Compare this machine's Mercury with home's. In the background, on
        start, then every 15 minutes or as soon as the binary changes."""
        if self._ver_running:
            return
        mc = self.w.cfg["mercury"]
        binary = self.w.stack._find_bin(mc.get("binary", "mercury"), ["~/mercury/mercury", "/usr/bin/mercury"])
        try:
            key = (binary, os.path.getmtime(os.path.expanduser(binary)))
        except (OSError, TypeError):
            key = (binary, None)
        if key == self._ver_key and time.monotonic() - self._ver_checked < self.VERSION_RECHECK:
            return
        self._ver_running = True
        url = mc.get("home_status_url", "")
        home_name = (mc.get("peers") or ["home"])[0]

        def work():
            local = mercury_check.binary_version(binary)
            home = mercury_check.home_version(url)
            GLib.idle_add(self._version_checked, key, mercury_check.summarize(local, home, home_name))
        threading.Thread(target=work, daemon=True).start()

    def _version_checked(self, key, result):
        self._ver_running = False
        self._ver_key, self._ver_checked, self._ver = key, time.monotonic(), result
        if result[2] and not self._ver_warned:
            self._ver_warned = True
            self.w.toast("Mercury here doesn't match home's -- see Systems")
            self.w._log(f"[ui] Mercury version: {result[1]}")
        return False

    def _refresh_setup(self, radio):
        s = self.setup[radio]
        row, btns, pid = s["row"], s["btns"], s["pid"]
        if radio in self.busy:
            return
        if not pid:
            row.set_subtitle("not supported by radio-profile yet")
            for b in btns.values():
                b.set_sensitive(False)
            return
        saved, cur, since = profile_state(pid)
        if not saved:
            text = "no setups saved yet -- ⋯ › Save…"
        elif cur:
            when = since[11:16] if since and len(since) >= 16 else ""
            text = f"last set to {cur.upper()}" + (f" at {when}" if when else "")
        else:
            text = "setup unknown"
        dev = self.w.cfg["radios"][radio].get("device", "")
        if dev and not os.path.exists(dev):
            text += " · not plugged in"
        row.set_subtitle(text)
        for name, b in btns.items():
            b.set_sensitive(name in saved)
            (b.add_css_class if name == cur else b.remove_css_class)("current")

    def _start_busy(self, radio, text):
        self.busy.add(radio)
        s = self.setup[radio]
        s["row"].set_subtitle(text)
        for b in s["btns"].values():
            b.set_sensitive(False)

    def _done(self, radio):
        self._stop_temp_rigctld()
        self.busy.discard(radio)
        self._refresh_setup(radio)
        self.refresh()

    # ------------------------------------------------------------ rigctld

    def _ensure_rigctld(self, radio):
        """True when a rigctld answers for this radio; starts one just for
        this switch if needed (stopped again afterwards)."""
        rc = self.w.cfg["radios"][radio]
        port = rc["rigctld_port"]
        if port_open(port):
            return True, ""
        dev = rc.get("device", "")
        if not dev or not os.path.exists(dev):
            return False, f"the {radio} isn't plugged in ({dev or 'no device set'})"
        cmd = ["rigctld", "-m", str(rc["hamlib_model"]), "-r", dev, "-s", str(rc["baud"]), "-t", str(port)]
        cmd += radio_devices.serial_args(rc)
        self._temp_rigctld = RigctldProcess(f"rigctld ({radio}, radio setup)", cmd)
        if not self._temp_rigctld.start():
            return False, "rigctld didn't start"
        for _ in range(20):
            if port_open(port):
                return True, ""
            if not self._temp_rigctld.is_running:
                break
            time.sleep(0.25)
        return False, "rigctld started but isn't answering -- check the radio's cable and that it's on"

    def _stop_temp_rigctld(self):
        if self._temp_rigctld:
            self._temp_rigctld.stop()
            self._temp_rigctld = None

    def _run(self, pid, radio, *args, timeout=120):
        port = self.w.cfg["radios"][radio]["rigctld_port"]
        cmd = [sys.executable, str(RADIO_PROFILE), pid, *args, "--no-handover", "--rigctld", f"127.0.0.1:{port}"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
            return r.returncode == 0, (r.stdout or "") + (r.stderr or "")
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, str(e)

    # ------------------------------------------------------------ switch

    def _hf_user(self, radio):
        st = self.w.stack
        if st.rigctld_radio != radio:
            return None
        if st.mercury_running:
            return "Mercury"
        if st.modem73_running:
            return "modem73"
        return None

    def clicked(self, radio, name):
        if radio in self.busy:
            return
        user = self._hf_user(radio)
        if user:
            self.w.confirm(
                f"{user} is using the {radio}",
                f"Stop {user} while the {radio} is set for {name.upper()}? Anything queued stays queued; "
                f"start {user} again when you're ready.",
                lambda: self._stop_hf_then(radio, name, user), yes=f"Stop {user}")
            return
        self._dry_run(radio, name)

    def _stop_hf_then(self, radio, name, user):
        if user == "Mercury":
            self.w.stop_mercury()
        else:
            self.w.stack.stop_modem73_and_rigctld()
            self.w._log("[ui] modem73 stopped for radio setup")
        self._stopped_hf = user
        self._dry_run(radio, name)

    def _dry_run(self, radio, name):
        pid = self.setup[radio]["pid"]
        self._start_busy(radio, f"reading the {radio}…")

        def work():
            ok, msg = self._ensure_rigctld(radio)
            if not ok:
                GLib.idle_add(self._fail, radio, f"Can't reach the {radio}", msg)
                return
            ok, out = self._run(pid, radio, name, "--dry-run")
            plan = parse_plan(out) if ok else None
            GLib.idle_add(self._confirm, radio, name, plan, out)
        threading.Thread(target=work, daemon=True).start()

    def _fail(self, radio, heading, body):
        self._done(radio)
        self.w.alert(heading, body.strip()[-1200:] or "radio-profile failed")
        return False

    def _confirm(self, radio, name, plan, out):
        label = name.upper()
        if plan is None:
            return self._fail(radio, f"Couldn't read the {radio}", out)
        notes = [l.lstrip("⚠ ") for l in out.splitlines() if l.startswith("⚠")]
        if not plan:
            self._done(radio)
            if notes:
                self.w.alert(f"{radio} already set for {label}", "\n".join(notes))
            else:
                self.w.toast(f"{radio} already set for {label}")
            return False
        shown = "\n".join(plan[:14]) + (f"\n…and {len(plan) - 14} more" if len(plan) > 14 else "")
        self.w.ask(f"Set the {radio} for {label}?", f"{len(plan)} change(s):\n\n{shown}",
                   lambda rid: self._apply(radio, name) if rid == "yes" else self._done(radio),
                   [("no", "Cancel", None), ("yes", f"Set {label}", "suggested")], default="yes")
        return False

    def _apply(self, radio, name):
        pid = self.setup[radio]["pid"]
        self.setup[radio]["row"].set_subtitle(f"setting the {radio} for {name.upper()}…")
        self.w._log(f"[ui] setting the {radio} for {name.upper()}")

        def work():
            ok, out = self._run(pid, radio, name, "-y")
            GLib.idle_add(self._applied, radio, name, ok, out)
        threading.Thread(target=work, daemon=True).start()

    def _applied(self, radio, name, ok, out):
        label = name.upper()
        for line in out.splitlines():
            if line.strip():
                self.w._log(f"[radio-profile] {line}")
        self._done(radio)
        notes = [l.lstrip("⚠ ") for l in out.splitlines() if l.startswith("⚠")]
        stopped = getattr(self, "_stopped_hf", None)
        self._stopped_hf = None
        again = f"\n\n{stopped} was stopped for this -- start it again when you're ready." if stopped else ""
        if not ok:
            self.w.alert(f"{radio} not fully set for {label}", out.strip()[-1500:])
        elif notes or again:
            self.w.alert(f"{radio} set for {label}", ("\n".join(notes) + again).strip())
        else:
            self.w.toast(f"{radio} set for {label}")
        return False

    # ------------------------------------------------------------ save

    def save_setup(self, radio, name):
        if radio in self.busy or radio not in self.setup or not self.setup[radio]["pid"]:
            return
        user = self._hf_user(radio)
        if user:
            self.w.alert(f"{user} is using the {radio}",
                         f"Stop {user} first, then save -- reading every setting takes a few seconds.")
            return
        self.w.confirm(f"Save the {radio}'s setup as {name.upper()}?",
                       f"Reads the {radio}'s settings as they are right now and stores them as "
                       f"{name.upper()}, replacing the saved one.",
                       lambda: self._save(radio, name), yes="Save")

    def starter_setups(self, radio):
        """The TX-500: DATA and VOICE from Lab599's manual, as a starting point to fine-tune and Save over."""
        import tx500
        import radio_profile
        pid = (self.setup.get(radio) or {}).get("pid")
        if pid not in ("tx500", "tx500mp"):
            return
        rc = self.w.cfg["radios"].get(radio) or {}
        starters = tx500.starters(rc)
        saved, _cur, _since = profile_state(pid)
        lines = []
        for name in SETUPS:
            st = starters[name]["state"]
            lines.append(f"{name.upper()}: " + ", ".join(f"{k} {v}" for k, v in st.items()))

        def go():
            for name in SETUPS:
                radio_profile.save_profile(pid, name, tx500.starter_profile(name, rc), folder=PROFILE_HOME / pid)
            self._refresh_setup(radio)
            self.w._log(f"[radio-profile] {radio}: Lab599's starting DATA and VOICE saved as its setups "
                        f"({', '.join(lines)})")
            # loading only saves them: say so, and offer to put one on the radio right away
            self.w.ask(f"Starting setups saved for the {radio}",
                       f"Nothing on the {radio} has changed yet. Put one on it now? (Later: press DATA or VOICE "
                       "under Radio setups.)",
                       lambda rid: self.clicked(radio, rid) if rid in SETUPS else None,
                       [("later", "Later", None), ("voice", "VOICE now", None), ("data", "DATA now", "suggested")],
                       default="data")
        self.w.confirm(f"Load Lab599's starting setups for the {radio}?",
                       ("This replaces your saved " + " and ".join(n.upper() for n in saved) + ". "
                        if saved else "")
                       + "DATA: DIG mode, 50% power, DIG gain 20 (then set it with TUNE and the MIC meter), "
                         "full RF gain, NR/NB/notch/compressor off, CAT PTT. "
                         "VOICE: the band's sideband, 100% power, mic gain 5, compressor on at 3, AGC 3. "
                         "Filter width, VOX and EQ stay as they are on the radio.\n\n"
                         "Fine-tune on the air, then ⋯ › Save over them.", go, yes="Load")

    def _save(self, radio, name):
        pid = self.setup[radio]["pid"]
        self._start_busy(radio, f"reading the {radio} to save as {name.upper()}…")

        def work():
            ok, msg = self._ensure_rigctld(radio)
            if ok:
                ok, msg = self._run(pid, radio, "save", name)
            GLib.idle_add(self._saved, radio, name, ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _saved(self, radio, name, ok, out):
        self._done(radio)
        if ok:
            self.w._log(f"[radio-profile] {out.strip()}")
            self.w.toast(f"{radio} saved as {name.upper()}")
        else:
            self.w.alert("Not saved", out.strip()[-800:])
        return False

    def shutdown(self):
        self._stop_temp_rigctld()
