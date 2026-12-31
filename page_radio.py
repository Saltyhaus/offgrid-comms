"""
Radios page: the HF radio and who has it, rig and frequency, modem73, MeshChatX and Reticulum.
Part of OffGridWindow (gtk_app.py); split out of it, unchanged.
"""

from ui_common import *  # noqa: F401,F403
from rig_display_gtk import PAGE_PAD  # noqa: E402
import rig_link  # noqa: E402
import mercury_status  # noqa: E402
import radio_devices  # noqa: E402


class _NoUnit:
    """A systemctl answer that says nothing (before NomadNet's state is read)."""
    returncode, stdout, stderr = 0, "", ""


class RadioMixin:
    # ----------------------------------------------------------------- radio

    def _build_radio_page(self):
        page = Adw.PreferencesPage(vexpand=True)
        # Console theme: the rig display sits above the page (it doesn't scroll away), in place
        # of the plain frequency dial; any other theme, the page as before
        import rig_display_gtk
        import vhf_display_gtk
        self.rig_display = rig_display_gtk.RigDisplay(self)
        if hasattr(self, "msg_strip"):
            self.rig_display.strips.append(self.msg_strip)
        self.vhf_display = vhf_display_gtk.VhfDisplay(self)
        area = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        area.append(self._radio_tabs())
        self.radio_screens = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vhomogeneous=False,
                                       interpolate_size=False)
        self.radio_screens.add_named(self.rig_display.box, "hf")
        self.radio_screens.add_named(self.vhf_display.box, "vhf")
        self.rig_display.box.set_visible(True)
        self.radio_screens.set_visible_child_name((self.cfg.get("ui") or {}).get("radio_tab", "hf")
                                                  if features.on(self.cfg, "vhf") else "hf")
        area.append(self.radio_screens)
        # Console: who has the HF radio, as a row of buttons under the screen (the page's Mode group hides)
        hfuse = Gtk.Box(spacing=12, css_classes=["hf-use"])
        hfuse.append(Gtk.Label(label="- HF USE -", css_classes=["rig-caption"], valign=Gtk.Align.CENTER))
        sel2 = self._hf_selector()
        sel2.set_hexpand(True)
        hfuse.append(sel2)
        # Pat on/off right here (it shares Mercury; the Mail menu has it too)
        self.pat_quick = Gtk.Button(label="PAT", css_classes=["rig-hw", "hf-pat"], valign=Gtk.Align.CENTER,
                                    tooltip_text="Pat (Winlink) on or off: Telnet, and HF through Mercury")
        self.pat_quick.connect("clicked", lambda _b: self.toggle_pat())
        hfuse.append(self.pat_quick)
        self._hfuse_row = hfuse
        area.append(hfuse)
        # ...and VHF's, under the VHF screen (Dec 18: switching APRS <-> MESH took the TNC window)
        vhfuse = Gtk.Box(spacing=12, css_classes=["hf-use"], visible=False)
        vhfuse.append(Gtk.Label(label="- VHF USE -", css_classes=["rig-caption"], valign=Gtk.Align.CENTER))
        sel3 = self._vhf_selector()
        sel3.set_hexpand(True)
        vhfuse.append(sel3)
        self._vhfuse_row = vhfuse
        area.append(vhfuse)
        # VHF tab on a large screen: the VHF stations heard, on a small map under the screen
        import map_mini_gtk
        self.vhf_map = map_mini_gtk.MiniMap(self, "VHF MAP", source="aprs", age="1h", list_rows=6, height=240)
        area.append(self.vhf_map.box)
        # ...and on the HF tab, the HF stations (positions from HF mail)
        self.hf_map = map_mini_gtk.MiniMap(self, "HF MAP", source="hf", age="24h", list_rows=6, height=240)
        area.append(self.hf_map.box)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        clamp = Adw.Clamp(maximum_size=1100, child=area, margin_top=12, margin_start=PAGE_PAD,
                          margin_end=PAGE_PAD, margin_bottom=4)
        # the screens fit the room the page actually gets (the TX-500 panel takes some), not the window
        # start narrow and grow into the room: starting wide made the window's minimum
        # wider than a tablet's screen for a moment, and a window can stay stretched by that
        self.rig_display.set_fit("tight")
        self.vhf_display.set_fit("tight")
        self._radio_fit = "tight"
        GLib.timeout_add(400, self._fit_radio_screens)
        self._rig_clamp = clamp
        clamp.set_valign(Gtk.Align.START)          # the screen keeps its height; the rest stays empty
        # scrolls like the other pages: the window must never need to be taller than the screen
        self._rig_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=clamp,
                                              propagate_natural_height=True, vexpand=False)
        outer.append(self._rig_scroll)
        outer.append(page)

        g = Adw.PreferencesGroup(title="Radio")
        import freq_dial
        self.freq_readout = freq_dial.FreqDial(digits=9, low=30_000, high=470_000_000,
                                               on_change=lambda hz: self.set_frequency(hz, quiet=True))
        self.freq_readout.set_margin_top(6)
        self.freq_readout.set_margin_bottom(2)
        g.add(self.freq_readout)
        self.radio_grid = Gtk.Label(label="", xalign=0, visible=False)
        self.radio_grid.add_css_class("dimmed")
        g.add(self.radio_grid)
        mail_row = Gtk.Box(spacing=8, margin_top=6, margin_bottom=8, homogeneous=True)
        self.radio_check_btn = button("Check mail", self.check_mail, "suggested-action pill",
                                      tooltip="Call home now to collect mail", icon="view-refresh-symbolic")
        self.radio_pause_btn = button("Pause mail", self.toggle_mail_pause, "pill",
                                      tooltip="Lend Mercury to HF Contact, Pat & co. for a while",
                                      icon="media-playback-pause-symbolic")
        mail_row.append(self.radio_check_btn)
        mail_row.append(self.radio_pause_btn)
        g.add(mail_row)
        page.add(g)                         # dial + mail buttons on top, then the rows
        self._radio_page, self._radio_g1 = page, g
        g = Adw.PreferencesGroup()
        self.radio_row = Adw.ComboRow(title="Rig", model=Gtk.StringList.new(self.radio_names))
        if self._radio in self.radio_names:
            self.radio_row.set_selected(self.radio_names.index(self._radio))
        self.radio_row.connect("notify::selected", self._on_radio_selected)
        self.rig_check_btn = Gtk.Button(label="Check", valign=Gtk.Align.CENTER,
                                        tooltip_text="CAT port, frequency and mode, sound card in and out, "
                                                     "power mode -- for this radio")
        self.rig_check_btn.add_css_class("flat")
        self.rig_check_btn.connect("clicked", lambda _b: __import__("radio_check_gtk").show(self, self._radio))
        self.radio_row.add_suffix(self.rig_check_btn)
        g.add(self.radio_row)

        links = Adw.ActionRow(title="Rig link / audio", subtitle="from modem73 while it runs")
        rl_box, self.rig_light = lit("rig")
        au_box, self.audio_light = lit("audio")
        links.add_suffix(rl_box)
        links.add_suffix(au_box)

        self.freq_row = Adw.EntryRow(title="Set frequency (MHz)", show_apply_button=True)
        self.freq_row.set_input_purpose(Gtk.InputPurpose.NUMBER)
        self.freq_row.connect("apply", lambda _r: self.set_frequency())
        self.freq_row.connect("entry-activated", lambda _r: self.set_frequency())
        g.add(self.freq_row)

        page.add(g)
        self._radio_g2 = g

        g = Adw.PreferencesGroup(title="Mode",
                                 description="Who has the HF radio. MERCURY = HF mail. RETICULUM = modem73 "
                                             "(and MeshChatX). OTHER APPS = WS (WSJT-X), JS8Call and the like. One at a time; "
                                             "OFF leaves MeshChatX up.")
        sel = self._hf_selector()
        sel.set_margin_top(4)
        sel.set_margin_bottom(4)
        g.add(sel)
        page.add(g)
        self._radio_mode_g = g
        page.add(self._vhf_group())
        page.add(self._other_apps_group())
        page.add(self.systems.make_signal_group())
        self._build_mesh_groups(page)

        # Reticulum on HF (modem73): details most days don't need
        g = Adw.PreferencesGroup()
        adv = Adw.SwitchRow(title="Show Reticulum-on-HF details",
                            subtitle="modem73 mode, link readouts, stations heard on HF",
                            active=bool((self.cfg.get("ui") or {}).get("show_rhf")))
        g.add(adv)
        page.add(g)
        self._rhf_adv_grp = g
        self._rhf_groups = []
        g = Adw.PreferencesGroup(title="Reticulum on HF: modem73 mode")
        g.add(links)
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                           max_children_per_line=4, min_children_per_line=2,
                           column_spacing=6, row_spacing=6)
        self.mode_buttons = {}
        first = None
        for name in self.cfg["modes"]:
            b = Gtk.ToggleButton(label=name)
            b.add_css_class("mode-btn")
            if first:
                b.set_group(first)
            else:
                first = b
            b.set_active(name == self._mode)
            b.connect("toggled", lambda b, n=name: b.get_active() and self.select_mode(n))
            flow.append(b)
            self.mode_buttons[name] = b
        g.add(flow)
        self.mode_desc = wrap_label("")
        self.mode_desc.set_margin_top(6)
        g.add(self.mode_desc)
        self._refresh_mode_desc()
        page.add(g)
        self._rhf_groups.append(g)

        # link status
        g = Adw.PreferencesGroup(title="Link status (modem73)")
        ch = Adw.ActionRow(title="Channel")
        self.channel_light = Light()
        ch.add_prefix(self.channel_light)
        self.channel_state_label = Gtk.Label(label="IDLE")
        self.channel_state_label.add_css_class("readout")
        ch.add_suffix(self.channel_state_label)
        g.add(ch)
        self.readouts = {}
        for name, default in (("SNR", "-- dB"), ("BER", "--"), ("Population", "--"), ("Occupancy", "--%")):
            r = Adw.ActionRow(title=name)
            v = Gtk.Label(label=default)
            v.add_css_class("readout")
            r.add_suffix(v)
            g.add(r)
            self.readouts[name] = v
        page.add(g)
        self._rhf_groups.append(g)

        # heard stations
        g = Adw.PreferencesGroup(title="Heard stations")
        self.heard_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.heard_list.add_css_class("boxed-list")
        self.heard_list.set_placeholder(wrap_label("Nothing heard yet.", xalign=0.5))
        head = self._heard_row(("TIME", "CALLSIGN", "MODE", "SNR"))
        head.add_css_class("heard-head")
        g.add(head)
        g.add(self.heard_list)
        page.add(g)
        self._rhf_groups.append(g)

        def show_adv(row, _p=None):
            for x in self._rhf_groups:
                x.set_visible(row.get_active())
            if _p is not None:
                self.cfg.setdefault("ui", {})["show_rhf"] = row.get_active()
                cfgmod.save_config(self.cfg, changed=["ui"])
        adv.connect("notify::active", show_adv)
        show_adv(adv)
        # Console: SETTINGS on the rig display slides this in from the right
        import radio_settings_gtk
        self.radio_settings = radio_settings_gtk.RadioSettings(self)
        over = Gtk.Overlay(child=outer)
        over.add_overlay(self.radio_settings.revealer)
        return over

    def open_radio_settings(self):
        if getattr(self, "_console", False) and hasattr(self, "radio_settings"):
            self.radio_settings.open(self._radio)
        else:
            self.open_profiles()

    def _fit_radio_screens(self):
        strip = getattr(self, "msg_strip", None)
        if getattr(self, "_console", False) and (self._rig_clamp.get_mapped() or
                                                 (strip is not None and strip.box.get_mapped())):
            import map_mini_gtk
            import rig_display_gtk
            room = rig_display_gtk.room_for(self)
            mode = rig_display_gtk.fit_for(room, rig_display_gtk.room_height(self))
            # the numbers in fit_for are for normal text: bigger text (the tablet profile,
            # GNOME's text size) needs more room, so step down until the screens really fit --
            # a layout wider than the window stretches the whole window past the screen's edge
            want = mode
            key = (room, mode, self.rig_display.box.get_visible(), self.vhf_display.box.get_visible())
            if key == getattr(self, "_fit_key", None):           # same room as last time: same answer
                mode = self._radio_fit
            for m in (() if key == getattr(self, "_fit_key", None) else
                      rig_display_gtk.FITS[rig_display_gtk.FITS.index(mode):]):
                mode = m
                if self._radio_fit != m:
                    self.rig_display.set_fit(m)
                    self.vhf_display.set_fit(m)
                    self._radio_fit = m
                need = max(rig_display_gtk.min_width(self.rig_display.box),
                           rig_display_gtk.min_width(self.vhf_display.box))
                if need <= room:
                    break
            self._fit_key = key
            if mode != getattr(self, "_strip_fit", None) and strip is not None:
                self._strip_fit = mode
                strip.set_fit(mode)
            if mode != want and mode != getattr(self, "_fit_logged", None):
                self._fit_logged = mode
                self._log(f"[ui] radio screens: {mode} layout (the {want} one needs more than {room} px here)")
            tab = self.radio_screens.get_visible_child_name()
            mm, other = (self.vhf_map, self.hf_map) if tab == "vhf" else (self.hf_map, self.vhf_map)
            other.set_shown(False)
            h = map_mini_gtk.plot_height(self._radio_spare(mm.box)) if mode == "wide" else None
            if h:
                mm.set_height(h)
            mm.set_shown(bool(h))
        return True

    def _radio_spare(self, skip):
        """Height left under the Radios page's screens (Dec 18: the map fills it instead of blank)."""
        import rig_display_gtk
        area = self._rig_clamp.get_child()
        width = max(1, area.get_width())
        used, n = 0, 0
        c = area.get_first_child()
        while c is not None:
            if c.get_visible() and c is not skip and c not in (self.hf_map.box, self.vhf_map.box):
                used += c.measure(Gtk.Orientation.VERTICAL, width)[1]
                n += 1
            c = c.get_next_sibling()
        used += max(0, n) * area.get_spacing() + 16 + 8      # the next card's spacing, margins
        return rig_display_gtk.room_height(self) - used

    def _radio_tabs(self):
        """Console: one tab per radio on this station -- HF (the rig) and VHF (the TNC) -- each
        with its own light, so the other one's state shows while you're on this one."""
        box = Gtk.Box(spacing=6, css_classes=["rig-tabs"])
        self._tab_btns, self._tab_lights = {}, {}
        first = None
        for key in ("hf", "vhf"):
            b = Gtk.ToggleButton(css_classes=["rig-tab"], group=first)
            first = first or b
            inner = Gtk.Box(spacing=8)
            light = Gtk.Box(css_classes=["sb-dot"], valign=Gtk.Align.CENTER)
            lab = Gtk.Label()
            inner.append(light)
            inner.append(lab)
            b.set_child(inner)
            b.connect("toggled", lambda btn, k=key: btn.get_active() and self._show_radio_tab(k))
            box.append(b)
            if key == "hf":                          # which HF radio: a menu right beside its tab
                self._radio_pick = Gtk.MenuButton(icon_name="pan-down-symbolic", css_classes=["rig-tab", "pick"],
                                                  tooltip_text="Pick the HF radio")
                pop = Gtk.Popover()
                self._radio_pick.set_popover(pop)
                pop.connect("show", lambda p: self._fill_radio_pick(p))
                box.append(self._radio_pick)
            self._tab_btns[key] = (b, lab)
            self._tab_lights[key] = light
        self._update_radio_tabs()
        want = (self.cfg.get("ui") or {}).get("radio_tab", "hf")
        self._tab_btns.get(want, self._tab_btns["hf"])[0].set_active(True)
        return box

    def _fill_radio_pick(self, pop):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=6, margin_bottom=6,
                      margin_start=6, margin_end=6)
        for name in self.radio_names:
            b = Gtk.Button(label=("● " if name == self._radio else "   ") + name, css_classes=["flat"])
            b.get_child().set_xalign(0)
            b.connect("clicked", lambda _b, n=name: (pop.popdown(), self.radio_row.set_selected(self.radio_names.index(n))))
            box.append(b)
        more = Gtk.Button(label="Radio profiles…", css_classes=["flat"])
        more.connect("clicked", lambda _b: (pop.popdown(), self.open_profiles()))
        box.append(Gtk.Separator())
        box.append(more)
        pop.set_child(box)

    def _show_radio_tab(self, key):
        if not hasattr(self, "radio_screens"):
            return
        self.radio_screens.set_visible_child_name(key)
        tb = getattr(self, "_tab_btns", {}).get(key)
        if tb is not None and not tb[0].get_active():
            tb[0].set_active(True)        # the tab button with the screen (Dec 18: RADIO from a chat)
        if hasattr(self, "_hfuse_row"):
            self._hfuse_row.set_visible(getattr(self, "_console", False) and key == "hf")
            self._vhfuse_row.set_visible(getattr(self, "_console", False) and key == "vhf"
                                         and features.on(self.cfg, "vhf"))
        ui = self.cfg.setdefault("ui", {})
        if ui.get("radio_tab") != key:
            ui["radio_tab"] = key
            cfgmod.save_config(self.cfg, changed=["ui"])
        (self.vhf_display if key == "vhf" else self.rig_display).render()

    def _update_radio_tabs(self):
        if not hasattr(self, "_tab_btns"):
            return
        import vhf_state
        st = self.stack
        hf_on = st.mercury_running or st.modem73_running
        self._tab_btns["hf"][1].set_label(f"HF · {self._radio or 'no radio'}")
        try:
            vs = self._vhf_state()
        except AttributeError:                      # the TNC isn't set up yet (still building)
            vs = "off"
        self._tab_btns["vhf"][1].set_label("VHF · " + {"aprs": "APRS", "mesh": "MESH"}.get(vs, "OFF"))
        self._tab_btns["vhf"][0].set_visible(features.on(self.cfg, "vhf"))
        for key, colour in (("hf", "green" if hf_on else "gray"),
                            ("vhf", vhf_state.tab_light(vs, getattr(self, "_aprs_wanted", False)))):
            light = self._tab_lights[key]
            for c in ("green", "orange", "red"):
                light.remove_css_class(c)
            if colour != "gray":
                light.add_css_class(colour)

    def _radio_extras(self):
        """The Radios page's set-once groups: in Console they live in Systems > Radios and TNCs."""
        out = [getattr(self, "vhf_grp", None), getattr(self, "other_apps_grp", None),
               getattr(self.systems, "sig_group", None)]
        out += [getattr(self, "_rhf_adv_grp", None)]          # (the mesh groups: Setup > Mesh, both themes)
        out += list(getattr(self, "_rhf_groups", []))
        return [g for g in out if g is not None]

    def _move_radio_extras(self, console):
        dest = self.systems.pages["radios"] if console else self._radio_page
        for g in self._radio_extras():
            page = g.get_ancestor(Adw.PreferencesPage)
            if page is dest:
                continue
            if page is not None:
                page.remove(g)
            dest.add(g)

    def _sync_radio_page(self, console):
        """Console: the rig display instead of the plain dial (same frequency, same tuning); the
        radio picker on the HF tab, HF USE under the screen, and the set-once groups moved to
        Systems > Radios and TNCs. Any other theme: the page as it was."""
        if not hasattr(self, "rig_display"):
            return
        if hasattr(self, "_radio_g1"):
            for g in (self._radio_g1, self._radio_g2, self._radio_mode_g):
                g.set_visible(not console)
            self._move_radio_extras(console)
            self._radio_page.set_visible(not console)
            self._hfuse_row.set_visible(console and self.radio_screens.get_visible_child_name() == "hf")
            self._vhfuse_row.set_visible(console and self.radio_screens.get_visible_child_name() == "vhf"
                                         and features.on(self.cfg, "vhf"))
        self.rig_display.box.set_visible(True)
        self._rig_clamp.set_visible(console)
        self._rig_scroll.set_visible(console)
        self._rig_scroll.set_vexpand(console)
        if hasattr(self, "msg_strip"):
            self.msg_strip.box.set_visible(console)
            self._msg_strip_clamp.set_visible(console)
            if console:
                self.msg_strip.render()
        self.freq_readout.set_visible(not console)
        if console:
            self.rig_display.set_hz(self.freq_readout.hz)
            self.rig_display.render()

    def _heard_row(self, values):
        box = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=6, margin_bottom=6)
        for v, width, expand in zip(values, (8, 10, 12, 6), (False, True, True, False)):
            lbl = Gtk.Label(label=v, xalign=0, width_chars=width, hexpand=expand,
                            ellipsize=Pango.EllipsizeMode.END)
            lbl.add_css_class("mono")
            box.append(lbl)
        return box

    # ------------------------------------------------------------------ mesh

    def _build_mesh_groups(self, page):
        """Mesh (Reticulum) on the Radios page: MeshChatX and network status.
        Hidden with the Mesh feature off. They live in Setup > Mesh (Dec 20)."""
        self.mesh_groups = []
        self._build_mesh_start_group(page)
        g = Adw.PreferencesGroup(title="MeshChatX",
                                 description="On its own, without rigctld/modem73 -- for the anchor's "
                                             "TCP link, LAN or the VHF TNC.")
        fb = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                         max_children_per_line=4, min_children_per_line=2,
                         column_spacing=6, row_spacing=6)
        self.mcx_btn = Gtk.Button()
        self.mcx_btn.add_css_class("start-btn")
        mcx_box = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.mcx_spinner = Gtk.Spinner(visible=False)
        self.mcx_label = Gtk.Label(label="Start MeshChatX")
        mcx_box.append(self.mcx_spinner)
        mcx_box.append(self.mcx_label)
        self.mcx_btn.set_child(mcx_box)
        self.mcx_btn.connect("clicked", lambda _b: self._toggle_meshchatx())
        self._mcx_busy = None            # None, "starting" or "stopping"
        fb.append(self.mcx_btn)
        fb.append(button("Open", self.open_meshchatx, "suggested-action", icon="web-browser-symbolic"))
        fb.append(button("Announce", self.announce_meshchatx, None, icon="mark-location-symbolic"))
        g.add(fb)
        page.add(g)
        self.mesh_groups.append(g)

        self._build_nomadnet_group(page)

        g = Adw.PreferencesGroup(title="Network status")
        hdr = Gtk.Box(spacing=6)
        hdr.append(button("", self.refresh_network_status, "flat", tooltip="Refresh now",
                          icon="view-refresh-symbolic"))
        g.set_header_suffix(hdr)
        r = Adw.ActionRow(title="Reticulum")
        b1, self.rnsd_light = lit("rnsd")
        b2, self.nomadnet_light = lit("propagation (nomadnet)")
        r.add_suffix(b1)                 # (NomadNet's light lives in its own group above: stopped isn't an error)
        # rnsd may not start with OffGrid now (Setup > Mesh): its own Start / Stop (Dec 20)
        self.rnsd_btn = Gtk.Button(label="Start", valign=Gtk.Align.CENTER, css_classes=["pill"])
        self.rnsd_btn.connect("clicked", lambda _b: self._toggle_rnsd())
        r.add_suffix(self.rnsd_btn)
        g.add(r)
        self.net_auto_row = Adw.SwitchRow(title="Auto-refresh every 10 s", active=True)
        g.add(self.net_auto_row)
        self.net_status_text = text_view("netstat")
        sw = Gtk.ScrolledWindow(min_content_height=220, margin_top=8)
        sw.set_child(self.net_status_text)
        sw.add_css_class("card")
        g.add(sw)
        page.add(g)
        self.mesh_groups.append(g)

    # ------------------------------------------------- HF radio: who has it

    HF_CHOICES = (("off", "OFF"), ("mercury", "MERCURY"), ("reticulum", "RETICULUM"), ("apps", "OTHER APPS"))

    def _hf_selector(self):
        """OFF | MERCURY | RETICULUM -- the same switch on HF Mail and Radio."""
        if not hasattr(self, "hf_selectors"):
            self.hf_selectors = []
            self._hf_busy = None
        box = Gtk.Box(homogeneous=True, hexpand=False)
        box.add_css_class("linked")
        btns = {}
        for key, label in self.HF_CHOICES:
            b = Gtk.Button(label=label)
            b.add_css_class("setup-btn")
            b.connect("clicked", lambda _b, k=key: self._hf_clicked(k))
            box.append(b)
            btns[key] = b
        self.hf_selectors.append(btns)
        return box

    def _hf_state(self):
        if self._lent:
            return "apps"
        if self.stack.mercury_running:
            return "mercury"
        if self.stack.modem73_running:
            return "reticulum"
        return "off"

    def _update_hf_selector(self):
        cur, busy = self._hf_state(), self._hf_busy
        for btns in self.hf_selectors:
            for key, label in self.HF_CHOICES:
                b = btns[key]
                b.set_label("STARTING…" if busy == key else label)
                b.set_sensitive(not busy)
                if key == (busy or cur):
                    b.add_css_class("current")
                else:
                    b.remove_css_class("current")

    def _update_mercury_button(self):
        self._update_hf_selector()

    def _hf_clicked(self, target):
        if self._hf_busy:
            return
        need = {"mercury": "hf", "reticulum": "reticulum_hf", "apps": "other_apps"}.get(target)
        if need and not emcon.allows(self._emcon, need):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, need))
            self._update_hf_selector()
            return
        if target == "mercury" and not emcon.allows(self._emcon, "mail_auto"):
            self._burst, self._burst_linked = time.monotonic(), False      # one session, then quiet
        if target == "mercury" and self.stack.pat_running:
            def answer(rid):
                if rid == "pat":
                    if self.stack.mercury_running:
                        self.toast("Pat already has Mercury")
                    else:
                        self.start_mercury(for_pat=True)
                elif rid == "mail":
                    self._stop_pat_now()
                    if not self.stack.mercury_running:
                        self.start_mercury()
            self.ask("Pat is on", "Who gets Mercury?", answer,
                     [("no", "Cancel", None), ("pat", "Pat (Telnet + HF)", None),
                      ("mail", "Mail (turn Pat off)", "suggested")], default="mail")
            return
        if target == "mercury" and self.stack.mail_paused:
            self._resume_mail_now()
            return
        if target == self._hf_state():
            self.toast({"off": "HF radio is already off", "mercury": "Mercury is already running",
                        "reticulum": "Reticulum is already on HF",
                        "apps": "The radio is already lent to other apps"}[target])
            return
        if target == "apps":
            self.pick_other_app()
            return
        if self._lent:
            self._end_lend(stop_rig=(target != "mercury"))
        if target == "mercury":
            self.start_mercury()          # outbox warning + stops modem73 (asks first)
        elif target == "reticulum":
            self.start_all()              # stops Mercury (asks first)
        else:
            self.hf_off()

    def pick_other_app(self):
        """OTHER APPS: which app to open with the radio -- WS (with GridTracker if you like), JS8Call, or
        just lend the radio and open one yourself."""
        oa = self.cfg.get("other_apps") or {}
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        have = {k: bool(other_apps.find(k, self.cfg)) for k in ("wsjtx", "js8call", "gridtracker")}
        gt = Gtk.CheckButton(label="Open GridTracker with WS" + ("" if have["gridtracker"] else " (not installed)"),
                             active=bool(oa.get("with_gridtracker", True)) and have["gridtracker"],
                             sensitive=have["gridtracker"])
        box.append(gt)
        missing = [other_apps.APPS[k]["name"] for k in ("wsjtx", "js8call") if not have[k]]
        if missing:
            box.append(Gtk.Label(label=f"Not installed here: {', '.join(missing)}.", wrap=True, xalign=0,
                                 max_width_chars=40, css_classes=["dim-label", "caption"]))

        def done(rid):
            if rid == "cancel":
                return
            if gt.get_sensitive() and gt.get_active() != bool(oa.get("with_gridtracker", True)):
                self._set_other_app_opt("with_gridtracker", gt.get_active())
            if rid == "lend":
                self.lend_radio(asked=True)
            else:
                self.open_other_app(rid, asked=True)       # lends the radio first, then opens it
        responses = [("cancel", "Cancel", None)]
        if have["wsjtx"]:
            responses.append(("wsjtx", "WS (WSJT-X)", "suggested"))
        if have["js8call"]:
            responses.append(("js8call", "JS8Call", "suggested" if not have["wsjtx"] else None))
        responses.append(("lend", "Just lend the radio", None))
        stop = ("Mercury and mail stop; messages wait in the outbox. " if self.stack.mercury_running else
                "Reticulum on HF stops. " if self.stack.modem73_running else "")
        self.ask(f"Lend the {self._radio} to…", f"{stop}Rig control stays on 127.0.0.1:{self._rig_port()} for "
                 "the app.", done, responses, default=responses[1][0], extra=box)

    def _radio_plugged(self, radio):
        if not radio or radio not in self.cfg["radios"]:
            self.ask("No radio set up yet", "Add your HF radio first: Systems > Radio profiles > Add a radio "
                     "(FT-991A, KX3, TX-500 or any Hamlib rig), then pick its port and sound card.",
                     lambda rid: rid == "go" and self.open_profiles(),
                     [("cancel", "Not now", None), ("go", "Radio profiles…", "suggested")], default="go")
            return False
        dev = self.cfg["radios"].get(radio, {}).get("device", "")
        if not dev:
            self.alert(f"The {radio} has no port yet", "Pick its serial port in Systems > Radio profiles, then Save.")
            return False
        if dev and not os.path.exists(dev):
            others = [name for name, r in self.cfg["radios"].items()
                      if name != radio and r.get("device") and os.path.exists(r["device"])]
            hint = (f"\n\nPlugged in right now: {', '.join(others)} -- pick it on the Radios page."
                    if others else "\n\nCheck the USB cable and that the radio is on.")
            self.alert(f"The {radio} isn't connected", f"Its serial port isn't there:\n{dev}{hint}")
            return False
        return True

    # ------------------------------------------------- HF radio lent to other apps

    def _other_apps_group(self):
        oa = self.cfg.get("other_apps") or {}
        g = Adw.PreferencesGroup(
            title="Other apps",
            description="WS (WSJT-X), JS8Call and the like. OTHER APPS stops Mercury and modem73 (they hold the "
                        "sound card) and keeps rig control running, so the apps share the radio through it. "
                        "Mail waits in the outbox.")
        self.apps_status = wrap_label("")
        self.apps_status.set_margin_bottom(6)
        g.add(self.apps_status)
        for key in other_apps.RADIO_APPS:
            r = Adw.ActionRow(title=other_apps.APPS[key]["name"])
            b = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b, k=key: self.open_other_app(k))
            r.add_suffix(b)
            r.set_activatable_widget(b)
            g.add(r)
        gt = Adw.SwitchRow(title="Open GridTracker with them", subtitle="Map and call roster from the decodes",
                           active=bool(oa.get("with_gridtracker", True)))
        gt.connect("notify::active", lambda r, _p: self._set_other_app_opt("with_gridtracker", r.get_active()))
        g.add(gt)
        self.apps_back = Gtk.Button(label="Back to mail", halign=Gtk.Align.START, margin_top=8, visible=False)
        self.apps_back.add_css_class("suggested-action")
        self.apps_back.connect("clicked", lambda _b: self.back_to_mail())
        g.add(self.apps_back)
        self._refresh_apps_status()
        self.other_apps_grp = g
        return g

    def _set_other_app_opt(self, k, v):
        self.cfg.setdefault("other_apps", {})[k] = v
        cfgmod.save_config(self.cfg, changed=["other_apps"])

    def _rig_port(self, radio=None):
        return self.cfg["radios"].get(radio or self._radio, {}).get("rigctld_port", 4532)

    # ----------------------------------------------------------- radio/mode

    def open_profiles(self):
        import profiles_gtk
        self._profiles = profiles_gtk.ProfilesWindow(self)

    def refresh_radio_list(self, select=None):
        """The Rig list after a profile was added, removed or picked."""
        names = self.radio_names = list(self.cfg["radios"].keys())
        want = (select if select in names else
                self._radio if self._radio in names else (names[0] if names else ""))
        self._radio_list_updating = True          # swapping the model fires notify::selected
        try:
            self.radio_row.set_model(Gtk.StringList.new(names))
            if want in names:
                self.radio_row.set_selected(names.index(want))
        finally:
            self._radio_list_updating = False
        if want and want != self._radio:
            self._on_radio_selected(self.radio_row, None)

    def _remember_radio(self, radio):
        if self.cfg.get("last_radio") != radio:
            self.cfg["last_radio"] = radio
            cfgmod.save_config(self.cfg, changed=["last_radio"])

    def _on_radio_selected(self, row, _pspec):
        if getattr(self, "_radio_list_updating", False):
            return
        i = row.get_selected()
        if i == Gtk.INVALID_LIST_POSITION or i >= len(self.radio_names):
            return
        radio = self.radio_names[i]
        if radio == self._radio:
            return
        self._radio = radio
        self._update_mail_radio_label()
        self._remember_radio(radio)
        if getattr(self, "radio_panel", None):
            self.radio_panel.sync(radio)
        self.freq_readout.set_hz(None, force=True)
        if hasattr(self, "rig_display"):
            self.rig_display.set_hz(None)
            self.rig_display.dial.set_hz(None, force=True)
            self.rig_display._last = {}
            self.rig_display.render()
        if self._lent:                            # WSJT-X & co. follow to the new radio
            port = self._rig_port(radio)
            self._log(f"[apps] rig control moves to the {radio} (127.0.0.1:{port})")
            self.toast(f"Rig control for other apps is now the {radio} on port {port}")

            def move():
                if self.stack.rigctld:
                    self.stack.rigctld.stop()
                self.stack.start_rigctld(radio)
            threading.Thread(target=move, daemon=True).start()
            return
        if not (self.stack.modem73 and self.stack.modem73.is_running):
            return
        self._log(f"[ui] switching radio to {radio} -- this bounces modem73, MeshChatX stays up")
        threading.Thread(target=self._switch_radio_worker, args=(radio, self._mode), daemon=True).start()

    def _switch_radio_worker(self, radio, mode):
        if self.modem_client:
            self.modem_client.close()
            self.modem_client = None
        self.stack.switch_radio(radio, mode)
        self._connect_modem_client()

    def _refresh_mode_desc(self):
        self.mode_desc.set_label(self.cfg["modes"].get(self._mode, {}).get("description", ""))

    def select_mode(self, name):
        if name == self._mode:
            return
        self._mode = name
        self._refresh_mode_desc()
        mode = self.cfg["modes"][name]
        self.cfg["last_mode"] = name
        cfgmod.save_config(self.cfg, changed=["last_mode"])
        if self.modem_client and self.modem_client.connected:
            fields = {k: v for k, v in mode.items() if k != "description"}
            resp = self.modem_client.set_config(**fields)
            ok = bool(resp and resp.get("ok"))
            self._log(f"[ui] live mode change to {name}: {'ok' if ok else 'FAILED'}")
        else:
            self._log(f"[ui] mode set to {name} (will apply once modem73 is running)")

    def set_frequency(self, mhz=None, quiet=False):
        """mhz: MHz (7.104) or Hz (7104000). quiet: from the dial -- no toast when it works."""
        raw = str(mhz) if mhz else self.freq_row.get_text().strip().replace(",", ".")
        if not raw:
            return
        try:
            value = float(raw)
        except ValueError:
            self.alert("Not a frequency", f"'{raw}' isn't a number. Enter MHz, e.g. 7.104")
            return
        hz = int(round(value * 1_000_000)) if value < 1000 else int(value)
        if self.modem_client and self.modem_client.connected:
            ok = self.modem_client.set_freq_hz(hz)
            self._log(f"[ui] set frequency to {hz} Hz: {'ok' if ok else 'FAILED'}")
            if not (quiet and ok):
                self.toast(f"{hz / 1e6:.6f} MHz " + ("set" if ok else "FAILED"))
            return
        # in a session (or a call) with another station, a new frequency drops it: they stay where they are
        if not getattr(self, "_qsy_ok", False) and self._hf_session():
            self._ask_qsy(hz, quiet)
            return
        self._dial_at, self._dial_hz = time.monotonic(), hz      # Mercury's cached reading won't move it back
        # Mercury mode (or nothing running): rigctld if it's up, else the serial port
        rig = self._rig_args()
        if not rig:
            self.alert("Radio not reachable", f"Can't reach the {self._radio} -- is it plugged in?")
            return

        def work():
            if rig[1] == "2":                 # through rigctld: the shared connection (rig_link)
                ok, msg = rig_link.set_freq(int(rig[3].rpartition(":")[2]), hz)
            else:
                try:
                    r = subprocess.run(["rigctl", *rig, "F", str(hz)], capture_output=True, text=True, timeout=10)
                    ok = r.returncode == 0
                    msg = "ok" if ok else (r.stderr.strip() or r.stdout.strip() or "FAILED")
                except (OSError, subprocess.TimeoutExpired) as e:
                    ok, msg = False, str(e)
            self.event_q.put(("log", f"[ui] set frequency to {hz} Hz: {msg}"))
            if not (quiet and ok):
                self.event_q.put(("toast", f"{hz / 1e6:.6f} MHz " + ("set" if ok else "FAILED -- see Log")))
            if ok:
                self._read_rig_freq()
        threading.Thread(target=work, daemon=True).start()

    def _hf_session(self):
        """The peer if Mercury is in a session or a call right now, else None."""
        if not self.stack.mercury_running:
            return None
        st = getattr(self, "_merc_st", None)
        if getattr(self, "_link_state", None) in ("connected", "calling") or mercury_status.in_session(st):
            return getattr(self, "_link_peer", None) or (st or {}).get("dest_callsign") or self._home()
        return None

    def _ask_qsy(self, hz, quiet):
        peer = self._hf_session() or "the other station"
        was = self.signal_log.freq
        where = f" (they stay on {was / 1e6:.4f} MHz)" if was else ""

        def answer(rid):
            if rid == "go":
                self._log(f"[ui] frequency changed to {hz} Hz during the session with {peer}")
                self._qsy_ok = True
                try:
                    self.set_frequency(hz, quiet=quiet)
                finally:
                    self._qsy_ok = False
            elif was:                                    # put the dial back where the radio still is
                self.freq_readout.set_hz(was, force=True)
                if hasattr(self, "rig_display"):
                    self.rig_display.dial.set_hz(was, force=True)
        self.ask("Change frequency?",
                 f"You're in a session with {peer}. Changing frequency will drop it{where}.",
                 answer, [("stay", "Stay", None), ("go", "Change anyway", "destructive")], default="stay")

    def _rig_args(self):
        name = self._radio
        r = self.cfg["radios"].get(name, {})
        st = self.stack
        if st.rigctld and st.rigctld.is_running and st.rigctld_radio == name:
            return ["-m", "2", "-r", f"127.0.0.1:{r.get('rigctld_port', 4532)}"]
        panel = getattr(self, "radio_panel", None)
        if panel is not None and getattr(panel, "radio", None) == name:
            from systems_page import port_open
            if port_open(r.get("rigctld_port", 4532)):   # the side panel's rigctld has the port: go through it
                return ["-m", "2", "-r", f"127.0.0.1:{r.get('rigctld_port', 4532)}"]
        dev = r.get("device") or ""
        if not dev or not os.path.exists(dev):
            return None
        return ["-m", str(r.get("hamlib_model", 2)), "-r", dev, "-s", str(r.get("baud", 38400))] + \
            radio_devices.serial_args(r)

    def _read_rig_freq(self):
        """Background thread: read the dial through our rigctld (never fight it for the port)."""
        rig = self._rig_args()
        if not rig or rig[1] != "2":
            return
        hz = rig_link.get_freq(int(rig[3].rpartition(":")[2]))
        if hz:
            self.event_q.put(("freq", hz))

    # ---------------------------------------------------------- HF stack

    def start_all(self):
        """Reticulum on HF: rigctld + modem73, and MeshChatX if it isn't up."""
        radio, mode = self._radio, self._mode
        if not self._radio_plugged(radio):
            return

        def go():
            self._log(f"[ui] starting Reticulum on HF: radio={radio} mode={mode}")
            self._hf_busy = "reticulum"
            self._update_hf_selector()
            threading.Thread(target=self._start_all_worker, args=(radio, mode), daemon=True).start()
        if self.stack.mercury_running:
            self.confirm("Mercury is using the radio",
                         "Stop Mercury and put Reticulum on HF instead? Anything in the outbox stays queued.",
                         lambda: (self.stop_mercury(), go()), yes="Switch")
            return
        go()

    def _start_all_worker(self, radio, mode):
        st = self.stack
        if st.rigctld and st.rigctld.is_running:
            st.rigctld.stop()
        ok = st.start_rigctld(radio) and st.start_modem73(radio, mode)
        if ok and not self._meshchatx_running():
            ok = st.start_meshchatx()
        self.event_q.put(("reticulum_result", ok))
        if not ok:
            self.event_q.put(("log", "[ui] one or more processes failed to start -- check the log above"))
        self._connect_modem_client()
        self.cfg["last_radio"] = radio
        self.cfg["last_mode"] = mode
        cfgmod.save_config(self.cfg, changed=["last_radio", "last_mode"])

    def stop_all(self):
        self._modem_connect_stop.set()
        if self.modem_client:
            self.modem_client.close()
            self.modem_client = None
        self.stack.stop_all()
        self._log("[ui] stack stopped")

    # ------------------------------------------------------------ MeshChatX

    def open_meshchatx(self):
        mc = self.cfg["meshchatx"]
        host = "127.0.0.1" if mc["host"] == "0.0.0.0" else mc["host"]
        webbrowser.open(f"{mc.get('scheme', 'https')}://{host}:{mc['port']}")

    def announce_meshchatx(self):
        """MeshChatX announces, as itself, through its own API -- OffGrid never touches its
        identity or storage (a second process doing that caused the storage-lock and
        ratchet-corruption bugs earlier on). A tap: allowed at any EMCON that has a way out."""
        def work(api):
            api.announce()
            GLib.idle_add(self._log, "[ui] MeshChatX announced")
            GLib.idle_add(self.toast, "Announced")
        self._mesh_try(work, "Announce")

    def _meshchatx_running(self):
        mc = self.stack.meshchatx
        if mc and mc.is_running:
            return True
        # one this app didn't start (left over from before, or started by hand)
        return self._meshchatx_answers()

    def _stop_other_meshchatx(self):
        port = str(self.cfg["meshchatx"]["port"])
        try:
            out = subprocess.run(["pgrep", "-f", "meshchatx"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return
        for pid in out.split():
            try:
                cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            args = [a.decode(errors="replace") for a in cmdline]
            if any("meshchatx" in a for a in args[:2]) and port in args and int(pid) != os.getpid():
                self.event_q.put(("log", f"[ui] stopping MeshChatX the app didn't start (pid {pid})"))
                try:
                    os.kill(int(pid), 15)
                except OSError:
                    pass
        for _ in range(20):
            if not self._meshchatx_answers():
                return
            time.sleep(0.25)

    def _meshchatx_answers(self):
        mc = self.cfg["meshchatx"]
        host = "127.0.0.1" if mc["host"] in ("0.0.0.0", "") else mc["host"]
        try:
            with socket.create_connection((host, int(mc["port"])), timeout=0.3):
                return True
        except OSError:
            return False

    def _update_meshchatx_button(self):
        if hasattr(self, "_update_vhf_mcx"):
            self._update_vhf_mcx()                   # the same button on the VHF card
        busy = self._mcx_busy
        on = self._meshchatx_running()
        for c in ("start-btn", "stop-btn", "busy-btn"):
            self.mcx_btn.remove_css_class(c)
        if busy:
            self.mcx_btn.add_css_class("busy-btn")
            self.mcx_label.set_label("Starting…" if busy == "starting" else "Stopping…")
        else:
            self.mcx_btn.add_css_class("stop-btn" if on else "start-btn")
            self.mcx_label.set_label("Stop MeshChatX" if on else "Start MeshChatX")
        self.mcx_spinner.set_visible(bool(busy))
        self.mcx_spinner.set_spinning(bool(busy))
        self.mcx_btn.set_sensitive(not busy)

    def _toggle_rnsd(self):
        """Start or stop Reticulum by hand. Stopping takes MeshChatX (and the node) with it."""
        if getattr(self, "_rnsd_busy", False):
            return
        going = self.rnsd_btn.get_label() == "Start"
        self._rnsd_busy = True
        self.rnsd_btn.set_sensitive(False)

        def work():
            if going:
                ok = self.stack.start_rnsd()
                lines = ["[mesh] rnsd started" if ok else "[mesh] rnsd didn't start -- see the log above"]
                try:
                    import nomadnet_svc
                    ln = nomadnet_svc.on_app_start(self.cfg, rnsd_ok=ok)
                    if ln:
                        lines.append(ln)
                except Exception:                  # noqa: BLE001
                    pass
            else:
                lines = self.stack.stop_rnsd() + ["[mesh] rnsd stopped"]
            GLib.idle_add(done, lines)

        def done(lines):
            for ln in lines:
                self._log(ln)
            self._rnsd_busy = False
            self.rnsd_btn.set_sensitive(True)
            self.rnsd_btn.set_label("Stop" if going else "Start")
            self._update_meshchatx_button()
            self._refresh_nomadnet()
            self.refresh_network_status()
            return False
        threading.Thread(target=work, daemon=True).start()

    # -- what starts when OffGrid opens (mesh_start, Dec 20)

    def _build_mesh_start_group(self, page):
        import mesh_start
        g = Adw.PreferencesGroup(
            title="When OffGrid opens",
            description="What of the mesh starts when you open OffGrid. Nothing starts with the computer. "
                        "Off: it starts when you press Start (or when VHF goes to MESH).")
        self.mesh_start_rows = {}
        for what in ("rnsd", "meshchatx", "nomadnet"):
            r = Adw.SwitchRow(title=mesh_start.NAMES[what])
            r.connect("notify::active", lambda row, _p, w=what: self._mesh_start_set(w, row.get_active()))
            g.add(r)
            self.mesh_start_rows[what] = r
        page.add(g)
        self.mesh_groups.append(g)
        self._mesh_start_quiet = False
        self._mesh_start_fill()

    def _mesh_start_fill(self):
        import mesh_start
        rows = getattr(self, "mesh_start_rows", None)
        if not rows:
            return
        self._mesh_start_quiet = True
        try:
            st = getattr(self, "_nn_state", (None, None))[0]
            nn_on = (getattr(self, "_nn_state", (None, None))[1] in ("offgrid", "login")) if st else \
                mesh_start.wants(self.cfg, "nomadnet", run=lambda *a, **k: _NoUnit())
            rows["nomadnet"].set_visible(bool(st and st.get("installed")))
            rows["nomadnet"].set_active(bool(nn_on))
            rows["meshchatx"].set_active(mesh_start.wants(self.cfg, "meshchatx"))
            need = [mesh_start.NAMES[x] for x, on in (("meshchatx", rows["meshchatx"].get_active()),
                                                      ("nomadnet", rows["nomadnet"].get_active())) if on]
            rows["rnsd"].set_active(mesh_start.wants(self.cfg, "rnsd") or bool(need))
            rows["rnsd"].set_sensitive(not need)
            rows["rnsd"].set_subtitle(f"On while {' and '.join(need)} {'is' if len(need) == 1 else 'are'} -- "
                                      "they ride it" if need else "The base the rest rides on")
            rows["meshchatx"].set_subtitle("Its page at Open; Announce and Start are below")
            rows["nomadnet"].set_subtitle("Stores and forwards for stations that are away -- costs battery")
        finally:
            self._mesh_start_quiet = False

    def _mesh_start_set(self, what, on):
        import mesh_start
        if self._mesh_start_quiet:
            return
        ok, msg = mesh_start.set_wants(self.cfg, what, on)
        if not ok:
            self.alert("Not changed", msg)
        else:
            cfgmod.save_config(self.cfg, changed=["mesh", "nomadnet"])
            self._log(f"[mesh] {mesh_start.NAMES[what]}: {'starts when OffGrid opens' if on else 'starts when you press Start'}")
        if what == "nomadnet":
            self._refresh_nomadnet()
        self._mesh_start_fill()

    # -- the NomadNet propagation node (nomadnet_svc)

    def _build_nomadnet_group(self, page):
        import nomadnet_svc as nn
        g = Adw.PreferencesGroup(
            title="Propagation node",
            description="NomadNet stores and forwards messages for stations that are away. Worth running "
                        "at a fixed station; on battery, run it only when you need it.")
        row = Adw.ActionRow(title="NomadNet", subtitle="checking…")
        b, self.nn_light = lit("")
        row.add_prefix(b)
        self.nn_btn = Gtk.Button(label="Start", valign=Gtk.Align.CENTER)
        self.nn_btn.add_css_class("pill")
        self.nn_btn.connect("clicked", lambda _b: self._toggle_nomadnet())
        row.add_suffix(self.nn_btn)
        g.add(row)
        self.nn_row = row
        self._nn_filling = True                    # (when it starts: Setup > Mesh's 'When OffGrid opens')
        self._nn_busy = False
        page.add(g)
        self.mesh_groups.append(g)
        self.nn_group = g
        self._refresh_nomadnet()

    def _refresh_nomadnet(self):
        import nomadnet_svc as nn

        def work():
            st = nn.state()
            GLib.idle_add(self._show_nomadnet, st, nn.mode(self.cfg, st))
        threading.Thread(target=work, daemon=True).start()
        return False

    def _show_nomadnet(self, st, mode):
        import nomadnet_svc as nn
        self._nn_state = (st, mode)                      # Systems' status rows read this
        if not hasattr(self, "nn_row"):
            return False
        self._nn_filling = True
        if not st["installed"]:
            self.nn_light.set_color("gray")
            self.nn_row.set_subtitle("not set up on this computer (no nomadnet.service)")
            self.nn_btn.set_visible(False)
        else:
            self.nn_light.set_color("green" if st["active"] else "gray")
            self.nn_row.set_subtitle("running" if st["active"] else "stopped")
            self.nn_btn.set_visible(True)
            self.nn_btn.set_label("Stop" if st["active"] else "Start")
            self.nn_btn.set_sensitive(not self._nn_busy)
            self._mesh_start_fill()
        self._nn_filling = False
        return False

    def _toggle_nomadnet(self):
        import nomadnet_svc as nn
        if self._nn_busy:
            return
        going = self.nn_btn.get_label() == "Start"
        self._nn_busy = True
        self.nn_btn.set_sensitive(False)
        self.nn_row.set_subtitle("starting…" if going else "stopping…")

        def work():
            ok, msg = nn.start() if going else nn.stop()
            GLib.idle_add(done, ok, msg)

        def done(ok, msg):
            self._nn_busy = False
            self._log(f"[mesh] {msg}")
            self.toast(msg[0].upper() + msg[1:])
            self._refresh_nomadnet()
            self.refresh_network_status()
            return False
        threading.Thread(target=work, daemon=True).start()

    def _toggle_meshchatx(self):
        if self._mcx_busy:
            return
        if self._meshchatx_running():
            self.stop_meshchatx_only()
        else:
            self.start_meshchatx_only()

    def start_meshchatx_only(self):
        self._log("[ui] starting MeshChatX only (rigctld/modem73 not touched)")
        self._mcx_busy = "starting"
        self._update_meshchatx_button()

        def work():
            ok = self.stack.start_meshchatx()
            # "running" isn't "ready": wait until its web page actually answers
            deadline = time.time() + 90
            while ok and time.time() < deadline and not self._quitting:
                if self._meshchatx_answers():
                    break
                if not self._meshchatx_running():
                    ok = False
                    break
                time.sleep(1)
            else:
                ok = ok and self._meshchatx_answers()
            GLib.idle_add(self._meshchatx_started, ok)
        threading.Thread(target=work, daemon=True).start()

    def _meshchatx_started(self, ok):
        self._mcx_busy = None
        self._update_meshchatx_button()
        if ok:
            self._log("[ui] MeshChatX is up")
            self.toast("MeshChatX is up")
        elif self._meshchatx_running():
            self._log("[ui] MeshChatX is running but its page isn't answering yet")
            self.toast("MeshChatX started, page not answering yet -- see Log")
        else:
            self._log("[ui] MeshChatX failed to start -- check the log above")
            self.toast("MeshChatX didn't start -- see Log")
        return False

    def stop_meshchatx_only(self):
        self._mcx_busy = "stopping"
        self._update_meshchatx_button()

        def work():
            self.stack.stop_meshchatx()
            if self._meshchatx_answers():
                self._stop_other_meshchatx()
            GLib.idle_add(self._meshchatx_stopped)
        threading.Thread(target=work, daemon=True).start()

    def _meshchatx_stopped(self):
        self._mcx_busy = None
        self._update_meshchatx_button()
        self._log("[ui] MeshChatX stopped (rigctld/modem73 not touched)")
        self.toast("MeshChatX stopped")
        return False

    # ------------------------------------------------------ modem73 control

    def _connect_modem_client(self):
        self._modem_connect_stop.clear()
        threading.Thread(target=self._modem_connect_worker, daemon=True).start()

    def _modem_connect_worker(self):
        m73 = self.cfg["modem73"]
        client = ModemControlClient(
            m73["control_host"], m73["control_port"],
            on_event=lambda frame: self.event_q.put(("rx_frame", frame)),
            on_disconnect=lambda: self.event_q.put(("disconnect", None)),
        )
        for _ in range(30):
            if self._modem_connect_stop.is_set():
                return
            if client.connect():
                self.modem_client = client
                self.event_q.put(("connected", None))
                return
            time.sleep(1.0)
        self.event_q.put(("connect_failed", None))

    def _start_rnsd_worker(self):
        """OffGrid opening: what Setup > Mesh says starts now (mesh_start) -- never with the computer."""
        import mesh_start
        try:
            line = mesh_start.migrate(self.cfg)
            if line:
                self.event_q.put(("log", line))
                GLib.idle_add(lambda: (cfgmod.save_config(self.cfg, changed=["nomadnet"]), False)[1])
        except Exception as e:          # noqa: BLE001 -- never stops the app starting
            self.event_q.put(("log", f"[mesh] propagation node: {e}"))
        if not mesh_start.rnsd_on_open(self.cfg):
            self.event_q.put(("log", "[mesh] Reticulum not started -- set to start when you press Start "
                                     "(Setup > Mesh)"))
            return
        ok = self.stack.start_rnsd()
        self.event_q.put(("log", "[ui] rnsd started" if ok else "[ui] rnsd FAILED to start -- check the log above"))
        try:
            import nomadnet_svc
            line = nomadnet_svc.on_app_start(self.cfg, rnsd_ok=ok)
            if line:
                self.event_q.put(("log", line))
                GLib.idle_add(self._refresh_nomadnet)
        except Exception as e:          # noqa: BLE001 -- never stops the app starting
            self.event_q.put(("log", f"[mesh] propagation node: {e}"))
        if ok and mesh_start.wants(self.cfg, "meshchatx") and not self._meshchatx_running():
            self.event_q.put(("log", "[mesh] MeshChatX starts when OffGrid opens"))
            GLib.idle_add(lambda: (self.start_meshchatx_only(), False)[1])

    # ------------------------------------------------------ network status

    def refresh_network_status(self):
        threading.Thread(target=self._network_status_worker, daemon=True).start()

    def _poll_network_once(self):
        self.refresh_network_status()
        return False

    def _poll_network_status(self):
        if self._quitting:
            return False
        if self.net_auto_row.get_active():
            self.refresh_network_status()
        return True

    def _network_status_worker(self):
        rnstatus_bin = self.stack._venv_bin("rnstatus")
        try:
            result = subprocess.run([rnstatus_bin], capture_output=True, text=True, timeout=8)
            text = (result.stdout or result.stderr or "(no output)").strip()
        except FileNotFoundError:
            text = f"(rnstatus not found at {rnstatus_bin})"
        except subprocess.TimeoutExpired:
            text = "(rnstatus timed out after 8s)"
        except OSError as e:
            text = f"(rnstatus failed: {e})"
        self.event_q.put(("network_status", {
            "text": text,
            "rnsd_alive": _check_proc_alive("rnsd"),
            "nomadnet_alive": _check_systemd_user_active("nomadnet.service"),
        }))

    def _handle_network_status(self, data):
        def color(v):
            return "green" if v is True else ("red" if v is False else "gray")
        self.rnsd_light.set_color(color(data["rnsd_alive"]))
        if hasattr(self, "rnsd_btn") and not getattr(self, "_rnsd_busy", False):
            self.rnsd_btn.set_label("Stop" if data["rnsd_alive"] else "Start")
        self.lights["rnsd"].set_color(color(data["rnsd_alive"]))
        self.nomadnet_light.set_color(color(data["nomadnet_alive"]))
        if hasattr(self, "nn_row") and not self._nn_busy:
            self._refresh_nomadnet()
        self.net_status_text.get_buffer().set_text(data["text"])
