"""
TNCs window (Systems > Radios and TNCs > TNCs): add a TNC from a preset, find it over
Bluetooth or USB, pair, test, and pick the one in use.
"""

import re
import shutil
import threading

from gi.repository import Adw, Gdk, GLib, Gtk

import config as cfgmod
import radio_devices as rd
import tnc

BAUDS = [1200, 4800, 9600, 19200, 38400, 57600, 115200]


DW_PTTS = [("cm108", "CM108 (the sound card's GPIO3)"), ("vox", "VOX (the radio keys on the audio)")]


class TncWindow:
    def __init__(self, w):
        self.w = w
        self.bt = []                     # [(MAC, name)] from the last scan
        self.ports = rd.serial_ports()
        self.cards = rd.sound_cards()
        self.forms = {}
        self.win = Adw.Window(transient_for=w.win, modal=True, title="TNCs", default_width=600,
                              default_height=780)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self.scroller = Gtk.ScrolledWindow(vexpand=True)
        tv.set_content(self.scroller)
        self.win.set_content(tv)
        self.build()
        self.win.present()

    # ------------------------------------------------------------ layout

    def build(self):
        page = Adw.PreferencesPage()
        t = tnc.profiles(self.w.cfg)
        # what the TNC is for, right here: the same OFF | APRS | MESH as the Radio page
        if hasattr(self.w, "_vhf_selector"):
            g = Adw.PreferencesGroup(title="Use the TNC for",
                                     description="APRS = APRS chat and positions; MESH = Reticulum. One at a time.")
            n = len(getattr(self.w, "vhf_selectors", []))
            g.add(self.w._vhf_selector())
            mine = self.w.vhf_selectors[n] if len(self.w.vhf_selectors) > n else None
            if mine is not None:
                self.win.connect("close-request", lambda *_a: (mine in self.w.vhf_selectors
                                                               and self.w.vhf_selectors.remove(mine), False)[1])
            if hasattr(self.w, "_vhf_mesh_row"):          # on MESH: MeshChatX right where MESH is chosen
                mrow = self.w._vhf_mesh_row()
                g.add(mrow)
                self.win.connect("close-request", lambda *_a: (mrow in self.w.vhf_mesh_rows
                                                               and self.w.vhf_mesh_rows.remove(mrow), False)[1])
            if hasattr(self.w, "_vhf_radio_row"):         # a UV-PRO: its line here too
                rrow = self.w._vhf_radio_row()
                g.add(rrow)
                self.win.connect("close-request", lambda *_a: (rrow in self.w.vhf_radio_rows
                                                               and self.w.vhf_radio_rows.remove(rrow), False)[1])
                self.w._update_vhf_radio()
            self.w._update_vhf()
            page.add(g)
            page.add(self._presets())
            ch = self._uvpro_channels()
            if ch is not None:
                page.add(ch)
        g = Adw.PreferencesGroup(
            title="TNCs",
            description="One TNC at a time feeds Reticulum (and APRS chat). Changes apply the next time "
                        "you Connect.")
        self.forms = {}
        for name, p in t.items():
            g.add(self._row(name, p))
        page.add(g)

        g = Adw.PreferencesGroup(
            title="Set up a Bluetooth TNC",
            description="Turn the TNC on (pairing mode if it has one) and keep it close. OffGrid finds it, "
                        "pairs, finds its channel, connects and offers a Test."
                        + ("" if tnc.DIRECT else " (It also sets up the one password rule rfcomm bind needs.)"))
        sb = Gtk.Button(label="Set up…", halign=Gtk.Align.START)
        sb.add_css_class("suggested-action")
        sb.add_css_class("pill")
        sb.connect("clicked", lambda _b: self.set_up())
        g.add(sb)
        page.add(g)

        g = Adw.PreferencesGroup(
            title="Set up a sound-card TNC",
            description="A Digirig Lite (or AIOC, or another CM108 sound card) and a radio with no KISS TNC of "
                        "its own: OffGrid runs Direwolf as the TNC. Plug the sound card in first.")
        sc = Gtk.Button(label="Set up…", halign=Gtk.Align.START)
        sc.add_css_class("pill")
        sc.connect("clicked", lambda _b: self.set_up_soundcard())
        g.add(sc)
        page.add(g)

        g = Adw.PreferencesGroup(title="Add a TNC by hand")
        self.add_kind = Adw.ComboRow(title="Type", model=Gtk.StringList.new([lb for _p, lb, _b in tnc.PRESETS]))
        g.add(self.add_kind)
        self.add_name = Adw.EntryRow(title="Name (e.g. TNC4)", show_apply_button=True)
        self.add_name.connect("apply", lambda _r: self.add())
        g.add(self.add_name)
        page.add(g)

        g = Adw.PreferencesGroup(
            title="Reticulum",
            description="Reticulum follows whichever TNC is in use when the KISSInterface port in "
                        f"~/.reticulum/config is {tnc.LINK}.")
        old = tnc.reticulum_rfcomm_ports() if tnc.DIRECT else []
        if old:
            r = Adw.ActionRow(title="Reticulum still points at " + ", ".join(sorted(set(old))),
                              subtitle="Bluetooth TNCs connect directly now, so those ports no longer exist and the "
                                       "mesh can't reach the TNC. Fix points them at OffGrid's link (a copy of the "
                                       "old file is kept as config.before-offgrid); restart Reticulum after.")
            r.set_subtitle_lines(0)
            r.add_css_class("warning")
            fx = Gtk.Button(label="Fix", valign=Gtk.Align.CENTER)
            fx.add_css_class("suggested-action")
            fx.connect("clicked", lambda _b: self._fix_rns())
            r.add_suffix(fx)
            g.add(r)
        page.add(g)
        self.scroller.set_child(page)


    def _uvpro_channels(self):
        """A UV-PRO in the list: its channel groups (Systems > Features can hide this)."""
        import features
        import uvpro_gtk
        mac = uvpro_gtk.uvpro_mac(self.w.cfg)
        if not mac or not features.on(self.w.cfg, "uvpro_channels"):
            return None
        g = Adw.PreferencesGroup(title="UV-PRO channels",
                                 description="See and edit the radio's six channel groups, import a CSV into a "
                                             "group, export one. Nothing is written until you say; every group is "
                                             "backed up first. VHF has to be OFF while the editor has the radio.")
        r = Adw.ActionRow(title="Channel groups", subtitle=mac, activatable=True)
        b = Gtk.Button(label="Open…", valign=Gtk.Align.CENTER)
        def open_it(*_a):                               # tags may change there: redraw this window after
            uvpro_gtk.ChannelsWindow(self.w, mac, parent=self.win, on_close=lambda: GLib.idle_add(self._tag_notes))
        b.connect("clicked", open_it)
        r.add_suffix(b)
        r.connect("activated", open_it)
        g.add(r)
        return g

    def _presets(self):
        """The radio's frequency for APRS and for MESH, typed by hand. TUNE (a UV-PRO) puts the
        VFO on the one for what VHF is doing; other TNCs show it as the reminder."""
        cfg = self.w.cfg
        import uvpro_channels
        g = Adw.PreferencesGroup(title="Frequencies",
                                 description="Where the radio should be for each. A UV-PRO: TUNE on the VHF "
                                             "screen sets it, VFO only -- your memories are never changed -- "
                                             "unless a channel is tagged for it in UV-PRO channels.")
        self._freq_rows = {}
        rows = (("APRS", lambda: (cfg.get("aprs") or {}).get("freq_mhz") or 144.39, self._set_aprs_mhz),
                ("MESH", lambda: (cfg.get("vhf") or {}).get("mesh_mhz") or "", self._set_mesh_mhz))
        for what, get, put in rows:
            r = Adw.EntryRow(title=f"{what} frequency (MHz)", show_apply_button=True)
            v = get()
            r.set_text(f"{float(v):.4f}".rstrip("0").rstrip(".") if v else "")
            r.connect("apply", lambda row, put=put, what=what: put(row, what))
            g.add(r)
            self._freq_rows[what] = r
        self._freq_g = g
        self._tag_notes()
        return g

    def _tag_notes(self):
        """Under APRS / MESH: a note when a UV-PRO channel is tagged for it (it wins over the
        number, for a UV-PRO). Redrawn when the channel editor closes."""
        import uvpro_channels
        g = getattr(self, "_freq_g", None)
        if g is None:
            return False
        for n in getattr(self, "_freq_notes", []):
            g.remove(n)
        self._freq_notes = []
        for what in uvpro_channels.TAGS:
            t = uvpro_channels.tag_of(self.w.cfg, what)
            r = getattr(self, "_freq_rows", {}).get(what)
            if r is not None:
                r.set_title(f"{what} frequency (MHz)" + (f"  ·  UV-PRO: overridden by tagged channel "
                                                          f"{t['group'] + 1:02d}-{t['slot'] + 1}" if t else ""))
            if not t:
                continue
            n = Adw.ActionRow(title=f"{what}: overridden by UV-PRO channel {t['group'] + 1:02d}-{t['slot'] + 1}",
                              subtitle=f"{t.get('name') or '(no name)'} · {t['rx_hz'] / 1e6:.4f} MHz is tagged "
                                       f"{what}. With the UV-PRO as the TNC, {what} starts on that channel and "
                                       "TUNE puts it there; the number above is for other TNCs. Change or clear "
                                       "the tag in UV-PRO channels.")
            n.set_subtitle_lines(0)
            ic = Gtk.Image.new_from_icon_name("emblem-important-symbolic")
            ic.add_css_class("accent")
            n.add_prefix(ic)
            g.add(n)
            self._freq_notes.append(n)
        return False

    @staticmethod
    def _mhz(text):
        try:
            v = round(float(text.strip()), 4)
        except ValueError:
            return None
        return v if 136 <= v <= 174 or 400 <= v <= 520 else None

    def _set_aprs_mhz(self, row, what):
        v = self._mhz(row.get_text())
        if v is None:
            self.w.alert("Not a VHF/UHF frequency", "Type it in MHz, like 144.390 (136-174 or 400-520).")
            return
        self.w.cfg.setdefault("aprs", {})["freq_mhz"] = v
        cfgmod.save_config(self.w.cfg, changed=["aprs"])
        self._preset_saved(what, v)

    def _set_mesh_mhz(self, row, what):
        text = row.get_text().strip()
        v = self._mhz(text) if text else None
        if text and v is None:
            self.w.alert("Not a VHF/UHF frequency", "Type it in MHz, like 145.090 (136-174 or 400-520).")
            return
        self.w.cfg.setdefault("vhf", {})["mesh_mhz"] = v
        cfgmod.save_config(self.w.cfg, changed=["vhf"])
        self._preset_saved(what, v)

    def _preset_saved(self, what, v):
        self.w._log(f"[vhf] {what} frequency: {v:.3f} MHz" if v else f"[vhf] {what} frequency cleared")
        self.w.toast(f"{what} {v:.3f} MHz" if v else f"{what} frequency cleared")
        if getattr(self.w, "vhf_display", None):
            self.w.vhf_display.render()

    def _row(self, name, p):
        using = name == tnc.active_name(self.w.cfg)
        ex = Adw.ExpanderRow(title=name, subtitle=f"{tnc.preset_label(p)} · {tnc.describe(p)}")
        if using:
            lb = Gtk.Label(label="In use", valign=Gtk.Align.CENTER)
            lb.add_css_class("accent")
            ex.add_suffix(lb)
        else:
            b = Gtk.Button(label="Use", valign=Gtk.Align.CENTER)
            b.connect("clicked", lambda _b: self.use(name))
            ex.add_suffix(b)
        f = {"kind": p.get("kind")}
        k = p.get("kind")
        if k in ("rfcomm", "ble"):
            opts = list(self.bt)
            cur = (p.get("mac") or "").upper()
            if cur and cur not in [m for m, _n in opts]:
                opts.insert(0, (cur, cur))
            if not opts:
                opts = [("", "Press Scan to look for Bluetooth devices")]
            f["bt_opts"] = opts
            f["bt"] = Adw.ComboRow(title="Bluetooth device", model=Gtk.StringList.new(
                [n if n == m else f"{n} ({m})" for m, n in opts]))
            f["bt"].set_selected(next((i for i, (m, _n) in enumerate(opts) if m == cur), 0))
            sc = Gtk.Button(label="Scan", valign=Gtk.Align.CENTER)
            sc.connect("clicked", lambda _b: self.scan(name))
            f["bt"].add_suffix(sc)
            ex.add_row(f["bt"])
            f["mac"] = Adw.EntryRow(title="…or type its address (00:11:22:33:44:55)")
            ex.add_row(f["mac"])
        if k == "rfcomm":
            f["channel"] = Adw.SpinRow.new_with_range(1, 30, 1)
            f["channel"].set_title("RFCOMM channel")
            f["channel"].set_value(int(p.get("channel") or 2))
            ex.add_row(f["channel"])
            f["device"] = Adw.EntryRow(title="Device (rfcomm0, rfcomm1…)")
            f["device"].set_text(p.get("device") or "rfcomm0")
            if tnc.direct(p):
                ex.add_row(Adw.ActionRow(title="Connects directly",
                                         subtitle="Straight over Bluetooth, as you -- no rfcomm bind, no system "
                                                  "rule, no password. It only has to be paired."))
            else:
                ex.add_row(f["device"])
        if k == "rfcomm" and tnc.needs_rule(p):
            sr = Adw.ActionRow(title="Sudoers line", subtitle=tnc.sudoers_line(p))
            sr.set_subtitle_selectable(True)
            sr.set_subtitle_lines(0)
            cp = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Copy")
            cp.add_css_class("flat")
            cp.connect("clicked", lambda _b: self._copy(tnc.sudoers_line(p)))
            sr.add_suffix(cp)
            ex.add_row(sr)
        if k == "serial":
            cur = p.get("path") or ""
            opts = list(self.ports)
            if cur and cur not in [x for x, _n in opts]:
                opts.insert(0, (cur, f"{rd.friendly_port(cur)} · not plugged in"))
            if not opts:
                opts = [("", "Nothing plugged in")]
            f["port_opts"] = opts
            f["port"] = Adw.ComboRow(title="Port", model=Gtk.StringList.new([n for _x, n in opts]))
            f["port"].set_selected(next((i for i, (x, _n) in enumerate(opts) if x == cur), 0))
            ex.add_row(f["port"])
            f["path"] = Adw.EntryRow(title="…or type a path (e.g. /dev/ttyACM0)")
            ex.add_row(f["path"])
            f["baud"] = Adw.ComboRow(title="Speed", model=Gtk.StringList.new([str(b) for b in BAUDS]))
            b = int(p.get("baud") or 9600)
            f["baud"].set_selected(BAUDS.index(b) if b in BAUDS else BAUDS.index(9600))
            ex.add_row(f["baud"])
        if p.get("direwolf") is not None:
            dw = p["direwolf"]
            cur = dw.get("card") or ""
            now, _why = tnc.tnc_card(p, self.w.cfg, self.cards)
            cur = now or cur                          # the Lite under today's name, if it was renamed
            taken = tnc.radio_cards(self.w.cfg, self.cards)
            opts = [(c, f"{n} ({c.split('CARD=')[-1].split(',')[0]})" + (" · a radio's" if c in taken else ""))
                    for c, n in self.cards]
            if cur and cur not in [c for c, _n in opts]:
                opts.insert(0, (cur, f"{dw.get('card_name') or cur} · not plugged in"))
            if cur in taken:
                warn = Adw.ActionRow(title="This is a radio's sound card", subtitle=f"{taken[cur]} -- pick the Lite's "
                                     "card below, then Save. It won't connect until you do.")
                warn.set_subtitle_lines(0)
                warn.add_css_class("error")
                ex.add_row(warn)
            if not opts:
                opts = [("", "No sound card plugged in")]
            f["card_opts"] = opts
            f["card"] = Adw.ComboRow(title="Sound card", model=Gtk.StringList.new([n for _c, n in opts]))
            f["card"].set_selected(next((i for i, (c, _n) in enumerate(opts) if c == cur), 0))
            ex.add_row(f["card"])
            f["dw_ptt"] = Adw.ComboRow(title="PTT", model=Gtk.StringList.new(
                [lb for _v, lb in DW_PTTS]))
            f["dw_ptt"].set_selected(1 if dw.get("ptt") == "vox" else 0)
            ex.add_row(f["dw_ptt"])
            f["tcp_port"] = Adw.SpinRow.new_with_range(1024, 65535, 1)
            f["tcp_port"].set_title("KISS port (Direwolf listens here)")
            f["tcp_port"].set_value(int(p.get("tcp_port") or 8001))
            ex.add_row(f["tcp_port"])
        elif k == "tcp":
            f["host"] = Adw.EntryRow(title="Host")
            f["host"].set_text(p.get("host") or "127.0.0.1")
            ex.add_row(f["host"])
            f["tcp_port"] = Adw.SpinRow.new_with_range(1, 65535, 1)
            f["tcp_port"].set_title("Port")
            f["tcp_port"].set_value(int(p.get("tcp_port") or 8001))
            ex.add_row(f["tcp_port"])

        f["aprs_call"] = Adw.EntryRow(title="APRS callsign with this TNC (blank = this station's)")
        f["aprs_call"].set_text(p.get("aprs_call") or "")
        ex.add_row(f["aprs_call"])
        note = tnc.NOTES.get(p.get("preset"))
        if note:
            nr = Adw.ActionRow(title="On the radio", subtitle=note)
            nr.set_subtitle_lines(0)
            ex.add_row(nr)

        bar = Gtk.Box(spacing=8, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        tb = Gtk.Button(label="Test")
        tb.connect("clicked", lambda _b: self.test(name))
        bar.append(tb)
        pt = Gtk.Button(label="Test PTT")
        pt.set_tooltip_text("Send one short APRS packet so the radio keys up")
        pt.connect("clicked", lambda _b: self.test_ptt(name))
        bar.append(pt)
        if k == "rfcomm":
            pb = Gtk.Button(label="Pair")
            pb.connect("clicked", lambda _b: self.pair(name))
            bar.append(pb)
        if k in ("rfcomm", "ble") and p.get("mac"):
            fb = Gtk.Button(label="Forget")
            fb.set_tooltip_text("Remove it from this computer's Bluetooth (unpair)")
            fb.connect("clicked", lambda _b: self.forget(name))
            bar.append(fb)
        bar.append(Gtk.Box(hexpand=True))
        if not tnc.is_placeholder(p):
            rm = Gtk.Button(label="Remove")
            rm.add_css_class("destructive-action")
            rm.connect("clicked", lambda _b: self.remove(name))
            bar.append(rm)
        sv = Gtk.Button(label="Save")
        sv.add_css_class("suggested-action")
        sv.connect("clicked", lambda _b: self.save(name))
        bar.append(sv)
        ex.add_row(bar)
        self.forms[name] = f
        return ex

    # ------------------------------------------------------------ actions

    def _read(self, name):
        p = dict(tnc.profiles(self.w.cfg)[name])
        f = self.forms[name]
        if "bt" in f:
            typed = f["mac"].get_text().strip().upper()
            i = f["bt"].get_selected()
            p["mac"] = typed or (f["bt_opts"][i][0] if i < len(f["bt_opts"]) else p.get("mac", ""))
        if "channel" in f:
            p["channel"] = int(f["channel"].get_value())
            p["device"] = f["device"].get_text().strip()
        if "port" in f:
            typed = f["path"].get_text().strip()
            i = f["port"].get_selected()
            p["path"] = typed or (f["port_opts"][i][0] if i < len(f["port_opts"]) else p.get("path", ""))
            p["baud"] = BAUDS[min(f["baud"].get_selected(), len(BAUDS) - 1)]
        if "host" in f:
            p["host"] = f["host"].get_text().strip()
            p["tcp_port"] = int(f["tcp_port"].get_value())
        if "card" in f:
            i = f["card"].get_selected()
            dw = dict(p.get("direwolf") or {})
            if i < len(f["card_opts"]) and f["card_opts"][i][0]:
                dw["card"] = f["card_opts"][i][0]
                dw["card_name"] = dict(self.cards).get(dw["card"]) or dw.get("card_name") or dw["card"]
            dw["ptt"] = DW_PTTS[min(f["dw_ptt"].get_selected(), len(DW_PTTS) - 1)][0]
            p["direwolf"] = dw
            p["tcp_port"] = int(f["tcp_port"].get_value())
        if "aprs_call" in f:
            c = f["aprs_call"].get_text().strip().upper()
            if c:
                import aprs
                try:
                    c = aprs.norm_call(c)
                except aprs.Bad as e:
                    raise ValueError(f"APRS callsign: {e}")
                p["aprs_call"] = c
            else:
                p.pop("aprs_call", None)
        tnc.check(p)
        return p

    def save(self, name, quiet=False):
        try:
            p = self._read(name)
        except ValueError as e:
            self.w.alert("Not saved", str(e).capitalize())
            return False
        self.w.cfg["tncs"][name] = p
        cfgmod.save_config(self.w.cfg, changed=["tncs", "tnc_active"])
        if name == tnc.active_name(self.w.cfg):
            self.w.tnc_changed()
        if not quiet:
            self.w.toast(f"{name} saved")
            self.build()
        return True

    def use(self, name):
        def go():
            if self.w.anytone.is_bound():
                self.w.anytone.disconnect()
            self.w.cfg["tnc_active"] = name
            cfgmod.save_config(self.w.cfg, changed=["tnc_active"])
            self.w.tnc_changed()
            self.w.toast(f"Using {name} -- switch VHF to MESH or APRS (Radios page)")
            self.build()
        if self.w.anytone.is_bound():
            self.w.confirm(f"Use {name}?", f"{self.w.anytone.name} is connected now; it's let go first.", go,
                           yes="Use")
        else:
            go()

    def _fix_rns(self):
        try:
            n = tnc.fix_reticulum_ports()
        except OSError as e:
            self.w.alert("Not changed", str(e))
            return
        self.w._log(f"[tnc] Reticulum config: {n} KISS port(s) now {tnc.LINK}")
        self.w.toast("Reticulum now follows the TNC in use -- restart Reticulum (or turn the mesh off and on)")
        self.build()

    def remove(self, name):
        active = name == tnc.active_name(self.w.cfg)

        def go():
            if active and self.w.anytone.is_bound():
                self.w._aprs_wanted = False             # no reconnecting to a TNC that's gone
                if getattr(self.w, "aprs_link", None):
                    self.w._aprs_stop()
                self.w.anytone.disconnect()
            tnc.remove_profile(self.w.cfg, name)
            cfgmod.save_config(self.w.cfg, changed=["tncs", "tnc_active", "anytone"])
            self.w.anytone.reload()
            self.w._log(f"[tnc] removed {name}; using {tnc.active_name(self.w.cfg)}")
            self.build()
        rest = [n for n in tnc.profiles(self.w.cfg) if n != name]
        self.w.confirm(f"Remove {name}?", "Its settings are deleted from this station."
                       + (f" APRS and the mesh switch to {rest[0]}." if active and rest else
                          " It's the only TNC, so this station has none until you set one up." if active else ""),
                       go, yes="Remove", destructive=True)

    def add(self):
        name = " ".join(self.add_name.get_text().split())
        if not name:
            return
        t = tnc.profiles(self.w.cfg)
        if name in t:
            self.w.toast(f"There's already a {name}")
            return
        tnc.drop_placeholder(t)
        t[name] = tnc.new_profile(tnc.PRESETS[self.add_kind.get_selected()][0], existing=t)
        cfgmod.save_config(self.w.cfg, changed=["tncs", "tnc_active"])
        k = t[name]["kind"]
        self.w.toast(f"{name} added -- " + ("Scan for it, then Save" if k in ("rfcomm", "ble") else
                                            "pick its port, then Save" if k == "serial" else "check host and port"))
        self.build()

    def scan(self, name):
        self.w.toast("Looking for Bluetooth devices (8 s)… put the TNC in pairing mode if it has one")

        def work():
            found = tnc.scan(15)
            GLib.idle_add(self._scanned, found)
        threading.Thread(target=work, daemon=True).start()

    def _scanned(self, found):
        self.bt = found
        self.w.toast(f"Found {len(found)} Bluetooth device{'s' if len(found) != 1 else ''}" if found
                     else "No Bluetooth devices found -- is Bluetooth on and the TNC nearby?")
        self.build()

    def pair(self, name):
        try:
            p = self._read(name)
        except ValueError as e:
            self.w.alert("Can't pair", str(e).capitalize())
            return
        self.w.toast(f"Pairing with {p['mac']}… accept on the radio if it asks")

        def work():
            ok, msg = tnc.pair(p["mac"])
            GLib.idle_add(lambda: (self.w.toast(f"{name}: {msg}"), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def test_ptt(self, name):
        import aprs
        import emcon
        if name != tnc.active_name(self.w.cfg) or not self.w.anytone.is_bound():
            self.w.alert("Connect it first", f"Test PTT sends through the TNC in use. Use {name}, switch VHF to "
                                             "APRS or MESH (Radios page), then Test PTT.")
            return
        lvl = self.w._emcon
        if lvl >= 4:
            self.w.alert("Not at this EMCON", f"{emcon.label(lvl)}: nothing goes on the air.")
            return
        call = self.w.aprs_call()
        try:
            aprs.norm_call(call)
        except aprs.Bad:
            self.w.alert("No callsign", "Set the APRS callsign in Systems > APRS first.")
            return
        path = (self.w.cfg.get("aprs") or {}).get("path", "")

        def go():
            def work():
                if self.w.aprs_link and self.w.aprs_link.alive:
                    ok = self.w._aprs_tx(">OffGrid TX test")
                    msg = (f"sent {call}>{aprs.TOCALL}:>OffGrid TX test -- did the radio key up?" if ok
                           else "couldn't send through APRS")
                else:
                    ok, msg = tnc.test_ptt(self.w.anytone, call, path)
                GLib.idle_add(lambda: (self.w._log(f"[tnc] Test PTT {name}: {msg}"),
                                       self.w.alert(f"{name}: Test PTT", msg[0].upper() + msg[1:]), False)[2])
            threading.Thread(target=work, daemon=True).start()
        warn = f"\n\n{emcon.label(lvl)}: this goes on the air." if lvl >= 2 else ""
        self.w.confirm("Test PTT?", f"Sends one short APRS status packet as {call} (\">OffGrid TX test\"), "
                       f"about a second on the air. Watch the radio's TX light.\n\nThe radio should be on "
                       f"{self.w.aprs_freq():.3f} MHz (or a frequency where a test packet is fine).{warn}",
                       go, yes="Send", destructive=lvl >= 3)

    def forget(self, name):
        p = tnc.profiles(self.w.cfg)[name]
        mac = p.get("mac", "")

        def go():
            if name == tnc.active_name(self.w.cfg) and self.w.anytone.is_bound():
                self.w.anytone.disconnect()
            ok, msg = tnc.forget(mac)
            self.w.toast(f"{name}: {msg}")
        self.w.confirm(f"Forget {name}?", f"{mac} is removed from this computer's Bluetooth (unpaired). "
                       "The TNC stays in this list; Scan and Pair to use it again.", go, yes="Forget",
                       destructive=True)

    def test(self, name):
        if name != tnc.active_name(self.w.cfg):
            self.w.alert("Use it first", f"Test listens on the TNC in use. Tap Use on {name}, Connect on the "
                                         "Radios page (VHF), then Test.")
            return
        if not self.save(name, quiet=True):
            return
        t = self.w.anytone
        if not t.is_bound():
            self.w.alert("Connect it first", f"{name} isn't connected. Switch VHF to MESH or APRS on the Radios page, then Test.")
            return
        self.w.toast(f"Listening on {name} for 30 s…")

        def work():
            text = tnc.listen(t, 30)
            GLib.idle_add(lambda: (self.w.alert(f"{name}: test", text.capitalize()), False)[1])
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ Set up…

    def set_up(self):
        self.w.toast("Looking for Bluetooth TNCs (10 s)…")

        def work():
            found = []
            for mac, nm in tnc.scan(15):
                info = tnc.device_info(mac)
                pre = tnc.guess_preset(info.get("name") or nm, info.get("uuids") or [])
                if pre:
                    found.append((mac, info.get("name") or nm, pre, info))
            GLib.idle_add(self._pick, found)
        threading.Thread(target=work, daemon=True).start()

    def _pick(self, found):
        if not found:
            self.w.alert("No TNC found", "Nothing that looks like a TNC answered. Turn it on, put it in "
                         "pairing mode if it has one, keep it close, and make sure a phone isn't connected "
                         "to it. Then Set up again -- or add it by hand below.")
            return False
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        first, radios = None, []
        for mac, nm, pre, info in found:
            label = next(lb for p, lb, _b in tnc.PRESETS if p == pre)
            rb = Gtk.CheckButton()
            rb.set_child(Gtk.Label(label=f"{nm} -- {label}\n{mac}" + ("  (paired)" if info.get("paired") else "")
                                   + (f"\n{tnc.NOTES[pre]}" if pre in tnc.NOTES else ""),
                                   wrap=True, xalign=0, max_width_chars=56))
            if first:
                rb.set_group(first)
            else:
                first = rb
                rb.set_active(True)
            radios.append(rb)
            box.append(rb)
        box.append(Gtk.Label(label="Name for it", xalign=0, margin_top=6))
        name_e = Gtk.Entry()
        base = found[0][1].replace("Mobilinkd", "").strip() or "TNC"
        name_e.set_text(base)
        box.append(name_e)

        def picked(_b=None):
            i = next((k for k, r in enumerate(radios) if r.get_active()), 0)
            nm = found[i][1].replace("Mobilinkd", "").strip() or "TNC"
            if name_e.get_text().strip() in [f[1].replace("Mobilinkd", "").strip() or "TNC" for f in found]:
                name_e.set_text(nm)
        for r in radios:
            r.connect("toggled", picked)

        def go(rid):
            if rid != "go":
                return
            i = next((k for k, r in enumerate(radios) if r.get_active()), 0)
            mac, _nm, pre, info = found[i]
            name = " ".join(name_e.get_text().split()) or "TNC"
            self._set_up_go(mac, name, pre, info)
        self.w.ask("Set up which TNC?", "Found nearby:", go,
                   [("cancel", "Cancel", None), ("go", "Set up", "suggested")], default="go", extra=box)
        return False

    def _set_up_go(self, mac, name, pre, info):
        t = tnc.profiles(self.w.cfg)
        same = next((n for n, p in t.items() if (p.get("mac") or "").upper() == mac), None)
        if same:
            name = same                               # set the existing one up again
        elif name in t:
            k = 2
            while f"{name} {k}" in t:
                k += 1
            name = f"{name} {k}"
        tnc.drop_placeholder(t)
        p = dict(t[same]) if same else tnc.new_profile(pre, existing=t)
        p["mac"] = mac
        self.w.toast(f"Setting up {name}…")

        def work():
            if p["kind"] == "rfcomm":
                if not info.get("paired") or not info.get("bonded"):
                    GLib.idle_add(self.w.toast, f"Pairing with {name}… accept on the TNC if it asks")
                    ok, msg = tnc.pair_auto(mac)
                    if not ok:
                        GLib.idle_add(self.w.alert, f"Couldn't pair {name}", msg.capitalize())
                        return
                GLib.idle_add(self.w.toast, f"Finding {name}'s serial port…")
                ch = tnc.rfcomm_channel(mac, preset=pre)
                if ch:
                    p["channel"] = ch
                    GLib.idle_add(self.w._log, f"[tnc] {name}: serial port on channel {ch}")
            GLib.idle_add(self._set_up_saved, name, p)
        threading.Thread(target=work, daemon=True).start()

    def _set_up_saved(self, name, p):
        try:
            tnc.check(p)
        except ValueError as e:
            self.w.alert("Not set up", str(e).capitalize())
            return False
        self.w.cfg.setdefault("tncs", {})[name] = p
        cfgmod.save_config(self.w.cfg, changed=["tncs", "tnc_active"])
        self.build()
        if tnc.needs_rule(p) and not tnc.sudoers_ok(p):
            line = tnc.sudoers_line(p)
            lab = Gtk.Label(label=line, wrap=True, selectable=True, xalign=0, max_width_chars=50)
            lab.add_css_class("monospace")

            def go(rid):
                if rid != "go":
                    self.w.toast(f"{name} saved -- it can't connect until that rule is in place")
                    return

                def work():
                    ok, msg = tnc.install_sudoers(name, p)
                    GLib.idle_add(self._set_up_rule_done, name, ok, msg)
                threading.Thread(target=work, daemon=True).start()
            self.w.ask("One password, once", f"Connecting {name} needs one root command (rfcomm bind). "
                       f"OffGrid saves this rule as /etc/sudoers.d/{tnc.sudoers_name(name)} -- your system "
                       "asks for your password:", go,
                       [("cancel", "Not now", None), ("go", "Save the rule", "suggested")], default="go", extra=lab)
            return False
        self._set_up_connect(name)
        return False

    def _set_up_rule_done(self, name, ok, msg):
        if not ok:
            self.w.alert("Rule not saved", f"{msg}\n\nYou can add the line yourself: TNCs > {name} > Sudoers "
                                           "line (Copy), then sudo visudo -f /etc/sudoers.d/" + tnc.sudoers_name(name))
            return False
        self.w._log(f"[tnc] {msg}")
        self._set_up_connect(name)
        return False

    def _set_up_connect(self, name):
        t = self.w.anytone
        if t.is_bound() and t.name != name:
            t.disconnect()
        self.w.cfg["tnc_active"] = name
        cfgmod.save_config(self.w.cfg, changed=["tnc_active"])
        self.w.tnc_changed()
        self.w.toast(f"Connecting {name}…")

        def work():
            ok, msg = t.connect()
            GLib.idle_add(self._set_up_done, name, ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _set_up_done(self, name, ok, msg):
        self.w._log(f"[tnc] {name}: {msg}")
        self.w._refresh_anytone_light()
        self.build()
        if not ok:
            self.w.alert(f"{name} didn't connect", msg)
            return False
        self.w.confirm(f"{name} is connected", "Test it? It listens for 30 s. Put the radio on 144.390 (or "
                       "where packets are) and stop rnsd first, or rnsd gets them instead.",
                       lambda: self.test(name), yes="Test")
        return False

    # ------------------------------------------------------------ Set up a sound-card TNC

    def set_up_soundcard(self):
        self.cards = rd.sound_cards()
        if not self.cards:
            self.w.alert("No sound card found", "Plug the Digirig Lite (or other USB sound card) in, then Set up "
                                                "again.")
            return
        import radio_iface
        taken = tnc.radio_cards(self.w.cfg, self.cards)
        guess = tnc.guess_soundcard(self.cards, taken, radio_iface.card_serial) or next((c for c in self.cards if c[0] not in taken), None)
        if guess is None:
            self.w.alert("Only radio sound cards found", "Every sound card plugged in belongs to a radio:\n\n" +
                         "\n".join(f"{n} ({c}): {taken[c]}" for c, n in self.cards) +
                         "\n\nPlug the Digirig Lite in, then Set up again.")
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(Gtk.Label(label="Sound card", xalign=0))
        card = Gtk.DropDown(model=Gtk.StringList.new(
            [f"{n} ({radio_iface.card_id(c)})" + (f" -- {taken[c]}" if c in taken else "") for c, n in self.cards]))
        card.set_selected(self.cards.index(guess))
        box.append(card)
        if taken:
            box.append(Gtk.Label(label="Identical sound cards are told apart by what's with them: the one in a "
                                       "radio's Digirig Mobile has a serial port, the Lite doesn't.",
                                 xalign=0, wrap=True, max_width_chars=56, css_classes=["dim-label"]))
        box.append(Gtk.Label(label="PTT", xalign=0, margin_top=6))
        first, ptts = None, []
        for v, lb in DW_PTTS:
            rb = Gtk.CheckButton(label=lb)
            if first:
                rb.set_group(first)
            else:
                first = rb
                rb.set_active(True)
            ptts.append(rb)
            box.append(rb)
        box.append(Gtk.Label(label="Name for it", xalign=0, margin_top=6))
        name_e = Gtk.Entry()
        name_e.set_text("Digirig Lite" if re.search(r"digirig|c-media|cm1", guess[1], re.I) else guess[1])
        box.append(name_e)

        def go(rid):
            if rid != "go":
                return
            c = self.cards[min(card.get_selected(), len(self.cards) - 1)]
            if c[0] in taken:
                self.w.alert("That's a radio's sound card", f"{c[1]} ({radio_iface.card_id(c[0])}) is {taken[c[0]]}. "
                             "Direwolf on it would key that radio. Pick the Lite's card.")
                return
            ptt = DW_PTTS[next((i for i, r in enumerate(ptts) if r.get_active()), 0)][0]
            name = " ".join(name_e.get_text().split()) or "Digirig Lite"
            self._soundcard_go(name, c, ptt, radio_iface)
        self.w.ask("Set up a sound-card TNC", "OffGrid runs Direwolf on this sound card as a 1200 baud APRS "
                   "TNC.", go, [("cancel", "Cancel", None), ("go", "Set up", "suggested")], default="go", extra=box)

    def _soundcard_go(self, name, card, ptt, radio_iface):
        t = tnc.profiles(self.w.cfg)
        same = next((n for n, p in t.items() if (p.get("direwolf") or {}).get("card") == card[0]), None)
        if same:
            name = same
        elif name in t:
            k = 2
            while f"{name} {k}" in t:
                k += 1
            name = f"{name} {k}"
        p = dict(t[same]) if same else tnc.new_profile("digirig-lite", existing=t)
        p["direwolf"] = dict(p.get("direwolf") or {}, card=card[0], card_name=card[1], ptt=ptt)
        need = [] if shutil.which("direwolf") else ["direwolf"]
        hid = radio_iface.cm108_for_card(card[0]) if ptt == "cm108" else ""
        rule = ptt == "cm108" and bool(radio_iface.needs_setup())
        if ptt == "cm108" and not hid:
            self.w.alert("No CM108 PTT on that card", f"{card[1]} has no CM108 PTT this computer can find. Pick "
                                                       "VOX, or the Digirig Lite's own card.")
            return

        def saved():
            tnc.drop_placeholder(t)
            self.w.cfg.setdefault("tncs", {})[name] = p
            cfgmod.save_config(self.w.cfg, changed=["tncs", "tnc_active"])
            self.build()
            self._set_up_connect(name)

        if not need and not rule:
            saved()
            return
        what = " and ".join(x for x in ("install Direwolf" if need else "",
                                        "save the CM108 PTT rule and add you to the audio group (so you can "
                                        "key the sound card)" if rule else "")
                            if x)

        def go(rid):
            if rid != "go":
                return
            self.w.toast("Setting up… (your system asks for your password)")

            def work():
                if rule:
                    ok, msg = radio_iface.install(need)
                else:
                    import subprocess
                    try:
                        r = subprocess.run(["pkexec", "apt-get", "install", "-y", *need], capture_output=True,
                                           text=True, timeout=600)
                        ok, msg = r.returncode == 0, ("installed Direwolf" if r.returncode == 0 else
                                                      (r.stderr or "apt-get failed").strip().splitlines()[-1])
                    except (OSError, subprocess.TimeoutExpired) as e:
                        ok, msg = False, str(e)
                GLib.idle_add(done, ok, msg)
            threading.Thread(target=work, daemon=True).start()

        def done(ok, msg):
            self.w._log(f"[tnc] {name}: {msg}")
            if not ok:
                self.w.alert("Not set up", msg)
                return False
            if rule and not radio_iface.in_audio_group():
                tnc.drop_placeholder(t)
                self.w.cfg.setdefault("tncs", {})[name] = p
                cfgmod.save_config(self.w.cfg, changed=["tncs", "tnc_active"])
                self.build()
                self.w.alert(f"{name} is set up -- restart the computer", "You were just added to the audio group, "
                             "which only counts from your next login. Restart the computer (or log out and back "
                             "in), open OffGrid, and switch VHF to APRS.")
                return False
            saved()
            return False
        self.w.ask("One password, once", f"To set up {name}, OffGrid needs to {what}. Your system asks for your "
                   "password.", go, [("cancel", "Not now", None), ("go", "Set up", "suggested")], default="go")

    def _copy(self, text):
        Gdk.Display.get_default().get_clipboard().set(text)
        self.w.toast("Copied")
