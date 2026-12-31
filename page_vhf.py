"""
VHF: the TNC in use, the OFF | APRS | MESH switch, APRS chat, positions, the iGate.
Part of OffGridWindow (gtk_app.py); split out of it, unchanged.
"""

import callhint  # noqa: E402
from ui_common import *  # noqa: F401,F403


class VhfMixin:
    # -------------------------------------------------------------- the TNC

    def open_tncs(self):
        import tnc_gtk
        self._tncs = tnc_gtk.TncWindow(self)

    # -- VHF: OFF | APRS | MESH -- who has the TNC

    VHF_CHOICES = (("off", "OFF"), ("aprs", "APRS"), ("mesh", "MESH"))

    def _vhf_group(self):
        g = Adw.PreferencesGroup(
            title="VHF / UHF",
            description="Who has the TNC: APRS = APRS chat (Messages > VHF), MESH = Reticulum. One at a "
                        "time -- the radio has to be on that one's frequency. Reconnect if it says connected "
                        "but nothing comes through.")
        self.vhf_grp = g
        g.add(self._vhf_selector())
        r = Adw.ActionRow(title="TNC", subtitle="")
        r.set_subtitle_lines(0)
        self.vhf_row = r
        self.anytone_light = Light()
        r.add_prefix(self.anytone_light)
        self.anytone_status_label = Gtk.Label(label="not connected", visible=False)   # the subtitle says it
        r.add_suffix(self.anytone_status_label)
        g.add(r)
        bx = Gtk.Box(spacing=6, margin_top=6, homogeneous=True)
        for label, fn in (("APRS chat", lambda: self.open_aprs()), ("Reconnect", lambda: self.reconnect_anytone()),
                          ("TNCs", lambda: self.open_tncs())):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _b, fn=fn: fn())
            bx.append(b)
        g.add(bx)
        # on MESH: MeshChatX right here, no trip to Systems (Dec 16)
        self.vhf_mesh_box = self._vhf_mesh_row()
        g.add(self.vhf_mesh_box)
        g.add(self._vhf_radio_row())                 # a UV-PRO: frequency, battery, signal, GPS, power
        GLib.idle_add(lambda: (self._update_vhf(), False)[1])
        return g

    def _vhf_mesh_row(self):
        """Start/Stop MeshChatX, Open, Announce -- shown while the TNC is on MESH. Made for the
        VHF card and again for the TNCs window (where he switches to MESH, Dec 16)."""
        if not hasattr(self, "vhf_mesh_rows"):
            self.vhf_mesh_rows = []
        mb = Gtk.Box(spacing=6, margin_top=6, homogeneous=True, visible=False)
        start = Gtk.Button(label="Start MeshChatX")
        start.connect("clicked", lambda _b: self._toggle_meshchatx())
        mb.append(start)
        for label, fn in (("Open", lambda: self.open_meshchatx()), ("Announce", lambda: self.announce_meshchatx())):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _b, fn=fn: fn())
            mb.append(b)
        mb._start = start
        self.vhf_mesh_rows.append(mb)
        return mb

    def _vhf_selector(self):
        if not hasattr(self, "vhf_selectors"):
            self.vhf_selectors = []
        box = Gtk.Box(homogeneous=True, hexpand=True)
        box.add_css_class("linked")
        btns = {}
        for key, label in self.VHF_CHOICES:
            b = Gtk.Button(label=label)
            b.add_css_class("setup-btn")
            b.connect("clicked", lambda _b, k=key: self._vhf_clicked(k))
            box.append(b)
            btns[key] = b
        self.vhf_selectors.append(btns)
        return box

    def _vhf_state(self):
        if self.aprs_link and self.aprs_link.alive:
            return "aprs"
        if (getattr(self, "_uv_net", None) or {}).get("kept"):
            return "off"                     # the link's only for a net (TUNE with VHF off): not MESH
        if not self.anytone.is_bound():
            return "off"
        # a Bluetooth TNC is only bound when someone connected it; a USB or TCP one
        # is simply there, so MESH is what the switch was set to
        if self.anytone.kind in ("rfcomm", "ble"):
            return "mesh"
        return "mesh" if getattr(self, "_vhf_mode", "off") == "mesh" else "off"

    def _update_vhf(self):
        cur, busy = self._vhf_state(), self._vhf_busy
        for btns in getattr(self, "vhf_selectors", []):
            for key, label in self.VHF_CHOICES:
                b = btns[key]
                b.set_label("…" if busy == key else label)
                b.set_sensitive(not busy)
                (b.add_css_class if key == (busy or cur) else b.remove_css_class)("current")
        if hasattr(self, "vhf_row"):
            self.vhf_row.set_title(self.anytone.name)
            un = getattr(self, "_uv_net", None)
            if un and cur == "off":
                ht = self._uvpro_tnc()[0] if hasattr(self, "_uvpro_tnc") else "UV-PRO"
                self.vhf_row.set_subtitle(f"{ht} on {un['name']}" + (f" -- {un['back'].upper()} to go back"
                                                                       if un.get("back") else ""))
            else:
                self.vhf_row.set_subtitle(self.aprs_status_text())
        self._update_status_line()
        if hasattr(self, "aprs_panels"):
            self.aprs_panels.status.set_label(self.aprs_status_text())
            self.aprs_panels.on_btn.set_visible(cur != "aprs" and not busy)
        for mb in getattr(self, "vhf_mesh_rows", []):
            mb.set_visible(cur == "mesh" and not busy)
        if cur == "mesh":
            self._update_vhf_mcx()

    def _update_vhf_mcx(self):
        rows = getattr(self, "vhf_mesh_rows", [])
        if not rows:
            return
        b = getattr(self, "_mcx_busy", None)
        label = ("Starting…" if b == "starting" else "Stopping…" if b == "stopping" else
                 "Stop MeshChatX" if self._meshchatx_running() else "Start MeshChatX")
        for mb in rows:
            mb._start.set_label(label)
            mb._start.set_sensitive(not b)

    def aprs_call(self):
        """The TNC's own APRS callsign if it has one (a radio with its own
        APRS station, e.g. the Anytone as N0CALL-9), else Systems > APRS,
        else this station's callsign."""
        t = getattr(self, "anytone", None)
        tc = ((t.p if t else None) or {}).get("aprs_call")
        a = self.cfg.get("aprs") or {}
        return (tc or a.get("call") or self.cfg["mercury"].get("mycall") or "").upper()

    def igate_call(self):
        """Who this station is on APRS-IS: Systems > APRS, else this station's
        callsign -- never the TNC's own APRS call (that's the radio's station,
        e.g. the Anytone as N0CALL-9; one login per callsign on a server)."""
        a = self.cfg.get("aprs") or {}
        return (a.get("call") or self.cfg["mercury"].get("mycall") or "").upper()

    def aprs_freq(self):
        return float((self.cfg.get("aprs") or {}).get("freq_mhz") or 144.39)

    # presets: APRS (Systems > APRS, or the TNCs window) and MESH (the TNCs window), each typed
    # by hand. TUNE puts the radio's VFO on the one for what VHF is doing.

    def mesh_freq(self):
        v = (self.cfg.get("vhf") or {}).get("mesh_mhz")
        try:
            return float(v) if v else None
        except (TypeError, ValueError):
            return None

    def vhf_target_name(self):
        return "MESH" if getattr(self, "_vhf_mode", "off") == "mesh" else "APRS"

    def vhf_target_freq(self):
        tag = self.uvpro_tag(self.vhf_target_name())
        if tag:
            return tag["rx_hz"] / 1e6
        return self.mesh_freq() if self.vhf_target_name() == "MESH" else self.aprs_freq()

    def uvpro_tag(self, what):
        """The UV-PRO channel tagged for WHAT (APRS / MESH) in the channel editor -- when the
        TNC in use is a UV-PRO. {group, slot (0-based), name, rx_hz} or None."""
        import uvpro_channels
        if (getattr(self, "anytone", None) is None or (self.anytone.p or {}).get("preset") != "uvpro-bt"):
            return None
        return uvpro_channels.tag_of(self.cfg, what)

    def aprs_status_text(self):
        st = self._vhf_state()
        if st == "aprs":
            c = getattr(self, "aprs_stats", None) or {}
            heard = ""
            if c:
                heard = f"\n{c['rx']} heard · {c['tx']} sent" + (
                    f" · last heard {int(time.time() - c['last_rx'])} s ago" if c.get("last_rx") else "")
            warn = ""
            if (self.anytone.p or {}).get("preset") == "anytone":
                warn = ("\n⚠ The Anytone's own Bluetooth link drops APRS packets both ways -- for APRS chat, "
                        "use a TNC4 (it's fine as its own APRS radio)")
            return (f"APRS as {self.aprs_call()} · set the radio to {self.aprs_freq():.3f} MHz · "
                    f"{self.anytone.name}{heard}{warn}")
        if getattr(self, "_aprs_wanted", False):
            return f"APRS reconnecting to {self.anytone.name}… (it comes back by itself; VHF OFF to stop)"
        if st == "mesh":
            return f"{self.anytone.name} connected for Reticulum (MESH) -- APRS is off"
        if tncmod.is_placeholder(self.anytone.p):
            return "VHF is off, and no TNC is set up yet (Systems › Radios and TNCs)"
        return f"VHF off -- APRS on the switch uses {self.anytone.name} on {self.aprs_freq():.3f} MHz"

    def _vhf_clicked(self, target):
        if self._vhf_busy:
            return
        if target == "off" and (getattr(self, "_uv_net", None) or {}).get("kept"):
            self.uv_net_letgo()                  # OFF on a net's own link: let go of the radio
            return
        if target in ("aprs", "mesh") and tncmod.is_placeholder(self.anytone.p):
            self.ask("No TNC yet", "VHF needs a TNC: a Mobilinkd TNC4, a Kenwood TH-D74/D75, a BTECH UV-PRO or "
                     "other KISS radio. Set up… finds, pairs and tests it.",
                     lambda rid: rid == "go" and self.open_tncs(),
                     [("cancel", "Not now", None), ("go", "Set up a TNC…", "suggested")], default="go")
            self._update_vhf()
            return
        cur = self._vhf_state()
        if target == cur:
            if target == "aprs":
                self.open_aprs()
            return
        if target != "off" and not emcon.allows(self._emcon, "tnc"):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, "tnc"))
            return
        if target == "aprs":
            try:
                aprs.norm_call(self.aprs_call())
            except aprs.Bad:
                self.alert("No APRS callsign", f"Set it in Systems > APRS (like {callhint.ex(self.cfg, 2)}).")
                return
        self._vhf_busy = target
        self._update_vhf()
        self._aprs_wanted = target == "aprs"            # you chose: APRS comes back by itself after sleep / a drop
        if cur == "aprs":
            self._aprs_stop()
        t = self.anytone

        def work():
            if target == "off" and getattr(self, "_uv_keep_hold", False):
                self._uv_keep_hold = False              # off for a net: dual watch / scan stay off on the net
                self._uvpro_detach()
                ok, msg = t.disconnect()
            elif target == "off":
                self._uvpro_release()                   # dual watch / scan back before the link goes
                ok, msg = t.disconnect()
            elif t.is_bound():
                ok, msg = True, "already connected"
            else:
                ok, msg = self._vhf_connect(t)
            GLib.idle_add(self._vhf_after, target, ok, msg)
        threading.Thread(target=work, daemon=True).start()

    BRIEF_LETGO_S = 12            # a UV-PRO still letting go of a quick connection (a net tuned with VHF off)
    BT_BUSY = ("reset by peer", "refused", "busy", "host is down", "no route", "timed out", "in progress",
               "not answering")       # Dec 18: the first connect after OffGrid restarts, every time

    def _vhf_connect(self, t, sleep=time.sleep, clock=time.monotonic):
        """Connect the TNC. Right after a quick connection to the UV-PRO, wait for it to let go; a Bluetooth
        connection the radio turns away is tried twice more before it's 'not connected'."""
        at = getattr(self, "_uv_brief_at", None)
        if at is not None and t.kind == "rfcomm":
            left = self.BRIEF_LETGO_S - (clock() - at)
            if left > 0:
                self.event_q.put(("log", f"[vhf] waiting {left:.0f} s for the {t.name} to let go of the last connection"))
                sleep(left)
        ok, msg = t.connect()
        for wait in (4, 8, 8):
            if ok or t.kind != "rfcomm" or not any(b in str(msg).lower() for b in self.BT_BUSY):
                break
            self.event_q.put(("log", f"[vhf] {t.name} turned the connection away ({msg.split(' -- ')[0]}) "
                                     f"-- trying again in {wait} s"))
            sleep(wait)
            ok, msg = t.connect()
        return ok, msg

    def _vhf_after(self, target, ok, msg):
        self._vhf_busy = None
        prev = getattr(self, "_vhf_mode", "off")
        then, self._uv_after_off = getattr(self, "_uv_after_off", None), None
        if ok and target == "off" and then:
            GLib.idle_add(lambda: (then(), False)[1])       # the UV-PRO is free now: on to the net
        if ok and target in ("aprs", "mesh"):
            was_held = bool((getattr(self, "_uv_net", None) or {}).get("held"))
            self._uv_net = None                              # back on APRS / MESH
            self._aprs_paused = False
            ctl = getattr(self, "_uvpro_ctl", None)
            if was_held and ctl is not None and not getattr(self, "_uv_editing", False):
                # APRS <-> MESH while on a net, the same link: the bridge was still holding sending (Dec 17:
                # positions 'sent' that never went out). Off the net now -- let it go.
                try:
                    ctl.hold_tx(False)
                    self._log(f"[vhf] off the net: {target.upper()} sending again")
                except OSError:
                    pass
        if ok:
            self._vhf_mode = target
            if self.cfg.get("vhf_last") != target:
                self.cfg["vhf_last"] = target        # what Reconnect goes back to, also after a restart
                cfgmod.save_config(self.cfg, changed=["vhf_last"])
        self._log(f"[vhf] {target}: {msg}")
        self._refresh_anytone_light()
        if not ok:
            self.alert(f"{self.anytone.name}: not connected", msg)
            self._update_vhf()
            return False
        if target == "mesh":
            self._uvpro_attach()
        if target == "aprs":
            dev = self.anytone.device_path
            rn = getattr(self.lights.get("rnsd"), "_color", "gray") == "green" or \
                bool(self.stack.rnsd and self.stack.rnsd.is_running)
            if self.anytone.kind != "tcp" and rn and tncmod.rnsd_uses(dev):
                ours = bool(self.stack.rnsd and self.stack.rnsd.is_running)

                def picked(rid):
                    if rid == "release":
                        self._rnsd_release_tnc(dev)
                    elif rid == "stop":
                        for line in self.stack.stop_rnsd():
                            self._log(line)
                        self._rnsd_stopped_for_aprs = True
                        self._log("[vhf] rnsd stopped while APRS has the TNC")
                        self._aprs_open()
                    else:
                        self._update_vhf()
                choices = [("cancel", "Cancel", None)]
                if ours:
                    choices += [("stop", "Stop rnsd", None), ("release", "Let go of the TNC", "suggested")]
                else:
                    choices += [("stop", "Stop rnsd", "suggested")]
                self.ask("Reticulum has this TNC",
                         f"rnsd is set to use {dev} too, and two programs can't share it.\n\n"
                         + ("Let go of the TNC: Reticulum keeps running -- the internet and every other interface "
                            "stay up (a few seconds' restart) -- with only this TNC's interface off until you "
                            "switch away from APRS.\n\nStop rnsd: all of Reticulum pauses until then." if ours else
                            "This rnsd wasn't started by OffGrid, so it can't be told to let go of just the TNC. "
                            "Stop it while APRS has the TNC?"),
                         picked, choices, default="release" if ours else "stop")
                self._update_vhf()
                return False
            self._aprs_open()
        elif getattr(self, "_rnsd_released", False):
            self._rnsd_give_back(after=self._mesh_on if target == "mesh" else None)
        elif self._rnsd_stopped_for_aprs:
            self._rnsd_stopped_for_aprs = False
            after = self._mesh_on if target == "mesh" else None

            def work():
                self.stack.start_rnsd()
                if after:
                    after()
            threading.Thread(target=work, daemon=True).start()
            self._log("[vhf] rnsd started again")
        elif target == "mesh":
            threading.Thread(target=self._mesh_on, daemon=True).start()
        if prev == "mesh" and target != "mesh":
            self._mesh_settle()                     # whatever EMCON held goes back
        self._update_vhf()
        return False

    # -- MESH: MeshChatX for a 1200-baud radio channel, and EMCON (mesh_rf.py)

    def _mesh_api(self):
        """One MeshChatX API client, logged in with the saved password if it has a login."""
        import meshchatx_api
        pw = meshchatx_api.saved_password()
        a = getattr(self, "_mcx_api", None)
        if a is None or a.base != meshchatx_api.base_url(self.cfg["meshchatx"]) or a.password != pw:
            a = self._mcx_api = meshchatx_api.Api(self.cfg["meshchatx"], password=pw)
        return a

    def _mesh_try(self, work, what, again=True):
        """work(api) in a worker thread. MeshChatX has a login and no (or the wrong) password
        saved: ask for it once, save it, run work again."""
        import meshchatx_api

        def run():
            api = self._mesh_api()
            try:
                work(api)
            except meshchatx_api.NeedLogin as e:
                if e.wrong and api.password != meshchatx_api.saved_password():
                    self._mesh_try(work, what, again=False)      # a newer password came in meanwhile
                    return
                if again or e.wrong:                 # a mistyped password asks again (Not now stops it)
                    GLib.idle_add(self._mesh_ask_password, e, work, what)
                else:
                    GLib.idle_add(self._log, f"[mesh] {what}: {e}")
                    GLib.idle_add(self.toast, str(e))
            except meshchatx_api.ApiError as e:
                GLib.idle_add(self._log, f"[mesh] {what}: {e}")
                GLib.idle_add(self.toast, f"{what}: {e}")
        threading.Thread(target=run, daemon=True).start()

    def _mesh_ask_password(self, e, work, what):
        """One password box at a time; everything that needed the login waits for it and runs
        once it's saved."""
        import meshchatx_api
        waiting = self.__dict__.setdefault("_mcx_pw_waiting", [])
        if all(w is not work for w, _what in waiting):
            waiting.append((work, what))
        if getattr(self, "_mcx_pw_asking", False):
            return False
        self._mcx_pw_asking = True
        entry = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True, hexpand=True)
        body = ("MeshChatX didn't take the saved password. Type it again." if e.wrong else
                "MeshChatX has a login. Type its password once and OffGrid can announce, check its "
                "settings and hold announces at EMCON 2 for you.") + \
            ("\n\nKept in ~/.config/offgrid-comms/meshchatx.env, readable only by you, and used only to "
             "talk to MeshChatX on this computer.")

        def picked(rid):
            self._mcx_pw_asking = False
            todo, self._mcx_pw_waiting = list(self._mcx_pw_waiting), []
            pw = entry.get_text()
            if rid != "save" or not pw:
                self._log(f"[mesh] {', '.join(w for _f, w in todo)}: no MeshChatX password -- skipped")
                return
            try:
                meshchatx_api.save_password(pw)
            except OSError as err:
                self.alert("Password not saved", str(err))
                return
            self._log("[mesh] MeshChatX password saved")
            names = [w for _f, w in todo]
            if "EMCON hold" not in names and (getattr(self, "_vhf_mode", "off") == "mesh" or self.cfg.get("mesh_hold")):
                todo.insert(0, (self._mesh_settle_now, "EMCON hold"))   # a hold that waited for the password
            for fn, w in todo:
                self._mesh_try(fn, w, again=False)
        self.ask("MeshChatX password", body, picked,
                 [("cancel", "Not now", None), ("save", "Save", "suggested")], default="save", extra=entry)
        GLib.idle_add(lambda: (entry.grab_focus(), False)[1])
        return False

    def _mesh_on(self):
        """VHF just went to MESH (worker thread): MeshChatX up, EMCON's hold or one announce,
        then check its settings suit the radio."""
        if not self._meshchatx_running():
            GLib.idle_add(self._log, "[vhf] MESH: starting MeshChatX")
            self._mcx_busy = "starting"
            GLib.idle_add(self._update_vhf_mcx)
            self.stack.start_meshchatx()
            end = time.time() + 90
            while time.time() < end and not self._meshchatx_answers() and not getattr(self, "_quitting", False):
                time.sleep(1)
            self._mcx_busy = None
            GLib.idle_add(self._update_vhf_mcx)
            if hasattr(self, "_update_meshchatx_button"):
                GLib.idle_add(self._update_meshchatx_button)
        self._mesh_try(self._mesh_on_api, "MESH")

    def _mesh_on_api(self, api):
        import meshchatx_api
        import mesh_rf
        conf = None
        for _ in range(30):                        # its page answers a while before its API is ready
            try:
                conf = api.config()
                break
            except meshchatx_api.NeedLogin:
                raise
            except meshchatx_api.ApiError:
                time.sleep(1)
        if conf is None:
            GLib.idle_add(self._log, "[vhf] MESH: MeshChatX still starting after 30 s -- no announce, "
                                     "no settings check (Announce works once it's up)")
            return
        self._mesh_settle_now(api)
        if int(self._emcon or 1) == 1:
            api.announce()
            GLib.idle_add(self._log, "[vhf] MESH: announced once (EMCON 1)")
        tips = mesh_rf.advice(conf, mesh_rf.known_paths(self.stack._venv_bin("rnpath")))
        if tips:
            GLib.idle_add(self._mesh_advise, tips)

    def _mesh_advise(self, tips):
        fix = {}
        for _id, _text, kv in tips:
            fix.update(kv)
        body = "\n\n".join(t for _i, t, _kv in tips) + \
            "\n\nFix changes this in MeshChatX's own settings. (Systems has nothing to change by hand.)"

        def work(api):
            api.set_config(**fix)
            GLib.idle_add(self._log, f"[vhf] MeshChatX set for the radio: {fix}")
            GLib.idle_add(self.toast, "MeshChatX set for the radio")
        self.ask("MeshChatX on a radio channel", body,
                 lambda rid: rid == "fix" and self._mesh_try(work, "Fix"),
                 [("later", "Not now", None), ("fix", "Fix", "suggested")], default="fix")
        return False

    def _mesh_settle(self):
        """EMCON or VHF changed: hold or put back what goes out by itself (in a worker thread)."""
        self._mesh_try(self._mesh_settle_now, "EMCON hold")

    def _mesh_settle_now(self, api):
        """Hold or put back. A missing MeshChatX password goes up to _mesh_try (it asks);
        what could be done without it is done and saved first."""
        import meshchatx_api
        import mesh_rf
        import nomadnet_svc
        lock = self.__dict__.setdefault("_mesh_hold_lock", threading.Lock())
        with lock:                                  # one at a time: two at once lost what to put back
            want = mesh_rf.want_hold(self._emcon, getattr(self, "_vhf_mode", "off"))
            if not want and not self.cfg.get(mesh_rf.HOLD_KEY):
                return
            done, err = [], None
            try:
                done = (mesh_rf.hold if want else mesh_rf.release)(api, self.cfg, nomadnet_svc)
            except meshchatx_api.NeedLogin as e:
                err = e
            except Exception as e:                  # never let this stop the switch
                GLib.idle_add(self._log, f"[vhf] EMCON hold: {e}")
                return

        def saved():
            cfgmod.save_config(self.cfg, changed=[mesh_rf.HOLD_KEY])
            if done:
                self._log(f"[vhf] {emcon.label(self._emcon)}: " + ("held back" if want else "put back")
                          + f" {', '.join(done)}")
            return False
        GLib.idle_add(saved)
        if err is not None:
            raise err

    # -- Reticulum lets go of just the TNC while APRS has it

    def _rnsd_release_tnc(self, dev):
        try:
            n = tncmod.rnsd_release(dev)
        except OSError as e:
            self.alert("Reticulum didn't let go", f"Couldn't change ~/.reticulum/config: {e}")
            self._update_vhf()
            return
        self._rnsd_released = True
        self._log(f"[vhf] Reticulum: {n} KISS interface(s) on {dev} off while APRS has the TNC -- restarting rnsd")
        self.toast("Reticulum lets go of the TNC… (rnsd restarts, the rest stays up)")
        self._vhf_busy = "aprs"
        self._update_vhf()

        def work():
            self.stack.restart_rnsd()
            time.sleep(1.0)
            GLib.idle_add(self._rnsd_released_open)
        threading.Thread(target=work, daemon=True).start()

    def _rnsd_released_open(self):
        self._vhf_busy = None
        self._aprs_open()
        self._update_vhf()
        return False

    def _rnsd_give_back(self, restart=True, after=None):
        """APRS is done with the TNC: Reticulum's interface goes back on (and rnsd picks it up).
        after: run in the worker once rnsd (and MeshChatX with it) is back."""
        self._rnsd_released = False
        try:
            n = tncmod.rnsd_restore()
        except OSError as e:
            self._log(f"[vhf] Reticulum config not put back: {e}")
            n = 0
        if n:
            self._log("[vhf] Reticulum has the TNC again" + (" -- restarting rnsd" if restart else ""))
            if restart and self.stack.rnsd and self.stack.rnsd.is_running:
                def work():
                    if after and int(self._emcon or 1) >= 2:
                        try:
                            self._mesh_settle_now(self._mesh_api())    # before MeshChatX restarts and announces
                        except Exception as e:                       # no password yet: MESH asks after
                            GLib.idle_add(self._log, f"[vhf] EMCON hold before the restart: {e}")
                    done = self.stack.restart_rnsd()
                    if len(done) > 1:
                        GLib.idle_add(self._log, f"[vhf] restarted with it: {', '.join(done[1:])}")
                    if after:
                        after()
                threading.Thread(target=work, daemon=True).start()
                return
        if after:
            threading.Thread(target=after, daemon=True).start()

    # -- APRS chat

    def _aprs_open(self, retried=False):
        old, self.aprs_link = getattr(self, "aprs_link", None), None
        if old:
            old.close()                                 # never two of ours on one port
        try:
            self.aprs_link = tncmod.KissLink(self.anytone, lambda f: GLib.idle_add(self._aprs_frame, f),
                                             lambda why: GLib.idle_add(self._aprs_closed, why))
        except OSError as e:
            t = self.anytone
            others = [(pid, cmd) for pid, cmd in tncmod.port_holders(t.device_path) if pid != os.getpid()]
            if others:
                pid, cmd = others[0]
                self.alert("APRS didn't start", f"{t.device_path} is in use by another program: {cmd or pid} "
                           f"(pid {pid}). Close it -- or switch VHF to OFF and back -- then try again.")
                self._update_vhf()
                return
            if not retried and t.kind == "rfcomm":
                # usually a Bluetooth link left over from before the computer slept: start it fresh
                self._log(f"[aprs] couldn't open {t.device_path} ({e}) -- reconnecting the TNC")
                self.toast(f"Reconnecting {t.name}…")
                self._vhf_busy = "aprs"
                self._update_vhf()

                def work():
                    ok, msg = t.reconnect()
                    GLib.idle_add(self._aprs_reopened, ok, msg)
                threading.Thread(target=work, daemon=True).start()
                return
            self.alert("APRS didn't start", f"Couldn't open {t.device_path}: {e}")
            self._update_vhf()
            return
        self._aprs_sig = None
        self._aprs_up_at = time.time()
        self._aprs_pos_at = 0
        self._aprs_pos_note = ""
        GLib.timeout_add_seconds(1, self._aprs_tick)
        self._log(f"[aprs] on as {self.aprs_call()} through {self.anytone.summary()}")
        self._igate_check()
        if self._uvpro_start():
            self.toast("APRS on -- reading the radio's frequency")
        else:
            self.toast(f"APRS on -- set the radio to {self.aprs_freq():.3f} MHz")
        self._update_vhf()

    # -- a radio OffGrid can read and set: the BTECH UV-PRO (benshi.py)
    # On its command socket (tnc_rfcomm.py ctl=), whoever holds the KISS side, APRS or MESH.
    # The radio says when things change (notices); a check every UVPRO_POLL_S catches any
    # it missed. While OffGrid has it as a TNC, dual watch and scan are off (they make the
    # TNC miss packets) and go back as they were when VHF goes OFF -- remembered in
    # cfg["uvpro_watch"] so a crash can't leave the radio changed for good. Dec 16.

    UVPRO_POLL_S = 30
    UVPRO_BATT_S = 60
    WATCH_KEY = "uvpro_watch"
    BEFORE_KEY = "uvpro_before"      # what the UV-PRO was on before VHF moved it: put back at VHF OFF

    def _uvpro_start(self):
        return self._uvpro_attach()

    def _uvpro_attach(self):
        """VHF just took the TNC (APRS or MESH): if it's a UV-PRO, talk to the radio."""
        import benshi
        if (self.anytone.p or {}).get("preset") != "uvpro-bt":
            return False
        ctl = getattr(self, "_uvpro_ctl", None)
        if ctl is not None and ctl.alive and getattr(self, "uvpro", None) is not None:
            mode = self._vhf_state()
            if mode != getattr(self, "_uvpro_mode", None) and not (getattr(self, "_uv_net", None) or {}).get("held"):
                self._uvpro_mode = mode                 # APRS <-> MESH on the same link: onto the other's channel
                up = self.uvpro
                threading.Thread(target=lambda: self._uvpro_safe(self._uvpro_auto_channel, up), daemon=True).start()
            return True
        self.uvpro, self._rig_vhf, self._uvpro_ctl = None, None, None
        self.uvpro_state = {}
        up = benshi.UvPro(lambda d: None, on_event=self._uvpro_event)
        if os.path.exists(str(tncmod.CTL)):
            try:
                ctl = benshi.CtlLink(tncmod.CTL, up.feed, on_close=lambda: GLib.idle_add(self._uvpro_lost))
            except OSError as e:
                self._log(f"[vhf] {self.anytone.name}: no command link ({e})")
                return False
            up._send = ctl.send
            self._uvpro_ctl = ctl
            if (getattr(self, "_uv_net", None) or {}).get("held"):
                try:
                    ctl.hold_tx(True)                # a reconnect while on a net: still held
                except OSError:
                    pass
        elif getattr(self, "aprs_link", None) is not None:       # an older bridge: the APRS link carries them
            up._send = self.aprs_link.send
            self.aprs_link.on_gaia = up.feed
        else:
            return False
        self.uvpro = up
        self._uvpro_token = object()
        threading.Thread(target=self._uvpro_run, args=(up, self._uvpro_token), daemon=True).start()
        return True

    def _uvpro_alive(self, up, token):
        if getattr(self, "uvpro", None) is not up or getattr(self, "_uvpro_token", None) is not token:
            return False
        ctl = getattr(self, "_uvpro_ctl", None)
        return ctl.alive if ctl is not None else bool(getattr(self, "aprs_link", None) and self.aprs_link.alive)

    def _uvpro_run(self, up, token):
        import benshi
        name = self.anytone.name
        try:
            up.notify()
        except (TimeoutError, OSError):
            pass
        try:
            self._uvpro_hold_watch(up)
        except (benshi.Refused, TimeoutError, OSError) as e:
            self.event_q.put(("log", f"[vhf] {name}: dual watch / scan not changed: {e}"))
        try:
            self._uvpro_remember(up)
        except (benshi.Refused, TimeoutError, OSError) as e:
            self.event_q.put(("log", f"[vhf] {name}: where it was not noted ({e}) -- it stays where VHF puts it"))
        self._uvpro_mode = self._vhf_state()
        try:
            if not (getattr(self, "_uv_net", None) or {}).get("held"):     # on a net: it stays there
                self._uvpro_auto_channel(up)
        except (TimeoutError, OSError) as e:
            self.event_q.put(("log", f"[vhf] {name}: its tagged channel not checked: {e}"))
        first, batt_at = True, 0
        while self._uvpro_alive(up, token):
            try:
                self._uvpro_refresh(up)
                bs = up.bss()
                if bs:
                    self._uvpro_take_bss(bs)
                self._uvpro_loc_settle(up)
                if self.uvpro_state.get("gps"):           # its GPS, for a computer without one
                    pos = up.position()
                    if pos:
                        self.uvpro_state.update(pos=pos, pos_read=time.time())
                        GLib.idle_add(self._uvpro_gps_offer)
                if time.time() - batt_at >= self.UVPRO_BATT_S:
                    pct, volts = up.battery()
                    self.uvpro_state.update(batt_pct=pct, batt_v=volts)
                    batt_at = time.time()
                if first:
                    st = self.uvpro_state
                    hz = st.get("hz")
                    self.event_q.put(("log", f"[vhf] {name} reads {hz / 1e6:.3f} MHz" if hz else
                                      f"[vhf] {name} didn't say its frequency"))
            except (TimeoutError, OSError) as e:
                if first:
                    self.event_q.put(("log", f"[vhf] {name}: {e} -- the dial stays a reminder you confirm"))
            first = False
            self._uvpro_redraw()
            for _ in range(self.UVPRO_POLL_S * 2):
                if not self._uvpro_alive(up, token):
                    return
                time.sleep(0.5)

    def _uvpro_auto_channel(self, up):
        """VHF just started on a UV-PRO (reader thread): onto the channel tagged for what VHF is
        doing in UV-PRO channels, if it isn't there. No tag: nothing (TUNE and the VFO as before)."""
        import benshi
        what = "MESH" if self._vhf_state() == "mesh" else "APRS"
        tag = self.uvpro_tag(what)
        if not tag:
            # no channel tagged: the VFO onto the frequency in the Frequencies box (Dec 17)
            self._uv_restore = False
            mhz = self.mesh_freq() if what == "MESH" else self.aprs_freq()
            if not mhz:
                return
            hz, name = int(round(mhz * 1e6)), self.anytone.name
            se = up.settings_full()
            if se and se["channel_a"] == benshi.VFO_CH:
                ch = up.channel(benshi.VFO_CH)
                if ch and ch["rx_hz"] == hz and ch["tx_hz"] == hz:
                    self.event_q.put(("log", f"[vhf] {name} is on its VFO at {what} {mhz:.3f}"))
                    return
            try:
                up.tune_net(hz)
            except benshi.Refused as e:
                self.event_q.put(("log", f"[vhf] {name}: VFO not put on {what} {mhz:.3f}: {e}"))
                GLib.idle_add(lambda: (self.alert(f"{name}: not on {what}", str(e)[0].upper() + str(e)[1:] + "."),
                                       False)[1])
                return
            self.event_q.put(("log", f"[vhf] {name} put on its VFO: {what} {mhz:.3f}"))
            GLib.idle_add(lambda: (self.toast(f"{name} on {what} {mhz:.3f} (VFO)"), False)[1])
            return
        name = self.anytone.name
        where = f"{tag['group'] + 1:02d}-{tag['slot'] + 1}"
        self._uv_restore = False
        st, se = up.status(), up.settings_full()
        if st and se and st.get("group") == tag["group"] and se["channel_a"] == tag["slot"]:
            self.event_q.put(("log", f"[vhf] {name} is on its {what} channel {where}"))
            return
        try:
            up.select(tag["group"], tag["slot"], tag.get("rx_hz"))
        except benshi.Refused as e:
            self.event_q.put(("log", f"[vhf] {name}: not put on its {what} channel {where}: {e}"))
            GLib.idle_add(lambda: (self.alert(f"{name}: not on the {what} channel", str(e)[0].upper()
                                              + str(e)[1:] + "."), False)[1])
            return
        label = f"{tag.get('name') or what} {tag['rx_hz'] / 1e6:.3f}"
        self.event_q.put(("log", f"[vhf] {name} put on its {what} channel {where} ({label})"))
        GLib.idle_add(lambda: (self.toast(f"{name} on its {what} channel: {label}"), False)[1])

    def _uvpro_refresh(self, up):
        st = up.status()
        se = up.settings_full()
        ch = up.channel(se["channel_a"] if se else st["channel"]) if st else None
        s = self.uvpro_state
        if st:
            s.update(rssi=st.get("rssi"), rx=st.get("squelch_open"), tx=st.get("tx"), gps=st.get("gps_lock"))
        if se:
            s.update(dual=se["dual"], scan=se["scan"], ch_id=se["channel_a"])
        self._uvpro_take_channel(ch)

    def _uvpro_take_channel(self, ch):
        import benshi
        s = self.uvpro_state
        if not ch:
            return
        hz = ch["rx_hz"] or None
        s.update(hz=hz, ch_id=ch["id"], vfo=benshi.is_vfo(ch), ch_name=ch["name"], power=ch["power"])
        self._rig_vhf = (hz, time.time()) if hz else None

    def _uvpro_event(self, kind, body):
        """A change notice from the radio (reader thread)."""
        import benshi
        s = getattr(self, "uvpro_state", None)
        if s is None:
            return
        if kind == benshi.EV_STATUS:
            st = benshi.decode_status(b"\0" + body)
            if st:
                s.update(rssi=st.get("rssi"), rx=st.get("squelch_open"), tx=st.get("tx"), gps=st.get("gps_lock"))
        elif kind == benshi.EV_CHANNEL and len(body) >= benshi.RFCH_LEN:
            ch = benshi.decode_channel(body)
            if s.get("ch_id") in (None, ch["id"]):
                self._uvpro_take_channel(ch)
        elif kind == benshi.EV_BSS:
            bs = benshi.decode_bss(b"\0" + body)
            if bs:
                self._uvpro_take_bss(bs)
        elif kind == benshi.EV_SETTINGS:
            se = benshi.decode_settings(b"\0" + body)
            if se:
                moved = se["channel_a"] != s.get("ch_id")
                s.update(dual=se["dual"], scan=se["scan"], ch_id=se["channel_a"])
                if (se["dual"] or se["scan"]) and self.cfg.get(self.WATCH_KEY) \
                        and not getattr(self, "_uvpro_putting_back", False):
                    self.event_q.put(("log", f"[vhf] {self.anytone.name}: dual watch or scan was switched on at "
                                             "the radio -- the TNC may miss packets"))
                if moved:
                    up = getattr(self, "uvpro", None)
                    if up is not None:
                        threading.Thread(target=lambda: self._uvpro_safe(self._uvpro_refresh, up),
                                         daemon=True).start()
        else:
            return
        self._uvpro_redraw()

    def _uvpro_safe(self, fn, *a):
        try:
            fn(*a)
        except Exception:
            pass
        self._uvpro_redraw()

    def _uvpro_redraw(self):
        if getattr(self, "_uvpro_draw_due", False):
            return
        self._uvpro_draw_due = True

        def draw():
            self._uvpro_draw_due = False
            if getattr(self, "vhf_display", None):
                self.vhf_display.render()
            self._update_vhf_radio()
            return False
        GLib.timeout_add(300, draw)                   # notices come in bursts: one redraw per burst

    # -- the radio's own location sharing: shown, switchable, and off whenever the plan says
    # no automatic positions (EMCON 2+, or level / own status above 1 with Follow the plan).
    # What it was is kept in cfg["uvpro_loc_hold"] and put back exactly.

    LOC_HOLD_KEY, LOC_ON_KEY = "uvpro_loc_hold", "uvpro_loc_on"

    def _uvpro_take_bss(self, bs):
        import benshi
        s = self.uvpro_state
        s.update(loc_on=bs["on"], loc_every=bs["every_s"], loc_aprs=bs["aprs"], loc_call=bs["call"],
                 bss_raw=bs["raw"])
        if bs["on"]:                                     # remember how it's set when on, for turning it on
            want = {"flag": bs["flag"] or benshi.LOC_ON_DEFAULT[0], "every10": bs["raw"][3]}
            if self.cfg.get(self.LOC_ON_KEY) != want:
                self.cfg[self.LOC_ON_KEY] = want
                GLib.idle_add(lambda: (cfgmod.save_config(self.cfg, changed=[self.LOC_ON_KEY]), False)[1])

    def _uvpro_loc_quiet(self):
        """Why the radio's own location sharing must be off now, or None."""
        e, lv, me = self._plan_quiet()
        a = self.cfg.get("aprs") or {}
        if int(e or 1) >= 2:
            return f"EMCON {e}"
        if a.get("follow_plan", True) and ((lv or 1) > 1 or (me or 1) > 1):
            return "the plan (level or your status above 1)"
        return None

    def _uvpro_loc_settle(self, up):
        """Hold or put back the radio's location sharing to match the plan (worker thread).
        One at a time: an EMCON change and a status change together put it back twice (Dec 16)."""
        lock = self.__dict__.setdefault("_uvpro_loc_lock", threading.Lock())
        with lock:
            self._uvpro_loc_settle_now(up)

    def _uvpro_loc_settle_now(self, up):
        import benshi
        why = self._uvpro_loc_quiet()
        held = self.cfg.get(self.LOC_HOLD_KEY)
        s = self.uvpro_state
        raw = s.get("bss_raw")
        if raw is None:
            return
        try:
            if why and s.get("loc_on") and not held:
                self.cfg[self.LOC_HOLD_KEY] = raw[:4].hex()
                GLib.idle_add(lambda: (cfgmod.save_config(self.cfg, changed=[self.LOC_HOLD_KEY]), False)[1])
                self._uvpro_take_bss(up.set_bss(benshi.with_loc(raw, False)))
                self.event_q.put(("log", f"[vhf] {self.anytone.name}: its own location sharing off for {why}"))
            elif not why and held:
                old = bytes.fromhex(held)
                back = bytearray(raw)
                back[2] = (back[2] & 0xF0) | (old[2] & 0x0F)
                back[3] = old[3]
                self._uvpro_take_bss(up.set_bss(bytes(back)))
                self.cfg.pop(self.LOC_HOLD_KEY, None)
                GLib.idle_add(lambda: (cfgmod.save_config(self.cfg, changed=[self.LOC_HOLD_KEY]), False)[1])
                self.event_q.put(("log", f"[vhf] {self.anytone.name}: its own location sharing back on"))
        except (benshi.Refused, TimeoutError, OSError) as e:
            self.event_q.put(("log", f"[vhf] {self.anytone.name}: location sharing not changed: {e}"))
        self._uvpro_redraw()

    def _uvpro_settle_soon(self):
        """EMCON or the plan changed: settle the radio's location sharing now, not in 30 s."""
        up = getattr(self, "uvpro", None)
        if up is not None:
            threading.Thread(target=lambda: self._uvpro_safe(self._uvpro_loc_settle, up), daemon=True).start()

    def uvpro_loc_toggle(self):
        """LOC on the LCD / the radio line: the radio's own location sharing on or off."""
        import benshi
        up = getattr(self, "uvpro", None)
        s = getattr(self, "uvpro_state", None) or {}
        if up is None or s.get("bss_raw") is None:
            return
        name, turn_on = self.anytone.name, not s.get("loc_on")
        if turn_on:
            why = self._uvpro_loc_quiet()
            if why:
                self.alert("Location sharing stays off", f"The radio's own location sharing is held off by {why}. "
                           "It comes back by itself when the plan allows positions again.")
                return
            on = self.cfg.get(self.LOC_ON_KEY) or {}
            every = int(on.get("every10") or benshi.LOC_ON_DEFAULT[1]) * 10
            fmt = "APRS" if s.get("loc_aprs") else "BSS (the radio's own format, not APRS)"
            no_id = not s.get("loc_call")
            body = (f"The {name} sends its location every {every // 60} min by itself, in {fmt}."
                    + ("\n\nNo callsign is set in it, so on ham frequencies these would go out without your "
                       "station ID. Set APRS and your callsign in the radio's menu first, or leave it off."
                       if no_id else ""))
            self.ask("Turn on the radio's location sharing?", body,
                     lambda rid: rid == "on" and self._uvpro_loc_write(True),
                     [("cancel", "Leave it off", None), ("on", "Turn on", "destructive" if no_id else "suggested")],
                     default="cancel")
            return
        self._uvpro_loc_write(False)

    def _uvpro_loc_write(self, on):
        import benshi
        up, s, name = getattr(self, "uvpro", None), self.uvpro_state, self.anytone.name
        o = self.cfg.get(self.LOC_ON_KEY) or {}

        def work():
            try:
                raw = up.bss()["raw"]
                self._uvpro_take_bss(up.set_bss(benshi.with_loc(
                    raw, on, int(o.get("flag") or benshi.LOC_ON_DEFAULT[0]),
                    int(o.get("every10") or benshi.LOC_ON_DEFAULT[1]))))
                self.event_q.put(("log", f"[vhf] {name}: its own location sharing {'on' if on else 'off'}"))
            except (benshi.Refused, TimeoutError, OSError, TypeError) as e:
                GLib.idle_add(self.alert, f"{name}: location sharing not changed", str(e))
            self._uvpro_redraw()
        threading.Thread(target=work, daemon=True).start()

    # -- its GPS: for a computer with no GPS fix of its own, asked once (Systems > GPS has the switch)

    RADIO_GPS_FRESH_S = 300

    def uvpro_gps(self):
        """The radio's position if it's locked and the fix is fresh, else None."""
        s = getattr(self, "uvpro_state", None) or {}
        pos = s.get("pos")
        if getattr(self, "uvpro", None) is None or not s.get("gps") or not pos:
            return None
        if pos.get("age_s") is None or abs(pos["age_s"]) > self.RADIO_GPS_FRESH_S \
                or time.time() - s.get("pos_read", 0) > self.RADIO_GPS_FRESH_S:
            return None
        return pos

    def _uvpro_gps_offer(self):
        gc = self.cfg.setdefault("gps", {})
        own = getattr(self.systems, "gps", None) or {}
        if "radio_gps" in gc or own.get("fix", 0) >= 2 or own.get("source") or not self.uvpro_gps() \
                or getattr(self, "_gps_offer_open", False):      # asked once: the 30 s check found it again
            return False
        self._gps_offer_open = True                              # while you're away (Dec 16: four boxes)
        name = self.anytone.name

        def picked(rid):
            self._gps_offer_open = False
            gc["radio_gps"] = rid == "use"
            cfgmod.save_config(self.cfg, changed=["gps"])
            self._log(f"[gps] {'using' if gc['radio_gps'] else 'not using'} the {name}'s GPS when this computer "
                      "has no fix")
            if gc["radio_gps"] and hasattr(self.systems, "_refresh_gps_clock"):
                self.systems._gc_checked = 0
                self.systems._refresh_gps_clock()
        self.ask(f"Use the {name}'s GPS?",
                 f"This computer has no GPS fix, and the {name} has one. Use it for this station's position and "
                 "grid square (APRS, HF mail, the map) while it's connected? Your plan's rules about sharing "
                 "positions still apply. Change it any time in Systems > GPS.",
                 picked, [("no", "No", None), ("use", "Use it", "suggested")], default="use")
        return False

    def uvpro_power_step(self):
        """PWR on the LCD: L -> M -> H -> L."""
        cur = (getattr(self, "uvpro_state", None) or {}).get("power") or "L"
        self.uvpro_power({"L": "M", "M": "H", "H": "L"}[cur])

    def _uvpro_hold_watch(self, up):
        """Dual watch and scan off while OffGrid has the radio; what they were is kept."""
        se = up.settings_full()
        if not se or not (se["dual"] or se["scan"]):
            return
        if not self.cfg.get(self.WATCH_KEY):
            self.cfg[self.WATCH_KEY] = {"dual": se["dual"], "scan": se["scan"]}
            GLib.idle_add(lambda: (cfgmod.save_config(self.cfg, changed=[self.WATCH_KEY]), False)[1])
        up.set_watch(0, 0)
        self.event_q.put(("log", f"[vhf] {self.anytone.name}: dual watch / scan off while OffGrid has it "
                                 "(back as they were when VHF goes OFF)"))

    def _uvpro_remember(self, up):
        """VHF just took the UV-PRO (reader thread): note what it's on -- group, memory channel or
        VFO, the VFO's frequency -- once, so VHF OFF can put it back. Kept in the config like dual
        watch, so a crash or a dropped link doesn't lose it."""
        if self.cfg.get(self.BEFORE_KEY):
            return
        was = up.where()
        if not was:
            return
        self.cfg[self.BEFORE_KEY] = was
        GLib.idle_add(lambda: (cfgmod.save_config(self.cfg, changed=[self.BEFORE_KEY]), False)[1])

    def _uvpro_put_back(self, up):
        """VHF going OFF: the radio back on what it was on before VHF (memory mode or its VFO)."""
        import benshi
        was = self.cfg.get(self.BEFORE_KEY)
        if up is None or not was:
            return
        name = self.anytone.name
        try:
            where = up.put_back(was)
            self.cfg.pop(self.BEFORE_KEY, None)
            GLib.idle_add(lambda: (cfgmod.save_config(self.cfg, changed=[self.BEFORE_KEY]), False)[1])
            self.event_q.put(("log", f"[vhf] {name} put back on {where}, as it was before VHF"))
        except (benshi.Refused, TimeoutError, OSError) as e:
            self.event_q.put(("log", f"[vhf] {name}: not put back where it was ({e}) -- OffGrid tries again next "
                                     "time VHF goes off"))

    def _uvpro_release(self, put_back=True):
        """VHF going OFF (worker thread, before the link closes): the channel it was on, dual watch / scan back.
        put_back False: letting go after a net -- the radio stays on the net."""
        import benshi
        up, saved = getattr(self, "uvpro", None), self.cfg.get(self.WATCH_KEY)
        if put_back:
            self._uvpro_put_back(up)
        if up is not None and saved:
            self._uvpro_putting_back = True               # its own put-back isn't "switched on at the radio"
            try:
                up.set_watch(int(saved.get("dual", 0)), int(saved.get("scan", 0)))
                self.cfg.pop(self.WATCH_KEY, None)
                GLib.idle_add(lambda: (cfgmod.save_config(self.cfg, changed=[self.WATCH_KEY]), False)[1])
                self.event_q.put(("log", f"[vhf] {self.anytone.name}: dual watch / scan put back"))
            except (benshi.Refused, TimeoutError, OSError) as e:
                self.event_q.put(("log", f"[vhf] {self.anytone.name}: dual watch / scan not put back ({e}) "
                                         "-- OffGrid tries again next time it has the radio"))
            finally:
                GLib.timeout_add(1500, lambda: (setattr(self, "_uvpro_putting_back", False), False)[1])
        self._uvpro_detach()

    def _uvpro_detach(self):
        ctl = getattr(self, "_uvpro_ctl", None)
        self.uvpro, self._rig_vhf, self._uvpro_ctl, self._uvpro_token = None, None, None, None
        if ctl is not None:
            ctl.close()
        GLib.idle_add(lambda: (self._update_vhf_radio(), False)[1])

    def _uvpro_lost(self):
        if getattr(self, "_uvpro_ctl", None) is not None and not self._uvpro_ctl.alive:
            self.uvpro, self._rig_vhf, self._uvpro_ctl = None, None, None
            self._update_vhf_radio()
            for wait in (5, 15):                        # a reconnect brings the link back: talk again
                GLib.timeout_add_seconds(wait, lambda: (self._vhf_state() in ("aprs", "mesh")
                                                        and getattr(self, "uvpro", None) is None
                                                        and self._uvpro_attach(), False)[1])
        return False

    # -- the radio line: UV-PRO · 144.390 VFO · battery · signal · GPS · L M H

    def _vhf_radio_row(self):
        """One quiet line about the radio while OffGrid has a UV-PRO; the VHF card and the
        TNCs window each get one."""
        if not hasattr(self, "vhf_radio_rows"):
            self.vhf_radio_rows = []
        box = Gtk.Box(spacing=8, margin_top=6, visible=False)
        info = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        info.add_css_class("dim-label")
        batt = Gtk.Label()
        box.append(info)
        box.append(batt)
        pw = Gtk.Box(css_classes=["linked"])
        box._power = {}
        first = None
        for lv, tip in (("L", "Low"), ("M", "Medium"), ("H", "High")):
            b = Gtk.ToggleButton(label=lv, tooltip_text=f"{tip} power (the VFO)")
            if first is None:
                first = b
            else:
                b.set_group(first)
            b.connect("toggled", self._vhf_power_clicked, lv, box)
            pw.append(b)
            box._power[lv] = b
        box.append(pw)
        loc = Gtk.Button(label="LOC", tooltip_text="The radio's own location sharing")
        loc.connect("clicked", lambda _b: self.uvpro_loc_toggle())
        box.append(loc)
        box._loc = loc
        box._info, box._batt, box._quiet = info, batt, False
        self.vhf_radio_rows.append(box)
        return box

    def _vhf_power_clicked(self, b, level, box):
        if box._quiet or not b.get_active():
            return
        self.uvpro_power(level)

    def _update_vhf_radio(self):
        rows = getattr(self, "vhf_radio_rows", [])
        if not rows:
            return
        up = getattr(self, "uvpro", None)
        s = getattr(self, "uvpro_state", None) or {}
        for box in rows:
            box.set_visible(up is not None)
        if up is None:
            return
        hz = s.get("hz")
        where = "VFO" if s.get("vfo") else (s.get("ch_name") or (f"mem {s['ch_id']}" if s.get("ch_id") is not None
                                                                   else ""))
        parts = [self.anytone.name]
        if hz:
            parts.append(f"{hz / 1e6:.3f} {where}".strip())
        if s.get("tx"):
            parts.append("TX")
        elif s.get("rx"):
            parts.append("RX")
        if s.get("rssi") is not None:
            parts.append("S " + "▁▂▄▆█"[min(4, int(s["rssi"]) // 21)])
        if s.get("gps") is not None:
            parts.append("GPS ✓" if s["gps"] else "GPS –")
        if s.get("dual") or s.get("scan"):
            parts.append("dual watch on!" if s.get("dual") else "scan on!")
        pct, volts = s.get("batt_pct"), s.get("batt_v")
        btext = (f"▮ {pct}%" if pct is not None else "") + (f" {volts:.1f} V" if volts else "")
        for box in rows:
            box._info.set_label(" · ".join(parts))
            box._batt.set_label(btext.strip())
            for c in ("error", "warning", "success"):
                box._batt.remove_css_class(c)
            if pct is not None:
                box._batt.add_css_class("error" if pct <= 15 else "warning" if pct <= 35 else "success")
            box._quiet = True
            for lv, b in box._power.items():
                b.set_active(s.get("power") == lv)
                b.set_sensitive(bool(s.get("vfo")))
                b.set_tooltip_text(None if s.get("vfo") else
                                   "On a memory channel: its power is set in the memory. OffGrid changes the VFO only.")
            box._quiet = False
            on = s.get("loc_on")
            box._loc.set_visible(on is not None)
            held = self.cfg.get(self.LOC_HOLD_KEY)
            box._loc.set_label("LOC ON" if on else "LOC HELD" if held else "LOC OFF")
            (box._loc.add_css_class if on else box._loc.remove_css_class)("warning")
            box._loc.set_tooltip_text("The radio's own location sharing" +
                                      (" -- held off by the plan" if held else ""))

    def uvpro_power(self, level):
        """L / M / H on the radio's VFO."""
        up = getattr(self, "uvpro", None)
        if up is None:
            return
        name = self.anytone.name

        def work():
            import benshi
            try:
                ch = up.set_power(level)
                self._uvpro_take_channel(ch)
                msg = None
            except benshi.Refused as e:
                msg = str(e)
            except (TimeoutError, OSError) as e:
                msg = f"no answer ({e})"
            GLib.idle_add(done, msg)

        def done(msg):
            if msg:
                self.alert(f"{name}: power not changed", msg[0].upper() + msg[1:] + ".")
            else:
                self._log(f"[vhf] {name}: power {level}")
            self._update_vhf_radio()
            return False
        threading.Thread(target=work, daemon=True).start()

    def uvpro_tune(self):
        """TUNE on the VHF screen: the radio's VFO onto the preset for what VHF is doing."""
        if getattr(self, "uvpro", None) is None:
            return
        if not emcon.allows(self._emcon, "tnc"):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, "tnc"))
            return
        what, mhz = self.vhf_target_name(), self.vhf_target_freq()
        tag = self.uvpro_tag(what)
        if tag:
            self.uvpro_select(what, tag)
            return
        if not mhz:
            self.alert(f"No {what} frequency", f"Type the {what} frequency in Radio > TNCs first.")
            return
        self.uvpro_tune_to(int(round(mhz * 1e6)))

    def uvpro_select(self, what, tag, then=None):
        """The radio onto the memory channel tagged WHAT in UV-PRO channels."""
        up = getattr(self, "uvpro", None)
        if up is None:
            return
        name = self.anytone.name
        where = f"group {tag['group'] + 1:02d} channel {tag['slot'] + 1}"

        def work():
            import benshi
            try:
                got = up.select(tag["group"], tag["slot"], tag.get("rx_hz"))
                if got and getattr(self, "uvpro_state", None) is not None:
                    self._uvpro_take_channel(got)
                msg = None
            except benshi.Refused as e:
                msg = str(e)
            except (TimeoutError, OSError) as e:
                msg = f"no answer ({e})"
            GLib.idle_add(done, msg)

        def done(msg):
            if msg:
                self.alert(f"{name} not on the {what} channel", msg[0].upper() + msg[1:] + ".")
            else:
                label = f"{tag.get('name') or what} {tag['rx_hz'] / 1e6:.3f}"
                self._log(f"[vhf] {name} on its {what} channel: {where} ({label})")
                self.toast(f"{name} on {label}")
            if getattr(self, "vhf_display", None):
                self.vhf_display.render()
            if then:
                then(not msg)
            return False
        threading.Thread(target=work, daemon=True).start()

    def uvpro_tune_to(self, hz, then=None):
        """The radio's VFO onto hz (a net's frequency, or a preset). then(ok) afterwards."""
        up = getattr(self, "uvpro", None)
        if up is None:
            return
        name = self.anytone.name

        def work():
            import benshi
            try:
                got = up.tune(hz)
                if got and getattr(self, "uvpro_state", None) is not None:
                    self._uvpro_take_channel(got)
                self._rig_vhf = (hz, time.time())
                msg = None
            except benshi.Refused as e:
                msg = str(e)
            except (TimeoutError, OSError) as e:
                msg = f"no answer ({e})"
            GLib.idle_add(done, msg)

        def done(msg):
            if msg:
                self.alert(f"{name} not tuned", msg[0].upper() + msg[1:] + ".")
            else:
                self._log(f"[vhf] {name} tuned to {hz / 1e6:.3f} MHz")
                self.toast(f"{name} on {hz / 1e6:.3f} MHz")
            if getattr(self, "vhf_display", None):
                self.vhf_display.render()
            if then:
                then(not msg)
            return False
        threading.Thread(target=work, daemon=True).start()

    def _aprs_reopened(self, ok, msg, auto=False):
        self._vhf_busy = None
        self._log(f"[aprs] reconnect: {msg}")
        if ok:
            self._aprs_open(retried=True)
            if auto and self.aprs_link:                  # the count resets only once it stays up (_aprs_closed)
                self.toast("APRS back on")
        elif auto:
            self._aprs_retry_later(msg)
        else:
            self.alert(f"{self.anytone.name}: not connected", f"{msg}. Is the radio on and in range?")
            self._update_vhf()
        return False

    # -- bringing APRS back by itself: after sleep, or when the link drops (radio off, out of range)

    RETRY_S = (5, 15, 30, 60, 120, 120, 300, 300)      # then it gives up (about 15 min) and says so
    STAYED_UP_S = 120                                  # a link that lasted this long starts the count again

    def _aprs_autostart(self, why=""):
        """Try once to bring APRS back, if you had it on and nothing says no."""
        if not getattr(self, "_aprs_wanted", False) or getattr(self, "_quitting", False):
            return False
        if self.aprs_link and self.aprs_link.alive:
            return False
        if not emcon.allows(self._emcon, "tnc") or self._vhf_busy:
            return False
        t = self.anytone
        self._log(f"[aprs] bringing APRS back{(' (' + why + ')') if why else ''}")
        self._vhf_busy = "aprs"
        self._update_vhf()

        def work():
            ok, msg = (t.reconnect() if t.kind == "rfcomm" else
                       t.connect() if t.p.get("direwolf") is not None else (True, "connected"))   # Direwolf back up
            GLib.idle_add(self._aprs_reopened, ok, msg, True)
        threading.Thread(target=work, daemon=True).start()
        return False

    def _aprs_retry_later(self, msg):
        n = getattr(self, "_aprs_retry_n", 0)
        if n >= len(self.RETRY_S):
            self._aprs_retry_n = 0
            self._aprs_wanted = False
            self._igate_stop()
            self._log(f"[aprs] gave up bringing APRS back: {msg}")
            self.toast(f"APRS stays off -- {self.anytone.name}: {msg}")
            self._update_vhf()
            return
        self._aprs_retry_n = n + 1
        self._update_vhf()
        GLib.timeout_add_seconds(self.RETRY_S[n], self._aprs_autostart, "retry")

    def _wake_check(self):
        """Every 10 s: a jump in the wall clock that the monotonic clock didn't
        see means the computer was asleep -- the fallback if logind's signal
        was missed or came too late."""
        now_w, now_m = time.time(), time.monotonic()
        last = getattr(self, "_wake_last", None)
        self._wake_last = (now_w, now_m)
        if last and (now_w - last[0]) - (now_m - last[1]) > 30:
            self._log("[vhf] the computer was asleep")
            if getattr(self, "_aprs_wanted", False) and not (self.aprs_link and self.aprs_link.alive):
                self._aprs_retry_n = 0
                GLib.timeout_add_seconds(6, self._aprs_autostart, "after sleep")
        return True

    # -- the computer going to sleep: let go of the TNC, and pick APRS up again after

    def _sleep_watch(self):
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                                 "/org/freedesktop/login1", None, Gio.DBusSignalFlags.NONE, self._on_sleep)
        except GLib.Error as e:
            self._log(f"[vhf] can't watch for sleep: {e.message}")
        GLib.timeout_add_seconds(10, self._wake_check)

    def _on_sleep(self, _conn, _sender, _path, _iface, _signal, params):
        going = params.unpack()[0]
        t = self.anytone
        if going:
            if self.aprs_link:
                self._aprs_stop()
                if t.kind == "rfcomm":
                    try:
                        t.disconnect(timeout=3)
                    except Exception:
                        pass
                self._log("[vhf] going to sleep -- let go of the TNC")
        elif getattr(self, "_aprs_wanted", False):
            self._log("[vhf] awake -- APRS back on in a few seconds")
            self._aprs_retry_n = 0
            self._wake_last = None                          # the signal covered it
            GLib.timeout_add_seconds(6, self._aprs_autostart, "after sleep")   # Bluetooth needs a moment

    def _aprs_stop(self):
        self._igate_stop()
        link, self.aprs_link = self.aprs_link, None
        if link:
            link.close()
            self._log("[aprs] off")
            try:
                self.aprs_store.save()
            except OSError:
                pass

    def _aprs_closed(self, why):
        if getattr(self, "_uvpro_ctl", None) is None:      # an older bridge: the radio talked over APRS
            self.uvpro, self._rig_vhf = None, None
        if self.aprs_link and not self.aprs_link.alive:
            self.aprs_link = None
            self._log(f"[aprs] link lost: {why}")
            if getattr(self, "_aprs_wanted", False):
                # the iGate's server login stays while APRS comes back -- no log-in/log-out every few seconds
                if time.time() - getattr(self, "_aprs_up_at", 0) >= self.STAYED_UP_S:
                    self.toast(f"APRS link lost ({why}) -- reconnecting")
                    self._aprs_retry_n = 0
                    GLib.timeout_add_seconds(5, self._aprs_autostart, "link lost")
                else:                                     # dropped again right away: back off, then give up
                    self._aprs_retry_later(why)
            else:
                self._igate_stop()
                self.toast(f"APRS stopped: {why}")
            self._update_vhf()
        return False

    def _aprs_note(self, direction, line, mine=False):
        """The raw packet log (Packets in the VHF list) and the counters."""
        st = self.__dict__.setdefault("aprs_stats", {"rx": 0, "tx": 0, "last_rx": 0, "log": []})
        st["rx" if direction == "rx" else "tx"] += 1
        if direction == "rx":
            st["last_rx"] = time.time()
        st["log"].append({"t": time.time(), "dir": direction, "line": line, "mine": mine})
        del st["log"][:-500]

    def _aprs_tx(self, info):
        if getattr(self, "_aprs_paused", False):
            self._log("[aprs] paused while the radio is on a net -- Back to APRS first")
            return False
        try:
            path = (self.cfg.get("aprs") or {}).get("path", aprs.DEFAULT_PATH)
            self.aprs_link.send(aprs.ui_frame(self.aprs_call(), info, path=path))
            self._aprs_note("tx", f"{self.aprs_call()}>{aprs.TOCALL},{path}:{info}", mine=True)
            return True
        except (OSError, aprs.Bad, AttributeError) as e:
            self._log(f"[aprs] couldn't send: {e}")
            return False

    def _aprs_tick(self):
        if not (self.aprs_link and self.aprs_link.alive):
            return False
        if getattr(self, "_aprs_paused", False):     # the UV-PRO is on a net: messages wait, no beacons
            return True
        st = self.aprs_store
        for it in st.due():
            if self._aprs_tx(aprs.message_info(it["peer"], it["text"], it["msgid"])):
                self._log(f"[aprs] -> {it['peer']} ({it['tries']}): {it['text']}")
        pc = self._aprs_cfg("position")
        if pc.get("mode") == "auto" and time.time() - self._aprs_pos_at >= max(10, int(pc.get("every_min") or 30)) * 60:
            self._aprs_position(by_hand=False)
        if int(time.time()) % 15 == 0:
            self._igate_check()
        self._igate_beacon()
        sig = tuple((it["id"], it["state"]) for it in st.m["items"][-50:])
        if sig != self._aprs_sig:
            self._aprs_sig = sig
            try:
                st.save()
            except OSError as e:
                self._log(f"[aprs] couldn't save: {e}")
            self.aprs_panels.refresh()
        return True

    def _aprs_frame(self, f):
        p = aprs.parse_frame(f)
        if not p:
            return False
        g = getattr(self.systems, "gps", None) or {}
        here = (g["lat"], g["lon"]) if g.get("fix", 0) >= 2 and g.get("lat") is not None else None
        me = self.aprs_call()
        mine = p["src"] == me or (aprs.parse_message(p["info"]) or {}).get("to") == me
        self._aprs_note("rx", f"{p['src']}>{p['dst']}{''.join(',' + x for x in p['path'] if x)}:{p['info']}",
                        mine=mine)
        if self.aprs_panels.view == "\x00packets":
            GLib.idle_add(self.aprs_panels.refresh_packets)
        if getattr(self, "igate", None) and p["src"] != self.aprs_call():
            self.igate.gate(p)
        ev = self.aprs_store.heard_packet(p, self.aprs_call(), here=here)
        if ev and ev[0] in ("message", "repeat") and ev[2] and self.aprs_link:
            self._aprs_tx(ev[2])
        if ev and ev[0] == "message":
            it = ev[1]
            self._log(f"[aprs] {it['peer']}: {it['text']}")
            if not self._mail_page_showing("vhf", it["peer"]):
                t = Adw.Toast(title=f"VHF {it['peer']}: {it['text']}", timeout=8, button_label="Open")
                t.connect("button-clicked", lambda *_a, pr=it["peer"]: self.open_aprs(pr))
                self.toasts.add_toast(t)
        elif ev and ev[0] == "ack":
            self._log(f"[aprs] {ev[1]['peer']} {ev[1]['state']} #{ev[1]['msgid']}")
        self._aprs_sig = None                   # redraw / save on the next tick
        if ev or self.aprs_panels.view == aprs_gtk.HEARD:
            self.aprs_panels.refresh()
        return False

    # -- position reports and the RX iGate (Systems > APRS)

    def _aprs_cfg(self, key):
        return ((self.cfg.get("aprs") or {}).get(key) or {})

    def _plan_quiet(self):
        st = getattr(self, "_fsp_state", None) or {}
        return self._emcon, int(st.get("level") or 1), int(st.get("status") or 1)

    def _gps_here(self):
        g = getattr(self.systems, "gps", None) or {}
        if g.get("fix", 0) >= 2 and g.get("lat") is not None:
            return g["lat"], g["lon"]
        return None

    def _aprs_position(self, by_hand=True, peer=None):
        """Send our position (or grid square). by_hand: the button; else the timer.
        peer: sent from that conversation (a 📍 line goes in it)."""
        a = self.cfg.get("aprs") or {}
        pc = a.get("position") or {}
        e, lv, me = self._plan_quiet()
        ok, why = aprs.may_send_position(e, lv, me, a.get("follow_plan", True), by_hand)
        if not by_hand:
            note = "" if ok is True else why
            if note != self._aprs_pos_note:
                self._aprs_pos_note = note
                if note:
                    self._log(f"[aprs] automatic position {note}")
            if ok is not True:
                self._aprs_pos_at = time.time()      # look again next round
                return
        elif ok is False:
            self.alert("Position not sent", why[0].upper() + why[1:] + ".")
            return
        here = self._gps_here()
        if not here:
            self._aprs_pos_at = time.time()
            if by_hand:
                self.alert("No GPS fix", "Systems > Status > GPS needs a fix before a position can go out.")
            return
        import gps_clock
        grid = gps_clock.maidenhead(here[0], here[1], 6) if pc.get("grid_only") else None
        info = aprs.position_info(here[0], here[1], pc.get("symbol") or "/[", pc.get("comment") or "", grid=grid)

        def go():
            if self._aprs_tx(info):
                self._aprs_pos_at = time.time()
                self._log(f"[aprs] position sent: {info}")
                if by_hand:
                    self.toast("Position sent on APRS" + (f" (grid {grid})" if grid else ""))
                    if peer:
                        self.aprs_store.note_position(peer, "out", {"pos": here, "grid": grid})
                        self._aprs_changed()
        if ok == "ask":
            self.confirm("Send your position?", f"{why[0].upper() + why[1:]}, and APRS is public (aprs.fi)."
                         + (f" Only the grid square {grid} goes." if grid else ""), go, yes="Send")
        else:
            go()

    def aprs_position_now(self, peer=None):
        if not (self.aprs_link and self.aprs_link.alive):
            self.alert("APRS is off", "Switch VHF to APRS first.")
            return
        self._aprs_position(by_hand=True, peer=peer)

    def _igate_want(self):
        """(host, port, passcode) to gate to now, or (None, why)."""
        a = self.cfg.get("aprs") or {}
        ig = a.get("igate") or {}
        if not ig.get("on"):
            return None, "off"
        if not (self.aprs_link and self.aprs_link.alive) and not getattr(self, "_aprs_wanted", False):
            return None, "waits for APRS (VHF switch)"
        if ig.get("server") == "custom":
            if not ig.get("host"):
                return None, "no custom server set"
            return (ig["host"], int(ig.get("port") or 14580), ig.get("passcode") or None), ""
        e, lv, me = self._plan_quiet()
        if a.get("follow_plan", True) and (e > 1 or lv > 1 or me > 1):
            return None, "public iGate paused by the plan (EMCON or level above 1)"
        import aprs_is
        return (aprs_is.PUBLIC[0], aprs_is.PUBLIC[1], ig.get("passcode") or None), ""

    def _igate_check(self):
        import aprs_is
        want, why = self._igate_want()
        cur = getattr(self, "igate", None)
        if want is None:
            if cur:
                self._igate_stop()
                self._log(f"[igate] stopped: {why}")
            self._igate_why = why
            return
        if cur and (cur.host, cur.port) == want[:2] and cur.alive:
            return
        self._igate_stop()
        self.igate = aprs_is.IGate(self.igate_call(), want[0], want[1],
                                   log=lambda m: GLib.idle_add(self._log, m), code=want[2])
        self._igate_why = ""
        self._log(f"[igate] RX iGate on, to {want[0]}:{want[1]}")

    def _igate_stop(self):
        g = getattr(self, "igate", None)
        if g:
            g.stop()
        self.igate = None

    IGATE_BEACON_MIN = 30

    def _igate_beacon(self, now_please=False):
        """"Show this iGate on aprs.fi": this station's position straight to
        APRS-IS every 30 min while the iGate is up -- nothing on the air.
        Follows the plan like automatic positions (public server only)."""
        g = getattr(self, "igate", None)
        a = self.cfg.get("aprs") or {}
        ig = a.get("igate") or {}
        if not (g and g.state == "up" and ig.get("beacon")):
            return False
        if not now_please and time.time() - getattr(self, "_igate_beacon_at", 0) < self.IGATE_BEACON_MIN * 60:
            return False
        if ig.get("server") != "custom":
            e, lv, me = self._plan_quiet()
            ok, _why = aprs.may_send_position(e, lv, me, a.get("follow_plan", True), by_hand=False)
            if ok is not True:
                return False
        here = self._gps_here()
        if not here:
            return False
        pc = a.get("position") or {}
        grid = gps_clock.maidenhead(here[0], here[1], 6) if pc.get("grid_only") else None
        info = aprs.position_info(here[0], here[1], symbol="R&", comment="OffGrid RX iGate", grid=grid)
        line = g.send_own(info)
        self._igate_beacon_at = time.time()
        if line:
            self._log(f"[igate] own position to APRS-IS{' (grid ' + grid + ')' if grid else ''}")
            self._aprs_note("is", line, mine=True)
        return True

    def igate_status(self):
        g = getattr(self, "igate", None)
        if g:
            return g.status()
        return getattr(self, "_igate_why", "") or "off"

    def aprs_send(self, peer, text):
        if not (self.aprs_link and self.aprs_link.alive):
            self.alert("APRS is off", "Switch VHF to APRS first (Radios page), with the radio on "
                                      f"{self.aprs_freq():.3f} MHz.")
            return False
        try:
            items = self.aprs_store.queue(peer, text)
        except aprs.Bad as e:
            self.alert("Not sent", str(e))
            return False
        self._log(f"[aprs] queued {len(items)} message(s) for {peer}")
        self._aprs_sig = None
        self._aprs_tick()
        return True

    def aprs_retry(self, item_id):
        if self.aprs_store.retry(item_id):
            self._aprs_sig = None
            self._aprs_tick()

    def aprs_delete(self, item_id):
        gone = self.aprs_store.delete(item_id)
        if not gone:
            return
        it = gone[0][1]
        self._log(f"[aprs] deleted a message with {it['peer']}")
        self._aprs_changed()
        stopped = it["dir"] == "out" and it["state"] in ("sending", "digipeated", "held")
        self.toast_undo("Message deleted" + (" -- it won't be sent again" if stopped else ""),
                        lambda: (self.aprs_store.undelete(gone), self._aprs_changed()))

    def aprs_clear(self, peer):
        n = len(self.aprs_store.thread(peer))
        if not n:
            return

        def done(rid):
            if rid != "clear":
                return
            gone = self.aprs_store.delete_conversation(peer)
            self._log(f"[aprs] cleared {len(gone)} message(s) with {peer}")
            self.aprs_panels.peer = self.aprs_panels.view = None
            self._aprs_changed()
            self.toast_undo(f"Cleared {len(gone)} message(s) with {peer}",
                            lambda: (self.aprs_store.undelete(gone), self._aprs_changed()))
        self.ask(f"Clear the conversation with {peer}?",
                 f"{n} message(s) on this computer only. Anything still sending stops. You can undo.", done,
                 [("cancel", "Cancel", None), ("clear", "Clear", "destructive")], default="cancel")

    def _aprs_changed(self):
        self._aprs_sig = None
        try:
            self.aprs_store.save()
        except OSError as e:
            self._log(f"[aprs] couldn't save: {e}")
        self.aprs_panels.refresh()

    def open_aprs(self, peer=None):
        """Messages, VHF side (and that conversation)."""
        self.show_window()
        self.view.set_visible_child_name("mail")
        self.set_msg_band("vhf")
        if peer:
            self.aprs_panels.open(peer)

    def tnc_changed(self):
        """Another TNC picked, or its settings saved."""
        self.anytone.reload()
        if hasattr(self, "tnc_row"):
            self.tnc_row.set_title(self.anytone.name)
            self.tnc_row.set_subtitle(tncmod.describe(self.anytone.p))
        self._refresh_anytone_light()
        self._update_vhf()

    def connect_anytone(self):
        if not emcon.allows(self._emcon, "tnc"):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, "tnc"))
            return
        self._connect_anytone_now()

    def _connect_anytone_now(self):
        self._log(f"[ui] connecting TNC {self.anytone.summary()}...")
        threading.Thread(target=self._anytone_worker, args=(self.anytone.connect,), daemon=True).start()

    def disconnect_anytone(self):
        self._log(f"[ui] letting go of TNC {self.anytone.name}...")
        threading.Thread(target=self._anytone_worker, args=(self.anytone.disconnect,), daemon=True).start()

    def reconnect_anytone(self):
        if not emcon.allows(self._emcon, "tnc"):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, "tnc"))
            return
        # back to what it was doing: APRS if APRS had it (or you'd picked APRS), else as before --
        # a plain reconnect binds the TNC, which reads as MESH (Reticulum)
        if self._vhf_state() == "aprs" or getattr(self, "_aprs_wanted", False) \
                or getattr(self, "_vhf_mode", "") == "aprs" or self.cfg.get("vhf_last") == "aprs":
            self._log(f"[ui] reconnecting TNC {self.anytone.name} for APRS (release + connect)...")
            self._aprs_stop()
            self._vhf_busy = "aprs"
            self._aprs_wanted = True
            self._update_vhf()
            t = self.anytone

            def work():
                ok, msg = t.reconnect()
                GLib.idle_add(self._vhf_after, "aprs", ok, msg)
            threading.Thread(target=work, daemon=True).start()
            return
        self._log(f"[ui] reconnecting TNC {self.anytone.name} (release + connect)...")
        threading.Thread(target=self._anytone_worker, args=(self.anytone.reconnect,), daemon=True).start()

    def _anytone_worker(self, action):
        ok, msg = action()
        self.event_q.put(("anytone_result", (ok, msg)))

    def _refresh_anytone_light(self):
        bound = self.anytone.is_bound()
        self.anytone_light.set_color("green" if bound else "gray")
        self.anytone_status_label.set_label(("in use by APRS" if self.aprs_link else
                                             "bound" if self.anytone.kind == "rfcomm" else "connected")
                                            if bound else "not connected")
        self._update_vhf()
