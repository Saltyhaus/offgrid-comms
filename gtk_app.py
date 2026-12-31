"""
OffGrid Comms -- GTK 4 / libadwaita user interface.

Same backend as the Tk version (process_manager, modem_control, hf_mail,
bt_kiss, config, levelcheck -- none of them changed); only the window is
new. Why: every machine that runs this is on GNOME Wayland, and Tk runs
there through XWayland, where touch only arrives as XI2 touch events that
Tk never turns into clicks, Tk entries never raise the on-screen keyboard,
and there's no kinetic scrolling. GTK 4 is native Wayland: touch, swipe
scrolling, the GNOME on-screen keyboard and fractional scaling all just
work, on the tablet and the laptop alike.

What changed from the Tk window, on purpose:
  * pages (HF Mail / Radio / Mesh / Log) instead of one long scroll; on a
    narrow screen (tablet in portrait) the page switcher moves to the
    bottom, like a phone app
  * a status strip under the title bar that's always visible: Mercury,
    connector, link, TX, new message, modem73, rnsd
  * the message box is a chat with a compose bar; the GNOME keyboard
    pops up when you tap it -- no custom on-screen pads any more
  * no tray icon: GNOME on Wayland has no tray, and pystray's
    appindicator backend is GTK 3, which can't share a process with
    GTK 4. Closing the window while something is on the air asks whether
    to keep it running in the background; the launcher brings it back.
  * no "Always on top": Wayland doesn't let apps put themselves on top
    (that also removes the lid-close lock-screen problem the Tk version
    had to work around, so the sleep watcher is gone too)
  * starting Mercury with messages in the outbox asks first, because
    they go out on the air as soon as the connector is up

Rollback: run.sh starts this UI; `OGC_UI=tk ./run.sh` (or ui_toolkit:
"tk" in config.json) starts the old one. If GTK 4 / libadwaita aren't
installed, main.py falls back to Tk by itself.
"""

from ui_common import *  # noqa: F401,F403
import callhint  # noqa: E402
import mercury_crypto  # noqa: E402
import mercury_status  # noqa: E402
import rig_recover  # noqa: E402
from page_messages import MessagesMixin  # noqa: E402
from page_plan import PlanMixin  # noqa: E402
from page_radio import RadioMixin  # noqa: E402
from page_vhf import VhfMixin  # noqa: E402
from rig_display_gtk import PAGE_PAD  # noqa: E402


class OffGridWindow(MessagesMixin, PlanMixin, RadioMixin, VhfMixin):
    def __init__(self, app):
        self.app = app
        self.cfg = cfgmod.load_config()
        if mercury_crypto.end_of_session(self.cfg):      # "until HF stops", and HF isn't running yet
            try:
                mercury_crypto.apply_ini(self.cfg)
                cfgmod.save_config(self.cfg, changed=["mercury"])
            except OSError:
                pass
        self._repair_notes = []
        try:
            import repairs
            repairs.undo_test_plan(log=self._repair_notes.append)
        except Exception as e:                       # a repair must never stop OffGrid starting
            self._repair_notes.append(f"[repair] skipped: {e}")
        self.stack = OffGridStack(self.cfg)
        self.anytone = tncmod.Tnc(self.cfg)      # the TNC in use (Systems > Radios and TNCs)
        self.aprs_store = aprs.Store()
        import net_app
        net_app.setup(self)
        self.aprs_link = None
        self._vhf_busy = None
        self._rnsd_stopped_for_aprs = False
        try:                                              # left marked by a crash: Reticulum gets its TNC back
            if tncmod.rnsd_restore():
                print("[vhf] Reticulum config: TNC interface put back (left off by an earlier run)")
        except OSError:
            pass
        self.inhibitor = SleepInhibitor()
        self._recover = rig_recover.Recovery()       # rig control through a sleep or a USB reset
        self._rig_watch_at = 0.0
        self.modem_client = None
        self._modem_connect_stop = threading.Event()
        self.event_q = queue.Queue()
        self._quitting = False
        self._emcon = int(self.cfg.get("emcon") or 1)
        self._burst = None                # EMCON 3: a Send now session in progress (start time)
        self._burst_linked = False
        self._lent = False                # HF radio lent to WSJT-X / JS8Call (rigctld only)
        self._lent_seen = set()           # radio apps seen running since it was lent
        self._lent_asked = False
        self._fsp_load()
        self._notices = notices.load()

        ui = self.cfg.get("ui") or {}
        prof = (ui.get("profile") or "auto").lower()
        self.touch = (prof == "touch") or (prof == "auto" and touchscreen_present())
        print(f"[ui] GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}, "
              f"libadwaita {Adw.get_major_version()}.{Adw.get_minor_version()}, "
              f"profile {'touch' if self.touch else 'desktop'}", flush=True)

        gone = radio_devices.unset_radios(self.cfg["radios"])
        if gone:                                   # placeholders older versions shipped, never set up
            for n in gone:
                self.cfg["radios"].pop(n, None)
            if self.cfg.get("last_radio") in gone:
                self.cfg["last_radio"] = next(iter(self.cfg["radios"]), None)
            cfgmod.save_config(self.cfg, changed=["radios", "last_radio"])
            print(f"[setup] removed radios never set up: {', '.join(gone)}", flush=True)
        radios = list(self.cfg["radios"].keys())
        last = self.cfg.get("last_radio")
        self.radio_names = radios
        self._radio = last if last in radios else (radios[0] if radios else "")
        self._mode = self.cfg.get("last_mode", "Normal")
        if self._mode not in self.cfg["modes"]:
            self._mode = next(iter(self.cfg["modes"]), "Normal")

        self._rxmsg_until = 0.0
        self._link_state = "off"
        self._signal = {"snr": None, "bps": None}
        self.signal_log = signal_log.SignalLog(self.cfg.get("mercury", {}).get("mycall"))
        try:
            hf_mail.purge_trash()        # deleted messages are kept 30 days for undo, then go
        except OSError:
            pass
        self._mail_sig = None
        self._last_queued = None
        self._heard_rows = []
        self._dialogs_open = 0

        self._install_css(ui)
        self._build_window()
        self._sync_status_bar()
        self._refresh_anytone_light()

        threading.Thread(target=self._start_rnsd_worker, daemon=True).start()
        GLib.timeout_add(200, self._poll_events)
        self._sleep_watch = rig_recover.SleepWatch(self._before_sleep, self._after_wake, log=self._log)
        self._sleep_watch.start()
        GLib.timeout_add(2000, self._poll_status)
        GLib.timeout_add(1500, self._poll_network_once)
        GLib.timeout_add(10000, self._poll_network_status)
        self._refresh_mail()

    # ---------------------------------------------------------------- setup

    def _install_css(self, ui):
        self._css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self._css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        sm = Adw.StyleManager.get_default()
        sm.connect("notify::dark", lambda *_a: (self.cfg.get("ui") or {}).get("theme") == "system"
                   and self.apply_style())
        self.apply_style()

    def apply_style(self):
        """(Re)load the theme and text size -- on start and when changed in Systems."""
        ui = self.cfg.get("ui") or {}
        name = themes.name_of(ui.get("theme"))
        sm = Adw.StyleManager.get_default()
        if name == "system":
            sm.set_color_scheme(Adw.ColorScheme.DEFAULT)
            pal = themes.resolve("system", sm.get_dark())
        else:
            pal = themes.resolve(name)
            sm.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT if pal["scheme"] == "light"
                                else Adw.ColorScheme.FORCE_DARK)
        css = themes.css(pal)
        # GTK already follows GNOME's display scaling and text-size setting.
        # On top of that the touch profile makes text and targets a bit
        # bigger; ui.gtk_scale in config.json overrides the factor.
        scale = ui.get("gtk_scale")
        try:
            scale = float(scale) if scale is not None else (1.2 if self.touch else 1.0)
        except (TypeError, ValueError):
            scale = 1.2 if self.touch else 1.0
        scale = min(max(scale, 0.7), 2.5)
        if abs(scale - 1.0) > 0.01:
            css += f"\nwindow.ogc {{ font-size: {11 * scale:.1f}pt; }}\n"
        if self.touch:
            css += ("\nwindow.ogc button { min-height: 40px; min-width: 40px; }"
                    # the top bar's icons too: their own style shrank them under a fingertip (Dec 18)
                    "\nwindow.ogc .sbar menubutton.sb-ic > button { min-height: 38px; min-width: 44px; }"
                    "\nwindow.ogc .light { min-width: 14px; min-height: 14px; }\n")
        try:
            self._css_provider.load_from_string(css)          # GTK >= 4.12
        except AttributeError:
            self._css_provider.load_from_data(css.encode())
        self._console = bool(pal.get("console"))
        self._sync_status_bar()

    def _build_systems_area(self):
        """Systems: the settings list as before; in Console, a STATION dashboard in front of it
        (station_dash_gtk) with Station / Setup tabs."""
        import station_dash_gtk
        nav = self.systems.build()
        self.station_dash = station_dash_gtk.StationDash(self)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True,
                                child=Adw.Clamp(maximum_size=1100, child=self.station_dash.station,
                                                margin_start=PAGE_PAD, margin_end=PAGE_PAD, margin_bottom=12))
        self.systems_stack = Gtk.Stack(vexpand=True)
        self.systems_stack.add_named(sw, "station")
        self.systems_stack.add_named(nav, "setup")
        self.systems_stack.set_visible_child_name("setup")
        self._dash_top = Adw.Clamp(maximum_size=1100, child=self.station_dash.top, margin_top=12,
                                   margin_start=PAGE_PAD, margin_end=PAGE_PAD, margin_bottom=8, visible=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(self._dash_top)
        box.append(self.systems_stack)
        return box

    def _set_narrow(self, on):
        self._narrow = on
        self._sync_nav()

    def _sync_nav(self):
        """Pages: Console + wide = the rail down the left; otherwise the title-bar tabs (wide) or
        the bottom bar (narrow, set by the breakpoint)."""
        if getattr(self, "nav_rail", None) is None:
            return
        console = getattr(self, "_console", False)
        narrow = getattr(self, "_narrow", False)
        rail = console and not narrow
        self._rail_on = rail
        self.nav_rail.box.set_visible(rail)
        self.switcher.set_visible(not rail and not narrow)
        # the Mail menu (Check mail, Pause mail, Pat) lives on the rail's Mail button only while the
        # rail is there: Console at tablet width has the bottom bar instead, and the menu went with
        # the hidden rail -- so it comes back to the top of Messages then
        self.nav_rail.adopt_mail_menu(rail)
        if hasattr(self, "_msg_head_bits"):
            for wdg in self._msg_head_bits:
                wdg.set_visible(not rail and not console)     # Console: the tab row has it all (Dec 20)
            if not rail:
                for wdg in (self.check_top_btn, self.mail_menu_btn):
                    wdg.set_visible(self._band == "hf" or getattr(self, "_msg_all", False))
                if console:                     # Console: Check mail is in the ☰ menu (Dec 22)
                    self.check_top_btn.set_visible(False)
            if console:                         # the ☰ in the tab row, rail or not (Dec 22)
                self.mail_menu_btn.set_visible(True)

    def _sync_status_bar(self):
        """Console theme: the icon status bar (status_bar_gtk) in place of the status line,
        with the TX audio button moved into it. Any other theme: the status line as before."""
        if not hasattr(self, "status_bar"):
            return
        console = getattr(self, "_console", False)
        self._strip.set_visible(not console)
        self.status_bar.box.set_visible(console)
        btn = self.tx_audio.button
        if console:
            self.status_bar.adopt_audio(btn)
        elif btn.get_parent() is not self._strip:
            if btn.get_parent() is not None:
                btn.get_parent().remove(btn)
            self._strip.insert_child_after(btn, self._strip_line)
        self.tx_audio.console(console)
        self._sync_radio_page(console)
        if hasattr(self, "thread_list"):                 # conversation lights vs avatars
            self._render_thread_list()
            self._show_compose()
            self.style_band_switch(console)
            self._render_thread()                        # bubbles: who/time line on top in Console
        if hasattr(self, "station_dash"):                # Systems: Station dashboard / Setup
            self._dash_top.set_visible(console)
            if console:
                self.station_dash.tab["station"].set_active(True)
                self.station_dash.show("station")
            else:
                self.systems_stack.set_visible_child_name("setup")
        if hasattr(self, "net_display"):                 # Plan & Nets: the net screen and cards
            self.net_display.box.set_visible(console)
            self._net_clamp.set_visible(console)
            self._net_scroll.set_visible(console)
            self._plan_page.set_visible(not console)     # the old settings list, other themes only
            if console:
                self.net_display.render()
                self.net_display.cards.render()
        self._sync_nav()
        self._update_status_line()

    def _home_status(self):
        """Home for the status bar: green linked or heard from in the last hour, amber when a
        station is standing in for it, gray otherwise."""
        import standin
        mc = self.cfg["mercury"]
        home = (mc.get("peers") or [""])[0].upper()
        acting = standin.acting(mc)
        if acting:
            return {"call": home, "colour": "orange", "detail": f"Standing in for {acting}."}
        hs = self.home_state()
        if hs["state"] == "standin":
            return {"call": home, "colour": "orange", "detail": standin.state_text(hs) + "."}
        if hs["state"] == "lapsed":
            return {"call": home, "colour": "gray", "detail": standin.state_text(hs) + "."}
        if getattr(self, "_link_state", "") == "connected" and (getattr(self, "_link_peer", "") or "").upper() == home:
            return {"call": home, "colour": "green", "detail": "Linked now."}
        last = None
        for t in getattr(self, "_threads", []):
            if t.get("kind") == "home" and t.get("last") and t["last"].get("direction") != "out":
                last = t["last"]["time"]
        if last is not None:
            mins = int((datetime.now() - last).total_seconds() // 60)
            if mins <= 60:
                return {"call": home, "colour": "green", "detail": f"Heard {mins} min ago."}
            return {"call": home, "colour": "gray", "detail": f"Last heard {last:%a %H:%M}."}
        return {"call": home, "colour": "gray", "detail": "Not heard from yet."}

    def _crypto_snapshot(self):
        """For the ENC lamps (status bar and rig screen): None when there's nothing to show; else
        {"armed", "pending", "link", "text"}. pending: the setting differs from what the running
        Mercury started with -- RESTART, so a setting that isn't in force never looks as if it were."""
        if not self.stack.mercury_running:
            return None
        running = getattr(self.stack, "crypto_running", None)
        if mercury_crypto.pending(self.cfg, running):
            return {"armed": True, "pending": True, "link": None,
                    "auto": mercury_crypto.on_demand(self.cfg),        # it restarts by itself: not a warning
                    "on": mercury_crypto.run_mode(self.cfg) != "off",
                    "text": mercury_crypto.pending_text(self.cfg, running)}
        if not mercury_crypto.armed(self.cfg):
            return None
        link = getattr(self, "_link_crypto", None) if getattr(self, "_link_state", None) == "connected" else None
        return {"armed": True, "pending": False, "link": link, "mode": mercury_crypto.settings(self.cfg)["mode"],
                "text": mercury_crypto.status_text(self.cfg, link, getattr(self, "_link_fp", None))}

    def _status_snapshot(self):
        """What the icon status bar needs (status_bar.model)."""
        st = self.stack
        hf = bool(st.mercury_running or st.modem73_running)
        rc = getattr(st, "rigctld", None)
        snap = {"hf_on": hf, "radio": getattr(st, "rigctld_radio", None) or self.tx_audio.radio(),
                "cat": (rc.is_running if rc is not None else None) if hf else None,
                "mercury": {"running": st.mercury_running, "link": getattr(self.lights["link"], "_color", "gray"),
                            "text": self.status_text.get_label()},
                "outbox": getattr(self, "_outbox_n", 0),
                "emcon": self._emcon, "emcon_name": emcon.name(self._emcon) if self._emcon > 1 else "",
                "net": getattr(self, "_next_net", None),
                "tx": getattr(self.lights["tx"], "_color", "gray") == "red",
                "crypto": self._crypto_snapshot(),
                "now": datetime.now(timezone.utc)}
        if features.on(self.cfg, "vhf") and hasattr(self, "aprs_store"):
            snap["vhf"] = {"state": self._vhf_state(), "text": self.aprs_status_text()}
        if hasattr(self, "systems"):
            g = self.systems.gps or {}
            snap["gps"] = {"present": bool(g.get("present")), "grid": self.systems.grid()}
        snap["home"] = self._home_status()
        if self.battery_box.get_visible():
            snap["battery"] = {"colour": getattr(self.lights["battery"], "_color", "gray"),
                               "label": self.battery_label.get_label()}
        return snap

    @staticmethod
    def _fills_screen(w, h, margin=100):
        """A saved size about as big as a screen: open maximized, so the desktop fits it between its
        own panels. Dec 22: the tablet saved 1280 wide with its dock hidden; with the dock back the
        window ran ~70 px off the right edge (MIXED, the TX lamp and the title buttons cut off)."""
        try:
            mons = Gdk.Display.get_default().get_monitors()
            sizes = [mons.get_item(i).get_geometry() for i in range(mons.get_n_items())]
        except Exception:                        # noqa: BLE001 -- no display info: leave it
            return False
        return any(w >= g.width - margin or h > g.height for g in sizes) if sizes else False

    def _build_window(self):
        win = Adw.ApplicationWindow(application=self.app, title="OffGrid Comms")
        win.add_css_class("ogc")
        w, h, maxed = cfgmod.window_size(self.cfg, (900, 1000) if not self.touch else (800, 1200))
        win.set_default_size(w, h)
        if maxed or self._fills_screen(w, h):
            win.maximize()
        win.set_size_request(360, 480)
        win.connect("close-request", self._on_close_request)
        self.win = win
        self._install_actions()

        self.view = Adw.ViewStack()
        self.view.set_vexpand(True)

        # header: title + page switcher (wide) / title only (narrow)
        header = Adw.HeaderBar()
        self.switcher = Adw.ViewSwitcher(stack=self.view, policy=Adw.ViewSwitcherPolicy.WIDE)
        title_box = Gtk.Box(spacing=10)
        t = Gtk.Label(label="OFFGRID COMMS")
        t.add_css_class("ogc-title")
        c = Gtk.Label(label=self.cfg.get("mercury", {}).get("mycall") or self.cfg.get("callsign", ""))
        c.add_css_class("ogc-call")
        title_box.append(t)
        title_box.append(c)
        header.pack_start(title_box)
        header.set_title_widget(self.switcher)

        menu = Gio.Menu()
        tools = Gio.Menu()
        tools.append("Outbox…", "app.outbox")
        tools.append("Level check…", "app.levelcheck")
        tools.append("List sound cards", "app.soundcards")
        tools.append("Show log", "app.showlog")
        tools.append("Save log to file", "app.savelog")
        menu.append_section(None, tools)
        win_sec = Gio.Menu()
        win_sec.append("Hide window (keep running)", "app.hide")
        win_sec.append("Stop everything and quit", "app.quit")
        menu.append_section(None, win_sec)
        mb = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu")
        header.pack_end(mb)
        # the radio panel (TX-500): its button sits left of the menu, only while such a radio is picked
        import radio_panel
        self.radio_panel = radio_panel.RadioPanel(self)
        header.pack_end(self.radio_panel.button)
        self.stack.before_rigctld.append(self.radio_panel.release)   # HF takes the radio back first
        self.stack.prepare_radio.append(self._data_setup_hook)       # ...and puts it on its DATA setup

        self.switcher_bar = Adw.ViewSwitcherBar(stack=self.view)

        tv = Adw.ToolbarView()
        tv.add_top_bar(header)
        tv.add_top_bar(self._build_status_strip())
        import status_bar_gtk
        self.status_bar = status_bar_gtk.StatusBar(self)      # Console theme's icon bar
        tv.add_top_bar(self.status_bar.box)
        tv.add_top_bar(self._build_level_banner())
        body = Gtk.Box()
        self.nav_rail = None                                  # built once the pages exist
        self._body = body
        # a safety net: if a page ever needs more width than the window has (a screen size or
        # text size nobody tried), it scrolls sideways instead of pushing the whole window past
        # the screen's edge, where the right side (and Radio settings) got cut off
        self.view_scroll = Gtk.ScrolledWindow(child=self.view, hexpand=True,
                                              hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                              vscrollbar_policy=Gtk.PolicyType.NEVER)
        body.append(self.view_scroll)
        self.radio_panel.split.set_content(body)
        self.toasts = Adw.ToastOverlay(child=self.radio_panel.split)
        tv.set_content(self.toasts)
        tv.add_bottom_bar(self.switcher_bar)
        win.set_content(tv)

        # the TX-500 panel beside the page needs the page's narrowest (rail included) plus its own:
        # about 1100 px on a desktop, 1330 with the tablet's bigger text. Below that it lies over
        # the page instead -- side by side it made the window wider than the screen
        side = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {1400 if self.touch else 1150}px"))
        side.add_setter(self.radio_panel.split, "collapsed", True)
        win.add_breakpoint(side)     # first: Adwaita applies the last match, and the
                                     # narrow one below also collapses the panel
        # narrow (tablet portrait / small window): switcher goes to the bottom
        # the rail plus the widest page: ~860 with normal text, ~930 with the tablet's bigger text
        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {980 if self.touch else 860}sp"))
        bp.add_setter(self.switcher_bar, "reveal", True)
        self._narrow = False                                  # the title-bar switcher vs the rail: _sync_nav
        bp.connect("apply", lambda *_a: self._set_narrow(True))
        bp.connect("unapply", lambda *_a: self._set_narrow(False))
        bp.add_setter(self.radio_panel.split, "collapsed", True)
        win.add_breakpoint(bp)

        self.systems = SystemsPage(self, Light)
        self.view.add_titled_with_icon(self._build_mail_page(), "mail", "Messages", "mail-unread-symbolic")
        bp.add_setter(self.mail_split, "collapsed", True)
        self.view.add_titled_with_icon(self._build_radio_page(), "radio", "Radios", "network-wireless-symbolic")
        import map_page_gtk
        import status_bar_gtk
        status_bar_gtk._theme()                          # our icons (the map one) on the search path
        self.map_page = map_page_gtk.MapPage(self)
        self.view.add_titled_with_icon(self.map_page.box, "map", "Map", "ogc-map-symbolic")
        self.view.add_titled_with_icon(self._build_plan_page(), "plan", "Plan & Nets", "security-high-symbolic")
        self.view.add_titled_with_icon(self._build_systems_area(), "systems", "Systems", "emblem-system-symbolic")
        self._log_page = self._build_log_page()          # shown in its own window (Systems > Log)
        self.mail_page = self.view.get_page(self.view.get_child_by_name("mail"))
        import nav_rail_gtk
        self.nav_rail = nav_rail_gtk.NavRail(self)          # Console: the pages down the left
        self._body.prepend(self.nav_rail.box)
        self.view.connect("notify::visible-child-name", self._on_page_changed)
        self.apply_features()
        self.radio_panel.sync()
        GLib.timeout_add_seconds(60, self._checkin_tick)
        self._sleep_watch()

        win.present()
        for n in self._repair_notes:
            self._log(n)
            if "removed" in n:
                GLib.timeout_add_seconds(2, lambda m=n: (self.alert("Fixed: your plan is back", (lambda x: x[0].upper() + x[1:])(m.replace("[repair] ", ""))
                                                                    + "."), False)[1])
        # just restored: check what a backup can't carry (pairings, ports, programs)
        import restore_check
        if restore_check.take_note():
            import backup_gtk
            GLib.timeout_add_seconds(2, lambda: (backup_gtk.check_computer(self, after_restore=True), False)[1])
        # Dec 30: after any restore (OffGrid's, Console's, Timeshift), is the station key the plan's?
        GLib.timeout_add_seconds(3, lambda: (self._key_check(), False)[1])
        # a new computer (no callsign yet): the first-run setup
        if not self.cfg["mercury"].get("mycall") and not self.cfg.get("setup_done"):
            GLib.timeout_add(400, self.open_setup, True)

    def _key_check(self):
        try:
            import fsp, key_check, keys
            if not keys.have_key():
                return
            res = key_check.check(self.cfg["mercury"].get("mycall"), keys.station_pub(create=False), fsp.load_all())
        except Exception as e:                     # noqa: BLE001 -- never in the way of starting
            self._log(f"[keys] couldn't check this station's key against the plan: {e}")
            return
        if not res:
            return
        self._log(f"[keys] this station's key ({res['my_words']}) isn't the one in {res['plan']} "
                  f"({res['plan_words']}) -- home won't trust it")
        if key_check.new_to_warn(res):
            title, body = key_check.text(res, key_check.aside_has_plan_key(res))
            self.alert(title, body)

    def _install_actions(self):
        for name, cb in (("levelcheck", self.open_level_check),
                         ("outbox", self.show_outbox),
                         ("soundcards", self.list_sound_cards),
                         ("savelog", self.save_log),
                         ("showlog", self.show_log),
                         ("hide", self.hide_window),
                         ("quit", self.quit_app)):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, cb=cb: cb())
            self.app.add_action(a)

    # ------------------------------------------------------------ status strip

    def _build_status_strip(self):
        """One line on every tab: link, band, signal, battery, outbox. Tap it
        for the Radios page. (The old row of lights is still built -- the code
        sets them -- but only the line is shown.)"""
        line = Gtk.Button(hexpand=True)
        line.add_css_class("flat")
        line.add_css_class("status-line")
        line.set_tooltip_text("Radios page")
        line.connect("clicked", lambda _b: self.view.set_visible_child_name("radio"))
        lb = Gtk.Box(spacing=10)
        self.status_light = Light()
        lb.append(self.status_light)
        self.status_text = Gtk.Label(label="HF off", xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        lb.append(self.status_text)
        self.status_right = Gtk.Label(label="", xalign=1)
        self.status_right.add_css_class("dimmed")
        lb.append(self.status_right)
        line.set_child(lb)
        bar = Gtk.Box()
        bar.add_css_class("status-strip")
        bar.append(line)
        self._strip, self._strip_line = bar, line
        # is the radio's sound card sending audio? (shown while HF runs)
        import tx_audio_gtk
        self.tx_audio = tx_audio_gtk.TxAudio(self)
        bar.append(self.tx_audio.button)
        # your posture: EMCON and the plan's level -- tap for the Plan tab
        self.status_posture = Gtk.Button(label="EMCON 1", tooltip_text="Plan & Nets page: level, status, EMCON")
        self.status_posture.add_css_class("flat")
        self.status_posture.add_css_class("status-line")
        self.status_posture.connect("clicked", lambda _b: self.view.set_visible_child_name("plan"))
        bar.append(self.status_posture)
        self._old_strip = self._build_light_strip()
        return bar

    def _update_status_line(self):
        if not hasattr(self, "status_text"):
            return
        st = self.stack
        band = signal_log.band_of(self.signal_log.freq) if self.signal_log.freq else ""
        sig = []
        live = self._signal.get("live")
        if self._signal.get("snr") is not None:
            sig.append(("hear " if live else "SNR ") + f"{self._signal['snr']:+.0f} dB")
        if live and self._signal.get("they") is not None:
            sig.append("heard " + mercury_status.db_text(self._signal["they"], self._signal.get("they_edge")))
        if self._signal.get("bps") is not None:
            sig.append(f"{self._signal['bps']} bps")
        if live and self._signal.get("progress"):
            sig.append(mercury_status.progress_text(self._signal["progress"]))
        home = self._home()
        state = self._link_state
        if self._lent:
            holder = other_apps.radio_holder()
            colour, text = "orange", "HF lent to other apps" + (f" · {holder} has the radio" if holder else "")
        elif st.pat_running:
            colour, text = "teal", "Pat on" + (" · Telnet + HF" if st.pat_has_hf else " · Telnet")
        elif st.mail_paused:
            colour, text = "orange", "Mail paused · Mercury lent out"
        elif st.mercury_running and state == "connected":
            peer = getattr(self, "_link_peer", None) or home
            colour, text = "green", " · ".join([f"Linked {peer}"] + ([band] if band else []) + sig)
        elif st.mercury_running and state == "calling":
            peer = getattr(self, "_link_peer", None) or home
            what = f"Call from {peer}…" if getattr(self, "_link_incoming", False) else f"Calling {peer}…"
            colour, text = "orange", what + (f" · {band}" if band else "")
        elif st.mercury_running and state == "failed" and getattr(self, "_retry_sentence", None):
            colour, text = ("orange" if getattr(self, "_link_soft", False) else "red"), self._retry_sentence
        elif st.mercury_running and state == "failed":
            colour, text = "red", self.mail_link_label.get_label().capitalize()
        elif st.mercury_running:
            colour, text = "teal", "Listening for mail" + (f" · {band}" if band else "")
        elif st.modem73_running:
            colour, text = "teal", "Reticulum on HF" + (f" · {band}" if band else "")
        else:
            colour, text = "gray", "HF off"
        text = text if text.startswith("HF") else f"HF: {text}"
        if features.on(self.cfg, "vhf") and hasattr(self, "aprs_store"):
            v = self._vhf_state()
            text += {"aprs": f" · VHF: APRS {self.aprs_freq():.3f}", "mesh": " · VHF: mesh"}.get(v, " · VHF off")
        if self._emcon >= 4:
            colour = "red"
        self.status_light.set_color(colour)
        posture = [f"EMCON {self._emcon}" + (f" · {emcon.name(self._emcon)}" if self._emcon > 1 else "")]
        if getattr(self, "_fsp", None):
            st = getattr(self, "_fsp_state", None) or {}
            try:
                posture.append(fspmod.display_name(self._fsp, int(st.get("level") or 1)))
                for q in getattr(self, "_fsps", []):         # another plan of yours that's raised: never hidden
                    lv = fspmod.plan_level(st, q["_id"])[0]
                    if q["_id"] != self._fsp["_id"] and lv > 1:
                        posture.append(f"⚑ {q['name']}: {fspmod.level_label(q, lv)}")
            except (KeyError, ValueError, TypeError):
                pass
        self.status_posture.set_label(" · ".join(posture))
        grid = self.systems.grid() if hasattr(self, "systems") else None
        if grid and (self.cfg.get("gps") or {}).get("show_grid"):
            text += f" · {grid}"
        if bool(grid) != getattr(self, "_pin_has", None):       # GPS came or went: pins follow
            self._pin_has = bool(grid)
            self.reset_location_pins()
        if hasattr(self, "radio_grid"):
            self.radio_grid.set_visible(bool(grid))
            self.radio_grid.set_label(f"Grid {grid} (GPS)" if grid else "")
        self.status_text.set_label(text)
        right = []
        if self.battery_box.get_visible():
            right.append(self.battery_label.get_label().capitalize())
        if getattr(self, "_outbox_n", 0):
            right.append(f"Outbox {self._outbox_n}")
        self.status_right.set_label(" · ".join(right))
        if getattr(self, "_console", False) and hasattr(self, "status_bar"):
            self.status_bar.show(self._status_snapshot())
            if hasattr(self, "rig_display") and self.rig_display.box.get_mapped():
                self.rig_display.render()          # TX/RX and the Mercury line follow at once
            if hasattr(self, "_update_radio_tabs"):
                self._update_radio_tabs()

    def _build_light_strip(self):
        strip = Gtk.Box(spacing=14)
        strip.add_css_class("status-strip")
        # one row; on a narrow screen it scrolls sideways (swipe) instead of
        # wrapping -- a FlowBox here made the top bar reserve its tallest
        # wrapped height
        flow = Gtk.Box(spacing=14)
        lights_scroll = Gtk.ScrolledWindow(hexpand=True, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                           hscrollbar_policy=Gtk.PolicyType.EXTERNAL,
                                           propagate_natural_height=True)
        self.lights = {}
        for key, text in (("mercury", "Mercury"), ("connector", "connector"), ("link", "link"),
                          ("tx", "TX"), ("rxmsg", "new msg"), ("modem73", "modem73"),
                          ("rnsd", "rnsd")):
            box, light = lit(text)
            self.lights[key] = light
            flow.append(box)
        # battery: only on a machine that has one
        self.battery_box, self.lights["battery"] = lit("battery")
        self.battery_label = self.battery_box.get_last_child()
        self.battery_box.set_visible(False)
        self.battery_box.set_tooltip_text("Battery. Amber at 20%, red at 10%; ⚡ = on the charger")
        flow.append(self.battery_box)
        self._battery_checked = time.monotonic()
        self._refresh_battery()
        lights_scroll.set_child(flow)
        strip.append(lights_scroll)
        right = Gtk.Box(spacing=10, halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        self.mail_signal_label = Gtk.Label(label="")
        self.mail_signal_label.add_css_class("mono")
        self.mail_link_label = Gtk.Label(label="OFF", xalign=1)
        self.mail_link_label.add_css_class("linkstate")
        set_text_color(self.mail_link_label, "gray")
        right.append(self.mail_signal_label)
        right.append(self.mail_link_label)
        strip.append(right)
        return strip

    # ------------------------------------------------------------------- log

    def _build_log_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.log_view = text_view("log", wrap=Gtk.WrapMode.WORD_CHAR if self.touch else Gtk.WrapMode.NONE)
        self.log_buf = self.log_view.get_buffer()
        self.log_end = self.log_buf.create_mark("end", self.log_buf.get_end_iter(), False)
        self.log_scroll = Gtk.ScrolledWindow(vexpand=True)
        self.log_scroll.set_child(self.log_view)
        page.append(self.log_scroll)
        bar = Gtk.Box(spacing=6, margin_start=8, margin_end=8, margin_top=6, margin_bottom=6)
        self.log_follow = Gtk.CheckButton(label="Follow", active=True)
        bar.append(self.log_follow)
        bar.append(Gtk.Box(hexpand=True))
        bar.append(button("Copy", self.copy_log, None, icon="edit-copy-symbolic"))
        bar.append(button("Save to file", self.save_log, None, icon="document-save-symbolic"))
        page.append(bar)
        return page

    def _set_mail_dests(self):
        """Home first, then this computer's field stations (never itself)."""
        mc = self.cfg["mercury"]
        home = mc["peers"][0] if mc.get("peers") else "HOME"
        mine = (mc.get("mycall") or "").upper()
        self.mail_dests = [(home, "home", None)]
        seen = {home.upper(), mine}
        for st in mc.get("field_stations", []):
            st = str(st).strip().upper()
            if st and st not in seen:
                seen.add(st)
                self.mail_dests.append((st, "via home", st))

    def edit_station_names(self):
        """This computer's field stations: your names for them (MSI, Offgrid,
        Surface...), add one by callsign, or take one off. Each computer keeps
        its own list; its own callsign is never in it."""
        mc = self.cfg["mercury"]
        names = dict(mc.get("station_names") or {})
        mine = (mc.get("mycall") or "").upper()
        calls = [d[0] for d in self.mail_dests[1:]]
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        rows = {}
        if mine:
            r = Adw.EntryRow(title=f"{mine} (this one)")
            r.set_text(names.get(mine, ""))
            lb.append(r)
            rows[mine] = (r, None)
        for c in calls:
            r = Adw.EntryRow(title=c)
            r.set_text(names.get(c, names.get(c.upper(), "")))
            rm = Gtk.ToggleButton(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                  tooltip_text=f"Take {c} off this computer's list")
            rm.add_css_class("flat")
            rm.connect("toggled", lambda b, r=r: r.set_opacity(0.4 if b.get_active() else 1.0))
            r.add_suffix(rm)
            lb.append(r)
            rows[c] = (r, rm)
        add = Adw.EntryRow(title=f"Add a station: callsign (e.g. {callhint.ex(self.cfg, 4)})")
        lb.append(add)

        def done(rid):
            if rid != "save":
                return
            new = []
            for typed in add.get_text().replace(",", " ").upper().split():
                try:
                    call = hf_mail.normalize_callsign(typed)
                except ValueError:
                    self.alert("Not a callsign", f"'{typed}' doesn't look like a callsign. Nothing was saved.")
                    return
                if call != mine and call not in calls and call not in new:
                    new.append(call)
            keep = [c for c in calls if not (rows[c][1] and rows[c][1].get_active())]
            gone = [c for c in calls if c not in keep]
            mc["field_stations"] = keep + new
            mc["station_names"] = {c: " ".join(r.get_text().split()) for c, (r, rm) in rows.items()
                                   if r.get_text().strip() and not (rm and rm.get_active())}
            if gone:
                mc["direct_stations"] = [c for c in mc.get("direct_stations") or [] if c.upper() not in gone]
            cfgmod.save_config(self.cfg, changed=["mercury"])
            self._set_mail_dests()
            self._mail_sig = None
            self._refresh_mail()
            for c in new:
                self._ensure_peer(c)
            bits = ([f"added {', '.join(new)}"] if new else []) + ([f"removed {', '.join(gone)}"] if gone else [])
            self._log(f"[ui] stations: {'; '.join(bits) or 'names saved'}")
            self.toast("Stations saved" + (f": {'; '.join(bits)}" if bits else ""))
        self.ask("Stations", "This computer's field stations, with your names for them (shown on the Messages tab, "
                 "callsign underneath). Add one by callsign; the bin takes one off this computer's list only.",
                 done, [("cancel", "Cancel", None), ("save", "Save", "suggested")], default="save", extra=lb)

    def show_log(self):
        if not getattr(self, "_log_win", None):
            self._log_win = Adw.Window(title="Log", transient_for=self.win, default_width=900,
                                       default_height=640, hide_on_close=True)
            tv = Adw.ToolbarView()
            tv.add_top_bar(Adw.HeaderBar())
            tv.set_content(self._log_page)
            self._log_win.set_content(tv)
        self._log_win.present()

    # -------------------------------------------------------------- dialogs

    def ask(self, heading, body, on_response, responses, default=None, extra=None, parent=None):
        """responses: [(id, label, style)] style in None/'suggested'/'destructive'.
        on_response(id) runs on the main loop. The first entry is the cancel/close one."""
        styles = {"suggested": Adw.ResponseAppearance.SUGGESTED,
                  "destructive": Adw.ResponseAppearance.DESTRUCTIVE}
        parent = parent or self._top_window()          # a window of ours can ask over itself
        if hasattr(Adw, "AlertDialog"):
            d = Adw.AlertDialog(heading=heading, body=body)
        else:
            d = Adw.MessageDialog(transient_for=parent, heading=heading, body=body)
        for rid, label, style in responses:
            d.add_response(rid, label)
            if style:
                d.set_response_appearance(rid, styles[style])
        d.set_close_response(responses[0][0])
        if default:
            d.set_default_response(default)
        d.set_body_use_markup(False)
        if extra is not None:
            d.set_extra_child(extra)

        def done(_d, rid):
            self._dialogs_open -= 1
            on_response(rid)
        d.connect("response", done)
        self._dialogs_open += 1
        self.last_dialog = d          # for the test harness
        if hasattr(Adw, "AlertDialog"):
            d.present(parent)
        else:
            d.present()
        return d

    def confirm(self, heading, body, on_yes, yes="OK", destructive=False):
        self.ask(heading, body, lambda rid: on_yes() if rid == "yes" else None,
                 [("no", "Cancel", None), ("yes", yes, "destructive" if destructive else "suggested")],
                 default="yes")

    def alert(self, heading, body):
        self.ask(heading, body, lambda _rid: None, [("ok", "OK", None)], default="ok")

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    def set_rx_acq_fold(self, on):
        """Systems > Audio > Lighter listening (mercury.rx_acq_fold, process_manager.mercury_env)."""
        mc = self.cfg["mercury"]
        if bool(mc.get("rx_acq_fold")) == bool(on):
            return
        mc["rx_acq_fold"] = bool(on)
        cfgmod.save_config(self.cfg, changed=["mercury"])
        self._log(f"[mercury] lighter listening {'on' if on else 'off'} -- from Mercury's next start")
        if self.stack.mercury_running:
            self.toast("Lighter listening: used the next time Mercury starts")

    def set_auto_data(self, on):
        """The 'Set the radio up for what you're doing' switch (Systems and the radio's settings)."""
        import data_setup
        if data_setup.enabled(self.cfg) == bool(on):
            return
        data_setup.set_enabled(self.cfg, on)
        cfgmod.save_config(self.cfg, changed=["radio_setup"])
        self._log(f"[radio] DATA setup when HF starts: {'on' if on else 'off'}")
        for owner in (getattr(self, "systems", None), getattr(self, "radio_settings", None)):
            sw = getattr(owner, "auto_data", None)
            if sw is not None and sw.get_active() != bool(on):
                sw.set_active(bool(on))

    def toast_action(self, text, label, action, timeout=8):
        t = Adw.Toast(title=text, timeout=timeout, button_label=label)
        t.connect("button-clicked", lambda *_a: action())
        self.toasts.add_toast(t)

    # ------------------------------------------------------- DATA setup on start

    def _data_setup_hook(self, radio, why):
        """Worker thread (HF starting): the radio onto its saved DATA setup, see data_setup.py."""
        import data_setup
        if not data_setup.enabled(self.cfg):
            return
        self.event_q.put(("log", f"[radio] {radio}: checking its DATA setup before {data_setup.WHY.get(why, why)}"))
        self._wait_rigctld(radio)
        res = data_setup.run(self.cfg, radio, why)
        self.event_q.put(("call", lambda: self._data_setup_done(res)))

    def _wait_rigctld(self, radio, secs=8.0):
        """Worker thread: rigctld was often started a moment before the DATA check, which then
        found it not answering yet ("connection refused", "didn't answer in time" -- Dec 21) and
        left a setting off. Wait up to SECS for its port to open first."""
        port = ((self.cfg.get("radios") or {}).get(radio) or {}).get("rigctld_port")
        if not port:
            return
        try:
            from systems_page import port_open
        except ImportError:
            return
        end = time.time() + secs
        while time.time() < end:
            if port_open(port):
                return
            time.sleep(0.25)

    def _data_setup_done(self, res):
        import data_setup
        level, text = data_setup.message(res)
        for line in (res.get("out") or "").splitlines():
            if line.strip():
                self._log(f"[radio-profile] {line}")
        if text:
            self._log(f"[radio] {text}")
        if level == "toast":
            self.toast(text)
        elif level == "caution":
            if res["kind"] == "none":
                voice = res.get("which") == "voice"
                how = ("Set the radio up for voice by hand (USB/LSB or FM, your mic gain, compression, the "
                       "filter you like), then Systems › Radios and TNCs › ⋯ › Save as VOICE. From then on "
                       "it goes on by itself when you tune to a voice net." if voice else
                       "Set the radio up for data by hand (DATA mode, a wide filter, squelch 0, NR/NB off, "
                       "the power you want), stop HF, then Systems › Radios and TNCs › ⋯ › Save as DATA. "
                       "From then on it goes on by itself whenever Mercury, Reticulum or WS/JS8Call start, "
                       "or you tune to a data net.")
                self.toast_action("⚠ " + text, "How", lambda: self.alert(
                    f"Save a {'VOICE' if voice else 'DATA'} setup for the {res['radio']}",
                    how + "\n\nDon't want this? Turn off 'Set the radio up for what you're doing' in the "
                    "radio's settings (Radios page › ⚙)."))
            else:
                detail = "\n".join(res.get("failed") or []) or (res.get("out") or "").strip()[-800:]
                self.toast_action("⚠ " + text, "Details", lambda: self.alert(
                    f"{res['radio']}: DATA setup", (detail or text) + (
                        "\n\nThe radio still reads " + res["mode"] + ". Set DATA on the radio, or "
                        "press DATA in its settings." if res.get("voice") else "")))
        return False

    def toast_undo(self, text, undo):
        t = Adw.Toast(title=text, timeout=8, button_label="Undo")
        t.connect("button-clicked", lambda *_a: undo())
        self.toasts.add_toast(t)

    # ---------------------------------------------------------------- log

    def _log(self, line):
        self._log_lines([line])

    def _log_lines(self, lines):
        if not lines:
            return
        buf = self.log_buf
        # a clock on every line: "when did that happen?" comes up a lot
        stamp = time.strftime("%H:%M:%S ")
        buf.insert(buf.get_end_iter(), "\n".join(stamp + str(x) for x in lines) + "\n")
        # keep it bounded -- Mercury logs a lot over a long session
        if buf.get_line_count() > 3000:
            start = buf.get_start_iter()
            cut = buf.get_iter_at_line(1000)
            cut = cut[1] if isinstance(cut, tuple) else cut
            buf.delete(start, cut)
        if self.log_follow.get_active():
            self.log_view.scroll_mark_onscreen(self.log_end)

    def _log_text(self):
        b = self.log_buf
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

    def save_log(self):
        path = Path.home() / "offgrid-comms-log.txt"
        try:
            path.write_text(self._log_text())
        except OSError as e:
            self.alert("Couldn't save the log", str(e))
            return
        self._log(f"[ui] log saved to {path}")
        self.toast(f"Log saved to {path}")

    def copy_log(self):
        Gdk.Display.get_default().get_clipboard().set(self._log_text())
        self.toast("Log copied")

    # ---------------------------------------------------------- window life

    def _anything_running(self):
        st = self.stack
        names = []
        if st.mercury_running:
            names.append("Mercury")
        if st.modem73_running:
            names.append("modem73")
        if st.meshchatx and st.meshchatx.is_running:
            names.append("MeshChatX")
        return names

    def _remember_size(self):
        """The window's size (and whether it's maximized) for next time."""
        try:
            w, h = self.win.get_default_size()     # GTK keeps this as the unmaximized size
            want = {"w": int(w), "h": int(h), "max": bool(self.win.is_maximized())}
        except Exception:
            return
        if w > 0 and h > 0 and self.cfg.get("window_size") != want:
            self.cfg["window_size"] = want
            try:
                cfgmod.save_config(self.cfg, changed=["window_size"])
            except OSError:
                pass

    def _on_close_request(self, _win):
        self._remember_size()
        if self._quitting:
            return False
        running = self._anything_running()
        if not running:
            self.quit_app()
            return True
        self.ask("Close OffGrid Comms?",
                 f"{', '.join(running)} {'is' if len(running) == 1 else 'are'} running. "
                 "Keep it going in the background (open OffGrid Comms again to get this window back), "
                 "or stop everything?",
                 lambda rid: {"bg": self.hide_window, "quit": self.quit_app}.get(rid, lambda: None)(),
                 [("cancel", "Cancel", None), ("quit", "Stop & quit", "destructive"),
                  ("bg", "Keep running", "suggested")], default="bg")
        return True

    def hide_window(self):
        self.app.hold_for_background()
        self.win.set_visible(False)

    def show_window(self):
        self.app.release_background()
        self.win.set_visible(True)
        self.win.present()

    # -------------------------------------------------------------- setup

    def open_setup(self, first_run=False):
        import setup_gtk
        self.setup_win = setup_gtk.SetupWindow(self, first_run=first_run)
        return False

    def make_kit(self):
        import setup_gtk
        setup_gtk.make_kit(self)

    def restart_app(self):
        self.systems._restart()

    def quit_app(self):
        self._remember_size()
        self._quitting = True
        self._modem_connect_stop.set()
        self.inhibitor.release()
        if getattr(self, "_sleep_watch", None):
            self._sleep_watch.stop()
        try:
            if getattr(self, "net_client", None):
                self.net_client.stop()
            self._aprs_stop()
            if (self.anytone.kind == "ble" and self.anytone.is_bound()) or getattr(self.anytone, "_dw", None):
                self.anytone.disconnect()          # the Bluetooth LE bridge (or OffGrid's Direwolf) goes with the app
            if getattr(self, "_rnsd_released", False):
                self._rnsd_give_back(restart=False)       # Reticulum's config as it was, for next time
            self.systems.shutdown()
            self.radio_panel.stop()
            self.stack.stop_mercury()
            self.stop_all()
            try:
                import nomadnet_svc
                line = nomadnet_svc.on_app_quit(self.cfg)   # unless it's set to run with the computer
                if line:
                    print(line)
            except Exception:          # noqa: BLE001 -- quitting goes on regardless
                pass
            self.stack.stop_rnsd(riders=False)          # MeshChatX already stopped, NomadNet decided above
        finally:
            self.app.release_background()
            self.win.destroy()
            self.app.quit()

    def _on_page_changed(self, *_a):
        if self.view.get_visible_child_name() == "mail":
            self.mail_page.set_needs_attention(False)

    # -------------------------------------------------------------- Mercury

    # ------------------------------------------------------------ polling

    # ------------------------------------------------------------ Mercury's live status (WebSocket)

    MERC_LIVE_S = 0.45
    DIAL_HOLD_S = 8.0           # after you set the dial, Mercury's (cached) reading doesn't move it back

    # ---------------------------------------------------------------- the MP in the field (mp_field)

    def hold_mail_swr(self, radio, band, text):
        """A transmission read bad SWR: hold automatic mail (the MP turns its power down, and calling
        home on that match helps nobody) until a tune, another antenna, or Resume."""
        if (self.cfg["radios"].get(radio) or {}).get("swr_hold", True) is False:
            return
        if getattr(self, "_swr_hold", None) and not self.stack.mail_paused:
            self._swr_hold = None           # mail is going again some other way (HF restarted): hold anew
        if getattr(self, "_swr_hold", None) or self.stack.mail_paused or not self.stack.connector_running:
            return
        st = getattr(self, "_merc_st", None) or {}
        if st.get("sync"):
            # connected: let the link finish (the MP has turned its power down, but the link is up)
            self._swr_hold_pending = (radio, band, text)
            return
        # still calling (Dec 27: SWR 9.9 on the Packtenna, the CALLs went unanswered for 1.5 min):
        # stopping the connector ends the call
        self._swr_hold_pending = None
        ok, _m = self.stack.pause_mail()
        if not ok:
            return
        self._swr_hold = (radio, band)
        if hasattr(self, "_set_mail_link"):
            self._set_mail_link("paused", "MAIL HELD (HIGH SWR)")
        self._log(f"[tx500] {radio}: mail held -- SWR {text} on {band} m while transmitting")
        self.toast_action(f"Mail held: SWR {text} on {band} m. TUNE, or another antenna, sends it again.",
                          "Resume", lambda: self._swr_release("by hand"), timeout=15)

    def _swr_release(self, why):
        held, self._swr_hold = getattr(self, "_swr_hold", None), None
        self._swr_hold_pending = None
        if not held or not self.stack.mail_paused:
            return
        self._log(f"[tx500] {held[0]}: mail resumed ({why})")
        if hasattr(self, "_resume_mail_now"):
            self._resume_mail_now(f" ({why})")
        else:
            self.stack.resume_mail()

    def tuned(self, radio, band):
        pend = getattr(self, "_swr_hold_pending", None)
        if pend and pend[1] == band:
            self._swr_hold_pending = None
        held = getattr(self, "_swr_hold", None)
        if held and held[1] == band:
            self._swr_release(f"tuned {band} m")

    def antenna_changed(self, radio, name):
        self._swr_hold_pending = None
        if getattr(self, "_swr_hold", None):
            self._swr_release(f"antenna {name}")
        rd = getattr(self, "rig_display", None)
        hz = getattr(getattr(rd, "dial", None), "hz", None)
        import tx500
        band = tx500.band_of(hz) if hz else None
        if band and self.stack.mercury_running:
            self.offer_tune(radio, band)     # Dec 27: the Packtenna went on and sent untuned

    def offer_tune(self, radio, band):
        """The dial moved to another band with HF on: offer TUNE if this band (and antenna) needs one."""
        import mp_field
        rc = self.cfg["radios"].get(radio) or {}
        why = mp_field.tune_reason(rc, band)
        if not why:
            return
        rp = getattr(self, "radio_panel", None)
        self.toast_action(f"{band} m: {why}. Tune before transmitting?", "TUNE",
                          (lambda: rp.tune_atu()) if rp is not None and rp.radio == radio else
                          (lambda: self.toast("Open the radio's side panel to TUNE")), timeout=12)

    def _tx_swr_tick(self):
        """SWR while Mercury transmits on a TX-500MP (tx_swr.py)."""
        try:
            if not hasattr(self, "tx_swr"):
                import cal_gtk
                import tx_swr
                self.tx_swr = tx_swr.Watcher(self)
                self.tx_swr.on_new = lambda radio, band, dots, raw: cal_gtk.offer(self, radio, band, dots, raw)
                self.tx_swr.on_bad = self.hold_mail_swr
                self.tx_swr.on_band = self.offer_tune
            if not self.stack.mercury_running:
                # Dec 27: HF stopped and started again with the old hold remembered -- the next 9.9
                # wasn't held. An HF stop ends a hold.
                self._swr_hold = self._swr_hold_pending = None
            rd = getattr(self, "rig_display", None)
            keyed = bool(rd and self.stack.mercury_running and rd.transmitting())
            pend = getattr(self, "_swr_hold_pending", None)
            if pend and not keyed and not (getattr(self, "_merc_st", None) or {}).get("sync"):
                self.hold_mail_swr(*pend)
            self.tx_swr.tick(keyed, hz=getattr(getattr(rd, "dial", None), "hz", None))
        except Exception as e:          # noqa: BLE001 -- a meter reading must never stop the poll
            if not getattr(self, "_tx_swr_err", None):
                self._tx_swr_err = str(e)
                self._log(f"[tx500] SWR while transmitting: {e}")

    def _merc_live(self):
        """Keep the status client going while Mercury runs, and apply what it says (~2 a second)."""
        now = time.monotonic()
        if now - getattr(self, "_merc_live_at", 0.0) < self.MERC_LIVE_S:
            return
        self._merc_live_at = now
        cli = getattr(self, "merc_status", None)
        self._tx_swr_tick()
        if not self.stack.mercury_running:
            if cli is not None:
                cli.stop()
                self.merc_status = None
                self._merc_st = None
                self._merc_last = {}
                if isinstance(getattr(self, "_signal", None), dict):
                    self._signal.pop("live", None)
                if hasattr(self, "rig_display"):
                    self.rig_display.live()
                if hasattr(self, "tx_audio"):
                    self.tx_audio.on_status(None, "", None)
            return
        if cli is None:
            proc = self.stack.mercury
            port = mercury_status.ui_port(getattr(proc, "cmd", None), mercury_crypto.target_ini(self.cfg))
            cli = self.merc_status = mercury_status.StatusClient(port)
            cli.start()
            self._merc_prog = mercury_status.Progress()
            self._merc_last = {}
        st = cli.latest()
        self._merc_st = st
        if st is not None:
            self._apply_merc_status(st)

    def _apply_merc_status(self, st):
        lk = mercury_status.link(st)
        sig = self._signal
        if lk["we"] is not None:
            sig["snr"] = lk["we"]
        if lk["bps"] is not None:
            sig["bps"] = lk["bps"]
        prog = self._merc_prog.update(st)
        foff = mercury_status.foff(st) if mercury_status.in_session(st) else None
        sig.update({"live": True, "peer": st.get("dest_callsign") or getattr(self, "_link_peer", None),
                    "they": lk["they"], "they_edge": lk["they_edge"], "they_mode": lk["they_mode"],
                    "tx_mode": lk["tx_mode"], "rx_mode": lk["rx_mode"], "progress": prog, "foff": foff,
                    "one_way": mercury_status.one_way(lk)})
        # Signal history: how they heard us, their best mode for us, their dial error -- once per change
        last = self._merc_last
        for kind, value in (("peer_snr", lk["they"]), ("peer_mode", lk["they_mode"] or None), ("foff", foff)):
            if value is not None and last.get(kind) != value:
                last[kind] = value
                self.signal_log.on_activity(kind, value)
        # the dial: Mercury's own reading (cached; it doesn't read during a session) -- unless you just set it
        hz, _age = mercury_status.freq(st)
        if hz and hz != last.get("hz"):
            last["hz"] = hz
            fresh = time.monotonic() - getattr(self, "_dial_at", 0.0) < self.DIAL_HOLD_S
            if not fresh or hz == getattr(self, "_dial_hz", None):
                self.freq_readout.set_hz(hz)
                if hasattr(self, "rig_display") and not self.rig_display.dial.tuning():
                    self.rig_display.set_hz(hz)
                self.signal_log.set_freq(hz)
        if hasattr(self, "tx_audio"):
            ok, err = mercury_status.audio(st)
            self.tx_audio.on_status(ok, err, mercury_status.tx_peak(st))
        if hasattr(self, "rig_display"):
            self.rig_display.live()
        key = (lk["we"], lk["they"], lk["bps"], mercury_status.progress_text(prog))
        if key != last.get("strip"):
            last["strip"] = key
            self._update_status_line()

    # -- rig control through a sleep or a USB reset (rig_recover)

    def _rig_watch(self):
        """About once a second: the radio's port gone while rig control has it -> stop it all cleanly;
        back for a few seconds -> start again what was running."""
        now = time.monotonic()
        if now - self._rig_watch_at < 1.0:
            return
        self._rig_watch_at = now
        st, rec = self.stack, self._recover
        if rec.lost:
            if self._hf_state() != "off":               # you started something yourself meanwhile
                rec.clear()
                return
            back = rec.tick(rig_recover.port_present(self.cfg["radios"].get(rec.lost["radio"])))
            if back:
                self._rig_restore(back)
            return
        r = st.rigctld_radio
        if r and st.rigctld and st.rigctld.is_running and \
                not rig_recover.port_present(self.cfg["radios"].get(r)):
            self._rig_lost(r, f"the {r}'s USB port went away")

    def _rig_lost(self, radio, why, wake=False, done=None):
        hf = self._hf_state()
        rd_ = getattr(self, "rig_display", None)
        reader = bool(rd_ and rd_._reader)
        self._recover.note(radio, hf, reader, why, wake=wake)
        what = {"mercury": "HF (Mercury)", "reticulum": "Reticulum on HF",
                "apps": "rig control for other apps"}.get(hf, "rig control")
        self._log(f"[radio] {why}: unkeying and stopping {what} on the {radio} -- "
                  "it starts again once the radio's port is back")
        if rd_:
            rd_._reader = False
        st = self.stack

        def work():
            if st.rigctld:
                st.rigctld.stop()                       # unkeys, then ends it even if Hamlib hangs on the dead port
            GLib.idle_add(after)

        def after():
            if hf != "off":
                self.hf_off()
            if not wake:
                self.toast(f"The {radio}'s USB went away -- {what} stopped. It comes back when the radio does.")
            if done:
                done()
            return False
        threading.Thread(target=work, daemon=True).start()

    def _rig_restore(self, lost):
        radio, hf = lost["radio"], lost["hf"]
        if radio != self._radio:
            self._log(f"[radio] the {radio}'s port is back (another radio is picked now: nothing restarted)")
            return
        if hf in ("mercury", "reticulum"):
            self._log(f"[radio] the {radio}'s port is back -- starting "
                      f"{'HF (Mercury)' if hf == 'mercury' else 'Reticulum on HF'} again")
            self.toast(f"The {radio} is back -- starting HF again")
            self._hf_clicked(hf)                        # the usual way: EMCON and the rest still apply
        elif hf == "apps":
            self._log(f"[radio] the {radio}'s port is back -- lend it to other apps again from OTHER APPS")
            self.toast(f"The {radio} is back -- lend it to WS/JS8Call again from OTHER APPS")
        else:
            self._log(f"[radio] the {radio}'s port is back")

    def _before_sleep(self, done):
        st = self.stack
        r = st.rigctld_radio
        if r and st.rigctld and st.rigctld.is_running:
            self._rig_lost(r, "the computer is going to sleep", wake=True, done=done)
        else:
            done()

    def _after_wake(self):
        if self._recover.lost:
            self._recover.woke()
            self._log(f"[radio] awake -- waiting for the {self._recover.lost['radio']}'s port to settle")

    def _poll_events(self):
        if self._quitting:
            return False
        try:
            self._rig_watch()
        except Exception as e:          # noqa: BLE001 -- never stop the event loop over it
            if not getattr(self, "_rig_watch_err", None):
                self._rig_watch_err = str(e)
                self._log(f"[radio] port watch: {e}")
        try:
            import net_app
            net_app.tick(self)
        except Exception as e:          # noqa: BLE001 -- the Net is a bonus; never stop the event loop over it
            if not getattr(self, "_net_err", None):
                self._net_err = str(e)
                self._log(f"[net] {e}")
        try:
            self._merc_live()
        except Exception as e:          # noqa: BLE001 -- the status is a bonus; never stop the event loop over it
            if not getattr(self, "_merc_live_err", None):
                self._merc_live_err = str(e)
                self._log(f"[mercury] live status: {e}")
        lines = []
        try:
            while True:
                kind, data = self.event_q.get_nowait()
                if kind == "log":
                    lines.append(data)
                    continue
                self._log_lines(lines)
                lines = []
                if kind == "rx_frame":
                    self._handle_rx_frame(data)
                elif kind == "disconnect":
                    self._log("[ui] lost connection to modem73 control port")
                elif kind == "connected":
                    self._log("[ui] connected to modem73 control port")
                elif kind == "connect_failed":
                    self._log("[ui] could not connect to modem73 control port after 30s")
                elif kind == "anytone_result":
                    ok, msg = data
                    self._log(f"[ui] TNC: {msg}" if ok else f"[ui] TNC FAILED: {msg}")
                    if not ok:
                        self.toast(f"{self.anytone.name}: {msg}")
                    self._refresh_anytone_light()
                elif kind == "network_status":
                    self._handle_network_status(data)
                elif kind == "reticulum_result":
                    self._hf_busy = None
                    self._update_hf_selector()
                    if data:
                        self.toast("Reticulum is on HF")
                    else:
                        self.alert("Reticulum didn't fully start on HF", "See the Log tab for which part failed.")
                elif kind == "call":
                    data()
                elif kind == "mercury_result":
                    ok, msg = data
                    self._log(f"[ui] {msg}" if ok else f"[ui] Mercury FAILED: {msg}")
                    self._hf_busy = None
                    for_pat, self._mercury_for_pat = getattr(self, "_mercury_for_pat", False), False
                    if ok and for_pat:
                        if self.stack.pat_running:
                            self._pat_maybe_restart()       # add the HF listener if wanted
                            self._pat_link_label()
                        else:
                            self._start_pat_now()
                    elif ok:
                        self._set_mail_link("idle", "IDLE -- listening")
                    else:
                        self.stack.stop_mercury(keep_pat=self.stack.pat_running)
                        self._set_mail_link("failed", "FAILED -- see log")
                        self.alert("Mercury didn't start", msg)
                    self._update_mercury_button()
                    self._refresh_mail()
                elif kind == "mail_ready":
                    self._mail_ready(*data)
                elif kind == "freq":
                    self.freq_readout.set_hz(data)
                    if hasattr(self, "rig_display"):
                        self.rig_display.set_hz(data)
                    self.signal_log.set_freq(data)
                elif kind == "status":
                    self._apply_status(data)
                elif kind == "toast":
                    self.toast(data)
                elif kind == "show_log":
                    self.show_log()
        except queue.Empty:
            pass

        # tail the managed processes' output
        for proc in (self.stack.rnsd, self.stack.rigctld, self.stack.modem73, self.stack.meshchatx,
                     self.stack.mercury, self.stack.connector):
            if proc is None:
                continue
            total, new = proc.log.since(getattr(proc, "_last_logged_len", 0))
            lines.extend(new)
            if proc is self.stack.connector or proc is self.stack.mercury:
                for line in new:
                    hang = hf_mail.hangup_from_line(line)
                    if hang == "start":
                        self._hangup_since = time.time()
                    elif hang == "end" and getattr(self, "_hangup_since", None):
                        self._hangup_since = None
                        GLib.idle_add(lambda: (self._enc_need_check(), False)[1])   # a restart it put off
                    state = hf_mail.link_state_from_line(line)
                    if state:
                        self._set_mail_link(*state)
                        if self.signal_log.on_state(*state):
                            self.systems.refresh_signal()
                    act = hf_mail.activity_from_line(line)
                    if act:
                        self._apply_activity(act)
                        self.signal_log.on_activity(*act)
                    if proc is self.stack.mercury and hasattr(self, "tx_audio"):
                        self.tx_audio.on_line(line)
                    enc = mercury_crypto.from_line(line)
                    if enc:
                        self._crypto_line(enc, lines)
                    ev = mercury_crypto.event_from_line(line)
                    if ev:
                        self._crypto_event(ev, lines)
                    clash = mercury_check.version_clash(line)
                    if clash and time.time() - getattr(self, "_clash_at", 0) > 1800:
                        self._clash_at = time.time()
                        lines.append(f"[ui] Mercury version: {clash}")
                        t = Adw.Toast(title=clash, timeout=15)
                        self.toasts.add_toast(t)
            if proc is self.stack.rnsd and new:
                self._rns_rfcomm_check(new)
            proc._last_logged_len = total
        self._log_lines(lines)
        return True

    def _crypto_line(self, which, lines):
        """Mercury's encryption lines. An encrypted link with encryption OFF here
        can only mean mercury.ini was changed behind OffGrid's back: stop HF."""
        import mercury_crypto
        if which in ("ready", "disabled"):
            if getattr(self, "_crypto_station", None) != which:
                self._crypto_station = which
                lines.append(f"[mercury] encryption {'ready' if which == 'ready' else 'disabled'}")
            return
        if which == "enc" and not mercury_crypto.armed(self.cfg):
            if not self.stack.mercury_running:
                return
            msg = ("Mercury made an encrypted link, but encryption is OFF here (mercury.ini was changed "
                   "outside OffGrid). HF is stopped. Turn it on in Radio settings > Encryption if you meant it.")
            lines.append(f"[ui] {msg}")
            try:
                self.stop_mercury()
            except Exception as e:                    # stopping is best effort; the message still shows
                lines.append(f"[ui] stopping Mercury: {e}")
            self.alert("Encrypted link", msg)
            return
        self._set_link_crypto(which)
        peer = getattr(self, "_link_peer", None) or "the other station"
        lines.append(f"[mercury] link with {peer}: {'ENCRYPTED' if which == 'enc' else 'in the clear'}")
        self._enc_hold_link(which, getattr(self, "_link_peer", None), lines)
        if hasattr(self, "signal_log"):
            try:
                self.signal_log.on_activity("crypto", which)
            except Exception:
                pass
        if hasattr(self, "rig_display"):
            self.rig_display._enc_tag()

    def _enc_hold_link(self, which, peer, lines):
        """Messages held for an encrypted link (enc_hold): an ENCRYPTED link with their station sends them
        now; a link in the clear leaves them held, and says so (Dec 20)."""
        import enc_hold
        mc = self.cfg["mercury"]
        if not peer:
            return
        try:
            if which == "enc":
                self._enc_link_peer = peer           # what it held for this station came over it (Dec 21)
                moved = enc_hold.release(mc, peer) + self._standin_release(peer, lines)
                if moved:
                    self._enc_released = set(getattr(self, "_enc_released", set())) | set(moved)
                    self._enc_released_peer = peer
                    lines.append(f"[crypto] link with {peer} is ENCRYPTED: sending {len(moved)} held "
                                 f"message{'s' if len(moved) != 1 else ''} on it")
            else:
                waiting = [p for k, ps in enc_hold.held(mc).items() if enc_hold.same_station(k, peer) for p in ps]
                if waiting:
                    msg = (f"Link with {peer} is IN THE CLEAR: {len(waiting)} encrypted-only "
                           f"message{'s stay' if len(waiting) != 1 else ' stays'} held")
                    lines.append(f"[crypto] {msg} (its encryption is off, or a key is missing)")
                    self.toast(msg)
                    # tell it (once a link): only the count, in plain text, so its operator can fix what's missing
                    if (mercury_crypto.settings(self.cfg)["mode"] == "optional"
                            and getattr(self, "_enc_flagged", None) != peer):
                        self._enc_flagged = peer
                        enc_hold.send_flag(mc, peer, len(waiting))
                        lines.append(f"[crypto] told {peer} that {len(waiting)} wait for an encrypted link "
                                     "(the count only)")
        except OSError as e:
            lines.append(f"[crypto] held messages: {e}")

    def _standin_release(self, peer, lines):
        """The station standing in for home called (as itself) on an encrypted link: home's locked mail goes on
        this link (Dec 21). -> [names moved]."""
        import enc_hold
        home = self._standin_link_home(peer)
        if not home:
            return []
        try:
            extra = enc_hold.release_to_standin(self.cfg["mercury"], home, peer)
        except OSError as e:
            lines.append(f"[crypto] held for {home}: {e}")
            return []
        if extra:
            self._enc_released_from = dict(getattr(self, "_enc_released_from", None) or {}, **extra)
            self._enc_released = set(getattr(self, "_enc_released", set())) | set(extra)
            self._enc_released_peer = peer
            lines.append(f"[crypto] {peer} stands in for {home}: {len(extra)} held for {home} go on this "
                         "encrypted link")
        return list(extra)

    def _standin_link_home(self, peer):
        """This encrypted link's station is the one standing in for home -- it said so (a signed notice, or it
        answered home's callsign with its own key), it's allowed to, and the link's key is its own. -> home's
        callsign, or None."""
        import standin
        mc = self.cfg["mercury"]
        peer = (peer or "").upper()
        home = standin.home_call(mc)
        if not peer or peer == home or standin.acting(mc) or not standin.may_stand_in(mc, peer):
            return None
        who = None
        try:
            st = self.home_state() if hasattr(self, "home_state") else None
            if st and st.get("state") == "standin":
                who = (st.get("who") or "").upper()
        except Exception:                          # noqa: BLE001
            who = None
        ans = getattr(self, "_home_answered", None)
        if who != peer and not (ans and ans[0] == peer):
            return None
        fp = getattr(self, "_link_fp", None)
        if not fp or (mercury_crypto.key_owner(fp) or "").upper() != peer:
            return None
        return home

    def _enc_hold_link_end(self):
        """The link ended: released messages still in the outbox go back to held -- never left waiting for a
        link that might be in the clear. The rest went out on the encrypted link."""
        import enc_hold
        if getattr(self, "_enc_flagged", None):
            try:
                if enc_hold.drop_flags(self.cfg["mercury"]):
                    self._log(f"[crypto] the note to {self._enc_flagged} didn't go out before the link ended -- dropped")
            except OSError:
                pass
        self._enc_flagged = None                 # each link may flag once
        done, self._enc_link_peer = getattr(self, "_enc_link_peer", None), None
        if done and hasattr(self, "_enc_pull_done"):
            self._enc_pull_done(done)
        rel = set(getattr(self, "_enc_released", set()))
        if not rel:
            return
        import enc_hold
        self._enc_released = set()
        try:
            back = enc_hold.take_back(self.cfg["mercury"], rel, getattr(self, "_enc_released_from", None))
            self._enc_released_from = {}
        except OSError as e:
            self._log(f"[crypto] held messages: {e}")
            return
        sent = len(rel) - len(back)
        peer = getattr(self, "_enc_released_peer", None) or "the station"
        if sent:
            self._log(f"[crypto] {sent} encrypted-only message{'s' if sent != 1 else ''} went to {peer} encrypted")
        if back:
            self._log(f"[crypto] {len(back)} encrypted-only message{'s' if len(back) != 1 else ''} didn't go out "
                      f"before the link with {peer} ended -- held again for the next encrypted link")

    def _crypto_event(self, ev, lines):
        """Mercury's own words about encryption: the key a link used, and why a
        station was refused or a handshake failed (ENCRYPTED ONLY, wrong keys)."""
        kind, groups = ev
        if kind == "call_in":
            self._call_in_on = groups[1].upper()
            return
        if kind == "hs_start":
            self._hs = {"peer": groups[0].upper(), "ok": False, "failed": False}
            return
        if kind == "hung_up" or kind == "badkey":
            hs = getattr(self, "_hs", None)
            if hs and not hs["ok"]:
                hs["failed"] = True              # decided at link end (_home_key_link_end)
            if kind == "hung_up":
                return
        if kind == "fp":
            self._link_fp = groups[0]
            hs = getattr(self, "_hs", None)
            if hs:
                hs["ok"] = True
                self._home_key_answered(hs["peer"], groups[0], lines)
            if getattr(self, "_link_crypto", None) == "enc":     # the connector said ENCRYPTED first
                self._standin_release(getattr(self, "_link_peer", None), lines)
            who = mercury_crypto.key_owner(groups[0])
            lines.append(f"[mercury] encrypted with key {mercury_crypto.fingerprint_text(groups[0])}"
                         + (f" ({who})" if who else ""))
            if hasattr(self, "rig_display"):
                self.rig_display._enc_tag()
            return
        if kind == "badkey":
            hs = getattr(self, "_hs", None)
            if hs and self._home_key_applies(hs["peer"]):
                return                           # home's callsign: _home_key_link_end tries the next key
            import standin
            home = standin.home_call(self.cfg["mercury"])
            if standin.acting(self.cfg["mercury"]) and getattr(self, "_call_in_on", None) == home:
                # Dec 22: -2 called AG7JC with home's key while -4 stood in -- expected, not a key to compare
                lines.append(f"[mercury] {hs['peer'] if hs else 'A station'} called {home} with home's key, "
                             f"which this station doesn't hold: expected while answering as {home}. Its next "
                             f"call tries this station's key.")
                return

        text = mercury_crypto.event_text(kind, groups)
        if text:
            lines.append(f"[mercury] {text}")
            self.toast(text)

    # -- who answers as home on an encrypted link (home_key.py, Dec 21) --------

    def _home_key_applies(self, peer):
        import home_key
        import standin
        mc = self.cfg["mercury"]
        return bool(peer) and peer.upper() == standin.home_call(mc) and home_key.applies(mc, self.cfg)

    def _home_key_answered(self, peer, fp, lines):
        """An encrypted link with home's callsign: say who really answered."""
        if not self._home_key_applies(peer):
            return
        import home_key
        import standin
        mc = self.cfg["mercury"]
        home = standin.home_call(mc)
        try:
            who = home_key.answered_by(mc, fp)
        except OSError:
            return
        before = getattr(self, "_home_answered", None)
        if who:
            try:
                home_key.answered(mc, who)       # the search is over; a stand-in goes first next time
            except OSError:
                pass
        if who and who != home:
            self._home_answered = (who, time.time())
            if not before or before[0] != who:
                lines.append(f"[home] {who} is answering as {home} (its own key) -- home looks to be off the air")
                self.toast(f"{who} is answering as {home}")
        elif who == home:
            self._home_answered = None
            if before:
                lines.append(f"[home] {home} itself answered again (home's key)")

    def _home_key_prefer(self):
        """Stand-ins to try first: one with a signed claim, then the stations that passed
        mail on to this one lately, newest first (a stand-in relays as home does)."""
        import standin
        out = []
        try:
            st = self.home_state() if hasattr(self, "home_state") else None
        except Exception:                        # noqa: BLE001 -- a hint only
            st = None
        if st and st.get("who") and st.get("state") in ("standin", "lapsed"):
            out.append(st["who"])
        now = time.time()
        seen = {}
        import home_key
        try:
            home_at = home_key.home_answered_at()    # relays from before home answered on its own key don't count
        except OSError:
            home_at = 0
        msgs = getattr(self, "_inbox_msgs", None)
        for m in msgs if isinstance(msgs, list) else []:
            rb = (m.get("relayed_by") or "").upper() if isinstance(m, dict) else ""
            if not rb or m.get("direction") == "out":
                continue
            t = standin._ts(m.get("time"))
            if now - t <= standin.LEASE_S and t > home_at:
                seen[rb] = max(seen.get(rb, 0), t)
        out += [c for c, _t in sorted(seen.items(), key=lambda x: -x[1]) if c not in out]
        return out

    def _home_key_link_end(self):
        """A link with home's callsign ended without its handshake finishing: the far
        end may be a stand-in (or home again), so the next call tries the next key."""
        hs, self._hs = getattr(self, "_hs", None), None
        if not hs or hs["ok"] or not hs["failed"] or not self._home_key_applies(hs["peer"]):
            return
        import home_key
        import standin
        mc = self.cfg["mercury"]
        home = standin.home_call(mc)
        try:
            nxt = home_key.try_next(mc, prefer=self._home_key_prefer())
        except OSError as e:
            self._log(f"[crypto] {home}'s key: {e}")
            return
        if not nxt:
            self._log(f"[crypto] {home} didn't take the key held here, and no other station may stand in "
                      f"for it -- compare fingerprints with {home}")
            return
        whose = "home's own key" if nxt == home else f"{nxt}'s key, in case it is standing in"
        self._log(f"[crypto] {home} didn't take the key tried -- the next call to {home} uses {whose}")
        self._retry_key = "home's" if nxt == home else f"{nxt}'s"     # the panel: TRYING HOME'S KEY

    def _rns_rfcomm_check(self, lines):
        """Reticulum still opening /dev/rfcommN (from before Bluetooth TNCs connected
        directly) floods the log every few seconds: offer the fix once."""
        if getattr(self, "_rns_fix_offered", False):
            return
        if not any("could not open port /dev/rfcomm" in l for l in lines):
            return
        import tnc
        if not (tnc.DIRECT and tnc.reticulum_rfcomm_ports()):
            return
        self._rns_fix_offered = True
        ports = ", ".join(sorted(set(tnc.reticulum_rfcomm_ports())))

        def fix():
            try:
                n = tnc.fix_reticulum_ports()
            except OSError as e:
                self.alert("Not changed", str(e))
                return
            self._log(f"[tnc] Reticulum config: {n} KISS port(s) now {tnc.LINK} (was {ports})")
            if self.stack.rnsd and self.stack.rnsd.is_running:
                done = self.stack.restart_rnsd()
                self._log(f"[tnc] Reticulum restarted ({', '.join(done)})")
            self.toast("Reticulum now follows the TNC in use")
        self.confirm("Reticulum is looking for an old Bluetooth port",
                     f"Its config still names {ports}, which doesn't exist now that Bluetooth TNCs connect "
                     f"directly, so it retries every few seconds. Point it at the TNC in use ({tnc.LINK})? "
                     "The old config is kept as config.before-offgrid.", fix, yes="Fix and restart Reticulum")

    def _handle_rx_frame(self, frame):
        ts = datetime.now().strftime("%H:%M:%S")
        snr = frame.get("snr")
        snr_txt = f"{snr:.1f}" if isinstance(snr, (int, float)) else "?"
        row = Gtk.ListBoxRow(activatable=False, selectable=False,
                             child=self._heard_row((ts, str(frame.get("callsign", "?")),
                                                    str(frame.get("mode", "?")), snr_txt)))
        self.heard_list.prepend(row)
        self._heard_rows.insert(0, row)
        while len(self._heard_rows) > 50:
            self.heard_list.remove(self._heard_rows.pop())

    def _poll_status(self):
        if self._quitting:
            return False
        if self.stack.orphaned_riders() and not getattr(self, "_riders_stopping", False):
            # rnsd OffGrid started went away by itself or was killed: don't leave MeshChatX running alone
            self._riders_stopping = True

            def _riders():
                try:
                    for line in self.stack.stop_riders(why="rnsd exited"):
                        self.event_q.put(("log", line))
                finally:
                    self._riders_stopping = False
            threading.Thread(target=_riders, daemon=True).start()
        if cfgmod.changed_on_disk() and cfgmod.reload_into(self.cfg):
            # edited by hand while the app runs: use it, never write the old copy back over it
            self._log("[ui] config.json changed on disk -- reloaded")
            self.toast("config.json reloaded -- radio settings apply the next time HF starts")
        if hasattr(self, "tx_audio") and (self.tx_audio.radio() is not None) != self.tx_audio.button.get_visible():
            self.tx_audio.check()                      # HF just started or stopped: don't wait for the 10 s check
        if self.modem_client and self.modem_client.connected:
            threading.Thread(target=self._status_worker, daemon=True).start()
        elif self.stack.mercury_running:
            threading.Thread(target=self._read_rig_freq, daemon=True).start()
        if self._pat_expected and not self.stack.pat_running:
            # Pat exited on its own (or never really started): bring mail back
            self._stop_pat_now(" (Pat exited)")
        after = self.cfg["mercury"].get("resume_mail_after") or 0
        self._emcon_tick()
        if emcon.allows(self._emcon, "auto_resume") and self.stack.mail_resume_due(after):
            mins = f"{after // 60} minutes" if after >= 60 else f"{after} seconds"
            self._resume_mail_now(f" (nothing used Mercury for {mins})")
        self.lights["modem73"].set_color("green" if self.stack.modem73_running else "gray")
        if not self._mcx_busy:
            self._update_meshchatx_button()     # also catches Start All / Stop All / a crash
        self.systems.refresh()
        self._uv_net_tick()                       # a net on the UV-PRO that's over: back to APRS / MESH?
        if self._lent:
            self._watch_lent()
        self._refresh_anytone_light()
        try:
            self._refresh_mail()
        except OSError as e:
            print(f"[mail] refresh failed: {e}", flush=True)
        self._update_keep_awake()
        if time.monotonic() - self._battery_checked > 30:
            self._battery_checked = time.monotonic()
            self._refresh_battery()
        self._update_status_line()
        if time.monotonic() - getattr(self, "_plan_checked", 0) > 30:
            self._plan_checked = time.monotonic()
            self._refresh_plan_row()
        return True

    def _refresh_battery(self):
        state = battery.read()
        self._battery_order(state)
        shown = battery.describe(state)
        self.battery_box.set_visible(shown is not None)
        if shown:
            color, text = shown
            self.lights["battery"].set_color(color)
            self.battery_label.set_label(f"battery {text}")

    def _status_worker(self):
        client = self.modem_client
        if not client:
            return
        status = client.get_status()
        freq = client.get_freq_hz()
        if status:
            self.event_q.put(("status", status))
        if freq:
            self.event_q.put(("freq", freq))

    def _apply_status(self, status):
        state = status.get("channel_state", "idle")
        self.channel_light.set_color(CHANNEL_LIGHT.get(state, "gray"))
        self.channel_state_label.set_label(state.upper())
        snr = status.get("last_snr")
        self.readouts["SNR"].set_label(f"{snr:.1f} dB" if isinstance(snr, (int, float)) else "-- dB")
        ber = status.get("ber_ema")
        self.readouts["BER"].set_label(f"{ber:.4f}" if isinstance(ber, (int, float)) and ber >= 0 else "--")
        pop = status.get("population")
        self.readouts["Population"].set_label(str(pop) if pop is not None else "--")
        occ = status.get("occupancy_pct")
        self.readouts["Occupancy"].set_label(f"{occ}%" if occ is not None else "--%")
        self.rig_light.set_color("green" if status.get("rigctl_connected") else "red")
        self.audio_light.set_color("green" if status.get("audio_connected") else "red")

    def _update_keep_awake(self):
        hf = self.stack.modem73_running or self.stack.mercury_running
        if hf and self.cfg.get("keep_awake_while_hf", True) and not self.inhibitor.active:
            which = "Mercury" if self.stack.mercury_running else "modem73"
            ok, msg = self.inhibitor.acquire(f"{which} HF modem running")
            self._log(f"[ui] keeping the computer awake while {which} runs"
                      if ok else f"[ui] couldn't block suspend: {msg}")
        elif not hf and self.inhibitor.active:
            self.inhibitor.release()
            self._log("[ui] HF modem stopped -- normal suspend allowed again")


class OffGridApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS
                         if hasattr(Gio.ApplicationFlags, "DEFAULT_FLAGS") else Gio.ApplicationFlags.FLAGS_NONE)
        self.window = None
        self._held = False

    def do_activate(self):
        # second launch (dock icon, app grid) while running: bring the window back
        if self.window:
            self.window.show_window()
            return
        # the app's own icon (assets/icons/hicolor/*/apps/net.ag7jc.OffGridComms), for the window and About
        import status_bar_gtk
        status_bar_gtk._theme()
        Gtk.Window.set_default_icon_name(APP_ID)
        self.window = OffGridWindow(self)

    def hold_for_background(self):
        if not self._held:
            self.hold()
            self._held = True

    def release_background(self):
        if self._held:
            self._held = False
            self.release()


def run():
    import app_fonts
    app_fonts.register()          # Share Tech Mono for the Console theme -- before GTK opens the display
    app = OffGridApp()
    return app.run(None)


if __name__ == "__main__":
    run()
