"""
Plan & Nets page: security plan level and status, notices, check-ins, EMCON, comm plans and PACE.
Part of OffGridWindow (gtk_app.py); split out of it, unchanged.
"""

from ui_common import *  # noqa: F401,F403
from rig_display_gtk import PAGE_PAD  # noqa: E402



def uv_band(hz):
    """2 m or 70 cm, where a UV-PRO can go (its VFO)."""
    return 136_000_000 <= hz <= 174_000_000 or 400_000_000 <= hz <= 520_000_000

class PlanMixin:
    # ------------------------------------------------- security plan (FSP)

    def _fsp_load(self):
        """The plan files, this station's level/status, and the active plan
        (None when the feature is off or no plan is chosen)."""
        self._fsps = fspmod.load_all()
        self._fsp_state = fspmod.load_state()
        self._fsp = fspmod.active(self._fsps, self._fsp_state) if features.on(self.cfg, "fsp") else None
        emcon.set_names(self._fsp["emcon_names"] if self._fsp else None)

    def _net_plans(self):
        """Plans for the net reminders, and the level that decides which nets count. The security
        plan's nets switch off with NETS on Plan & Nets (cfg nets.fsp_on) -- all but the ones for a
        raised level, which still come in when the plan goes up."""
        plans = list(self._plans) if features.on(self.cfg, "plans") else []
        if self._fsp:
            fp = fspmod.as_comm_plan(self._fsp)
            if not self.fsp_nets_on():
                fp = dict(fp, nets=[n for n in fp["nets"] if int(n.get("min_level") or 1) > 1])
            plans.append(fp)
        return plans, (self._fsp_state["level"] if self._fsp else 1)

    def fsp_nets_on(self):
        return bool((self.cfg.get("nets") or {}).get("fsp_on", True))

    def set_plan_on(self, name, on, fsp=False):
        """NETS card: a plan's nets on or off, right on Plan & Nets."""
        if fsp:
            self.cfg.setdefault("nets", {})["fsp_on"] = bool(on)
            cfgmod.save_config(self.cfg, changed=["nets"])
        else:
            for p in self._plans:
                if p.get("name") == name and bool(p.get("enabled")) != bool(on):
                    p["enabled"] = bool(on)
                    comm_plans.save(dict(p))      # same file; the version only goes up in the editor
                    self._plans = comm_plans.load_all()
                    break
        self._log(f"[plans] {name}: nets {'on' if on else 'off'}")
        self._net_pick = None
        self._refresh_plan_row(remind=False)
        nd = getattr(self, "net_display", None)
        if nd is not None:
            nd.cards.render()
            nd.render()

    def pick_net(self, step):
        """◀ ▶ on the net screen when nets overlap."""
        g = getattr(self, "_next_group", None) or []
        if len(g) < 2:
            return
        i = next((n for n, x in enumerate(g) if comm_plans.window_key(x) == getattr(self, "_net_pick", None)), 0)
        x = g[(i + step) % len(g)]
        self._net_pick = comm_plans.window_key(x)
        self._next_net = x
        nd = getattr(self, "net_display", None)
        if nd is not None:
            nd.render()

    def _build_level_banner(self):
        """A coloured strip under the status line while the plan's level (or
        this station's status) is up. The name is always written out; tap it
        for what the level means."""
        b = Gtk.Button(hexpand=True, visible=False)
        b.add_css_class("level-banner")
        box = Gtk.Box(spacing=10)
        self.lb_title = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        self.lb_title.add_css_class("lb-title")
        self.lb_sub = Gtk.Label(xalign=1)
        box.append(self.lb_title)
        box.append(self.lb_sub)
        b.set_child(box)
        b.set_tooltip_text("What this level means")
        b.connect("clicked", lambda _b: self._banner_tap())
        self.level_banner = b
        self._banner_cls = None
        self._refresh_banner()
        return b

    def _refresh_banner(self):
        if hasattr(self, "status_posture") and hasattr(self, "systems"):
            self._update_status_line()
        if not hasattr(self, "level_banner"):
            return
        info = fspmod.banner(self._fsp, self._fsp_state)
        others = notices.station_status(self._notices) if self._fsp else {}
        waiting = len(notices.pending(self._notices)) if self._fsp else 0
        hs = self.home_state()
        if self._fsp and not info["show"] and (others or waiting or hs["state"] in ("self", "standin", "lapsed")):
            info = fspmod.banner(dict(self._fsp, show_level_1=True), self._fsp_state)
        self.level_banner.set_visible(info["show"])
        if not info["show"]:
            return
        extra = [f"{c}: {fspmod.level(self._fsp, s)['name']}" + ("" if notices.trusted_enough(t) else "?")
                 + (" (drill)" if dr else "") for c, (s, t, dr) in sorted(others.items())]
        for c, (t_, hlp, tr) in sorted(notices.last_checkins(self._notices).items()) if self._fsp else []:
            if hlp and time.time() - t_ < 86400:
                extra.insert(0, f"{c}: NEEDS HELP" + ("" if notices.trusted_enough(tr) else "?"))
        if self._fsp:
            if hs["state"] == "standin":
                extra.append(f"{hs['who']} answering as {hs['home']}" + (" (drill)" if hs["drill"] else ""))
            elif hs["state"] == "lapsed":
                extra.append(f"{hs['who']} was answering as {hs['home']} (not confirmed)")
        if standin.acting(self.cfg["mercury"]):
            extra.insert(0, f"You're answering as {standin.acting(self.cfg['mercury'])}")
        if waiting:
            extra.append(f"{waiting} notice{'s' if waiting != 1 else ''}")
        info["sub"] = " · ".join(x for x in [info["sub"]] + extra if x)
        cls = f"lv-{info['color']}"
        if cls != self._banner_cls:
            if self._banner_cls:
                self.level_banner.remove_css_class(self._banner_cls)
            self.level_banner.add_css_class(cls)
            self._banner_cls = cls
        self.lb_title.set_label(info["title"])
        self.lb_sub.set_label(info["sub"])

    def _banner_tap(self):
        waiting = notices.pending(self._notices)
        if waiting:
            self._prompt_notice(waiting[0])
        else:
            self.show_level()

    def show_level(self, n=None, more=False):
        p = self._fsp
        if not p:
            return
        st = self._fsp_state
        n = n or st["level"]
        lv = fspmod.level(p, n)
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        for head, text in fspmod.level_text(p, n, short=not more):
            r = Adw.ActionRow(title=GLib.markup_escape_text(head), subtitle=GLib.markup_escape_text(text))
            r.set_subtitle_lines(0)
            lb.append(r)
        if st["status"] > 1 and n == st["level"]:
            ms = fspmod.level(p, st["status"])
            lb.append(Adw.ActionRow(title="Your status", subtitle=GLib.markup_escape_text(
                f"{ms['name']} · {ms['meaning']} -- suggests EMCON {ms['my_emcon']} here")))
        # the short screen is a handful of lines: shown whole, never in a scroller
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=460, child=lb) if more else lb
        when = ""
        if n == st["level"] and st["level_at"]:
            when = "Set " + datetime.fromtimestamp(st["level_at"]).strftime("%b %d %H:%M") + \
                (f" by {st['level_by']}" if st["level_by"] else "") + ". "
        drill = "DRILL -- practice, not real. " if st.get("drill") else ""
        if more:
            resp = [("close", "Close", None), ("ref", "Reference…", None)]
            if self._checklists_for(n):
                resp.append(("checks", "Checklists…", None))
        else:
            resp = [("close", "Close", "suggested"), ("more", "More…", None)]

        def done(rid):
            if rid == "checks":
                self.show_checklists()
            elif rid == "ref":
                self.show_plan_reference()
            elif rid == "more":
                self.show_level(n, more=True)
        self.ask(f"{fspmod.display_name(p, n)} · {lv['meaning']}", drill + when + f"{p['name']} v{p['version']}.",
                 done, resp, default="close", extra=sc)

    def _checklists_for(self, n):
        """The plan's phases (and kit) that apply at level n."""
        p = self._fsp
        if not p:
            return []
        out = [ph for ph in p.get("phases") or [] if n >= ph["from_level"]]
        k = p.get("kit")
        if k and k.get("order") and n >= k["from_level"]:
            out.append({"name": k["name"], "about": "Stand-up order", "items": k["order"], "from_level": k["from_level"]})
        return out

    def show_checklists(self):
        """Muster / Sustain / Support and the kit's stand-up order, ticked on
        this station (cleared when the level goes back to 1)."""
        p, st = self._fsp, self._fsp_state
        if not p:
            return
        lists = self._checklists_for(max(st["level"], st["status"])) or self._checklists_for(3)
        checks = dict(st.get("checks") or {})
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for ph in lists:
            head = Gtk.Label(label=f"{ph['name']}" + (f" -- {ph['about']}" if ph.get("about") else ""),
                             xalign=0, wrap=True)
            head.add_css_class("heading")
            box.append(head)
            lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
            lb.add_css_class("boxed-list")
            for item in ph["items"]:
                key = fspmod.phase_key(ph, item)
                r = Adw.ActionRow(title=GLib.markup_escape_text(item))
                r.set_title_lines(3)
                cb = Gtk.CheckButton(active=key in checks, valign=Gtk.Align.CENTER)
                cb.connect("toggled", lambda b, key=key: self._tick(key, b.get_active()))
                r.add_prefix(cb)
                r.set_activatable_widget(cb)
                lb.append(r)
            box.append(lb)
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=520, child=box)
        done = sum(1 for ph in lists for i in ph["items"] if fspmod.phase_key(ph, i) in checks)
        total = sum(len(ph["items"]) for ph in lists)
        self.ask("Checklists", f"Family first, then outward: finish a phase before the next. {done} of {total} done "
                               "on this station.", lambda _r: None, [("close", "Close", "suggested")],
                 default="close", extra=sc)

    def _tick(self, key, on):
        checks = dict(self._fsp_state.get("checks") or {})
        if on:
            checks[key] = time.time()
        else:
            checks.pop(key, None)
        self._fsp_state = dict(self._fsp_state, checks=checks)
        try:
            fspmod.save_state(self._fsp_state)
        except OSError:
            pass
        self._log(f"[fsp] {'done' if on else 'not done'}: {key}")

    def show_plan_reference(self):
        """The parts of the plan you look things up in: PACE, standing
        orders, caches, drills, disaster mode."""
        p = self._fsp
        if not p:
            return
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")

        def row(title, sub):
            r = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=GLib.markup_escape_text(sub))
            r.set_subtitle_lines(0)
            lb.append(r)
        for s_ in p.get("pace") or []:
            row(f"PACE {s_['level']}: {s_['title']}", s_["note"])
        for o in p.get("standing_orders") or []:
            row("Standing order", o["text"])
        if p.get("how_heard"):
            row("How a level change is heard", p["how_heard"])
        stale = fspmod.stale_checks(p)
        for c in p.get("caches") or []:
            row(f"Cache: {c['where']}", c["what"] + (f" · checked {c['checked']}" if c["checked"] else " · not checked yet"))
        for x in p.get("drills") or []:
            row(f"Drill ({x['every']})", x["what"] + (f" · last {x['last']}" if x["last"] else ""))
        k = p.get("kit")
        if k:
            for i in k["items"]:
                row(f"{k['name']}: {i['item']}", " · ".join(v for v in (i["does"], i["notes"]) if v))
        dz = p.get("disaster")
        if dz:
            if dz["enter"]:
                row("Disaster mode: only when all are true", " · ".join(dz["enter"]))
            for t, v in (("Who declares it", dz["who"]), ("Distress call", dz["script"]),
                         ("At the boat", dz["marine"]), ("Ending it", dz["ends"])):
                if v:
                    row(t, v)
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=520, child=lb)
        note = f" {len(stale)} cache{'s' if len(stale) != 1 else ''} not checked in a year." if stale else ""
        self.ask(f"{p['name']} v{p['version']}", "Reference: look things up here." + note,
                 lambda _r: None, [("close", "Close", "suggested")], default="close", extra=sc)

    def _battery_order(self, state):
        """The plan's standing order: battery low -> suggest a quieter EMCON
        (once per drop; never while charging)."""
        o = fspmod.battery_order(self._fsp) if self._fsp else None
        if not o or not state or not hasattr(self, "log_buf"):
            return                      # still starting up: the next check (30 s) asks
        pct, charging = state
        r = o["rule"]
        if charging or pct >= r["value"] + 5:
            self._batt_order_asked = False
            return
        if pct >= r["value"] or getattr(self, "_batt_order_asked", False) or self._emcon >= r["suggest_emcon"]:
            return
        self._batt_order_asked = True
        want = r["suggest_emcon"]
        self._log(f"[fsp] battery {pct}% -- standing order: {o['text']}")
        self.ask(f"Battery {pct}% -- switch to {emcon.label(want)}?", f"Standing order: {o['text']} "
                 f"{emcon.LEVELS[want][1]}", lambda rid: rid == "switch" and self._apply_emcon(want),
                 [("later", "Not now", None), ("switch", "Switch", "suggested")], default="switch")

    def _fsp_group(self):
        g = Adw.PreferencesGroup(title="Security plan",
                                 description="The plan's level, and your own status on the same scale. Changing "
                                             "either only suggests an EMCON -- you decide.")
        b = Gtk.Button(label="Plans…", valign=Gtk.Align.CENTER)
        b.add_css_class("flat")
        b.connect("clicked", lambda _b: self.open_plans())
        g.set_header_suffix(b)
        self.fsp_none = Adw.ActionRow(title="No security plan",
                                      subtitle="Plans…: import your plan file (a USB drive works) or start "
                                               "from a template")
        g.add(self.fsp_none)
        self.fsp_switch_row = Adw.ComboRow(title="Plan", subtitle="Each plan keeps its own level",
                                           model=Gtk.StringList.new([""]))
        self.fsp_switch_row.connect("notify::selected", lambda r, _p: self._fsp_switch_picked(r.get_selected()))
        self.fsp_level_row = Adw.ComboRow(title="Level", model=Gtk.StringList.new(["1", "2", "3"]))
        self.fsp_level_row.connect("notify::selected",
                                   lambda r, _p: self._fsp_pick("level", r.get_selected() + 1))
        self.fsp_status_row = Adw.ComboRow(title="My status", subtitle="This station's own situation",
                                           model=Gtk.StringList.new(["1", "2", "3"]))
        self.fsp_status_row.connect("notify::selected",
                                    lambda r, _p: self._fsp_pick("status", r.get_selected() + 1))
        self.fsp_drill_row = Adw.SwitchRow(title="Drill", subtitle="The banner says DRILL: practice, not real")
        self.fsp_drill_row.connect("notify::active", lambda r, _p: self._fsp_drill(r.get_active()))
        self.fsp_info_row = Adw.ActionRow(title="What this level means")
        ib = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        ib.connect("clicked", lambda _b: self.show_level())
        self.fsp_info_row.add_suffix(ib)
        self.fsp_info_row.set_activatable_widget(ib)
        self.fsp_checkin_row = Adw.ActionRow(title="Check in", subtitle="")
        cb_ = Gtk.Button(label="Check in", valign=Gtk.Align.CENTER)
        cb_.add_css_class("suggested-action")
        cb_.connect("clicked", lambda _b: self.check_in())
        mb_ = Gtk.Button(label="…", valign=Gtk.Align.CENTER, tooltip_text="Need help, grid square, who gets it")
        mb_.connect("clicked", lambda _b: self.check_in(options=True))
        self.fsp_checkin_row.add_suffix(mb_)
        self.fsp_checkin_row.add_suffix(cb_)
        self.fsp_notice_row = Adw.ActionRow(title="Notices", subtitle="Tell the other stations; their answers")
        nb = Gtk.Button(label="Open", valign=Gtk.Align.CENTER)
        nb.connect("clicked", lambda _b: self.show_notices())
        sb = Gtk.Button(label="Send…", valign=Gtk.Align.CENTER)
        sb.add_css_class("suggested-action")
        sb.connect("clicked", lambda _b: self.compose_notice())
        self.fsp_notice_row.add_suffix(nb)
        self.fsp_notice_row.add_suffix(sb)
        for r in (self.fsp_switch_row, self.fsp_level_row, self.fsp_status_row, self.fsp_drill_row,
                  self.fsp_info_row, self.fsp_checkin_row, self.fsp_notice_row):
            g.add(r)
        self.fsp_grp = g
        self._fsp_ui()
        return g

    def _fsp_ui(self):
        if not hasattr(self, "fsp_grp"):
            return
        p, st = self._fsp, self._fsp_state
        self.fsp_grp.set_visible(features.on(self.cfg, "fsp"))
        self.fsp_none.set_visible(p is None)
        for r in (self.fsp_level_row, self.fsp_status_row, self.fsp_drill_row, self.fsp_info_row,
                  self.fsp_checkin_row, self.fsp_notice_row):
            r.set_visible(p is not None)
        if not p:
            return
        self._fsp_switch_ui()
        self.fsp_checkin_row.set_subtitle(GLib.markup_escape_text(self._checkin_text()))
        waiting = len(notices.pending(self._notices))
        self.fsp_notice_row.set_subtitle(f"{waiting} waiting for your answer" if waiting else
                                         "Tell the other stations; their answers")
        self._fsp_syncing = True
        names = [f"{lv['n']} · {lv['name']}" for lv in p["levels"]]
        new_names = names != getattr(self, "_fsp_names", None)
        self._fsp_names = names
        for row, cur in ((self.fsp_level_row, st["level"]), (self.fsp_status_row, st["status"])):
            if new_names:                 # only when the plan changed: never while a row is being picked
                row.set_model(Gtk.StringList.new(names))
            if row.get_selected() != cur - 1:
                row.set_selected(cur - 1)
        self.fsp_level_row.set_title(GLib.markup_escape_text(p["scale"]["title"] or "Level"))
        lv = fspmod.level(p, st["level"])
        sub = f"{p['name']} v{p['version']} · {lv['meaning']}"
        if st["level_by"]:
            sub += f" · set by {st['level_by']}"
        self.fsp_level_row.set_subtitle(GLib.markup_escape_text(sub))
        self.fsp_drill_row.set_active(st.get("drill", False))
        self._fsp_syncing = False

    def _fsp_refresh(self):
        self._fsp_ui()
        nd = getattr(self, "net_display", None)
        if nd is not None and getattr(self, "_console", False):
            nd.cards.render()
        self._refresh_banner()
        self._emcon_names_changed()

    def _fsp_pick(self, which, n):
        if getattr(self, "_fsp_syncing", False) or not self._fsp:
            return
        old = self._fsp_state
        if n == (old["level"] if which == "level" else old["status"]):
            return
        me = self.cfg.get("mercury", {}).get("mycall", "")
        new = fspmod.set_level(old, n, by=me) if which == "level" else fspmod.set_status(old, n)
        self._fsp_set_state(new, old, which)
        t = Adw.Toast(title=f"{'Level' if which == 'level' else 'Your status'} changed here only", timeout=8)
        t.set_button_label("Tell others…")
        t.connect("button-clicked", lambda _t: self.compose_notice(which if n > 1 or which == "level" else "clear"))
        self.toasts.add_toast(t)

    def _fsp_set_state(self, new, old, which="level"):
        p = self._fsp
        self._fsp_state = new
        try:
            fspmod.save_state(new)
        except OSError as e:
            self._log(f"[fsp] couldn't save the level: {e}")
        n = new["level"] if which == "level" else new["status"]
        what = "level" if which == "level" else "my status"
        self._log(f"[fsp] {what} -> {fspmod.level_label(p, n)}" + (" (drill)" if new.get("drill") else ""))
        self._fsp_ui()
        self._refresh_banner()
        self._refresh_plan_row(remind=False)          # nets for this level
        if hasattr(self, "_uvpro_settle_soon"):
            self._uvpro_settle_soon()                   # the UV-PRO's own location sharing follows the plan
        sug = fspmod.suggestion(p, new, self._emcon, old)
        if not sug:
            return
        want, why = sug
        body = f"{p['name']} suggests it for {why}. {emcon.LEVELS[want][1]}"
        if want < self._emcon:
            body += " OffGrid may start transmitting on its own again."
        self.ask(f"Switch to {emcon.label(want)}?", body,
                 lambda rid: rid == "switch" and self._apply_emcon(want),
                 [("later", "Not now", None), ("switch", "Switch", "suggested")], default="switch")

    # -- more than one plan: family, an ARES activation, the boat... switch between them

    def _fsp_switch_ui(self):
        plans = sorted(self._fsps, key=lambda q: q["name"].lower())
        self._fsp_switch_plans = plans
        row = self.fsp_switch_row
        row.set_visible(len(plans) > 1)
        if len(plans) < 2:
            return
        st = self._fsp_state
        labels = []
        for q in plans:
            lv = fspmod.plan_level(st, q["_id"])[0]
            labels.append(f"{q['name']} · {fspmod.level_label(q, lv)}")
        self._fsp_syncing = True
        if labels != getattr(self, "_fsp_switch_labels", None):
            self._fsp_switch_labels = labels
            row.set_model(Gtk.StringList.new(labels))
        cur = next((i for i, q in enumerate(plans) if self._fsp and q["_id"] == self._fsp["_id"]), 0)
        if row.get_selected() != cur:
            row.set_selected(cur)
        raised = [f"{q['name']} at {fspmod.level_label(q, fspmod.plan_level(st, q['_id'])[0])}" for q in plans
                  if (not self._fsp or q["_id"] != self._fsp["_id"]) and fspmod.plan_level(st, q["_id"])[0] > 1]
        row.set_subtitle(GLib.markup_escape_text("Also raised: " + ", ".join(raised)) if raised
                         else "Each plan keeps its own level")
        self._fsp_syncing = False

    def _fsp_switch_picked(self, i):
        if getattr(self, "_fsp_syncing", False):
            return
        plans = getattr(self, "_fsp_switch_plans", [])
        if not (0 <= i < len(plans)) or (self._fsp and plans[i]["_id"] == self._fsp["_id"]):
            return
        self.switch_plan(plans[i])

    def switch_plan(self, q, then=None):
        """Make q the active plan. The old plan keeps its level; q's comes back."""
        old = self._fsp
        st = fspmod.switch_active(self._fsp_state, q["_id"])
        try:
            fspmod.save_state(st)
        except OSError as e:
            self.alert("Not switched", str(e))
            return
        self._log(f"[fsp] active plan: {q['name']}" + (f" (was {old['name']})" if old else ""))
        self.plans_changed()
        lv = self._fsp_state["level"]
        msg = f"{q['name']} is the active plan · {fspmod.level_label(q, lv)}"
        if old:
            olv = fspmod.plan_level(self._fsp_state, old["_id"])[0]
            if olv > 1:
                msg += f" · {old['name']} stays at {fspmod.level_label(old, olv)}"
        self.toast(msg)
        if then:
            then()

    def _fsp_drill(self, on):
        if getattr(self, "_fsp_syncing", False) or not self._fsp or on == self._fsp_state.get("drill"):
            return
        self._fsp_state = dict(self._fsp_state, drill=on)
        try:
            fspmod.save_state(self._fsp_state)
        except OSError:
            pass
        self._log(f"[fsp] drill {'on' if on else 'off'}")
        self._refresh_banner()

    def _emcon_names_changed(self):
        if not hasattr(self, "emcon_row"):
            return
        names = [f"{n} · {emcon.name(n)}" for n in (1, 2, 3, 4)]
        if names != getattr(self, "_emcon_names", None):
            self._emcon_names = names
            self._emcon_syncing = True
            self.emcon_row.set_model(Gtk.StringList.new(names))
            self.emcon_row.set_selected(self._emcon - 1)
            self._emcon_syncing = False
        self._update_status_line()

    def _build_plan_page(self):
        """Plan: your posture -- the family level and your status, check-ins and
        notices, EMCON, the comm plan in use and the next net, PACE."""
        page = Adw.PreferencesPage(vexpand=True)
        page.add(self._fsp_group())
        page.add(self._emcon_group())
        page.add(self._plan_group())
        page.add(self._pace_group())
        # Console: the next net on its own screen, and today's nets, above the settings
        import net_display_gtk
        self.net_display = net_display_gtk.NetDisplay(self)
        self._net_clamp = Adw.Clamp(maximum_size=1100, child=self.net_display.box, margin_top=12,
                                    margin_start=PAGE_PAD, margin_end=PAGE_PAD, margin_bottom=4, visible=False)
        self._plan_page = page
        self._net_clamp.set_valign(Gtk.Align.START)      # the net screen keeps its height
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=self._net_clamp,
                                visible=False)
        self._net_scroll = sw
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(sw)
        outer.append(page)
        return outer

    def apply_features(self):
        """Show or hide what Systems > Features switched (nothing is deleted)."""
        on = lambda k: features.on(self.cfg, k)       # noqa: E731
        self._fsp_load()
        for g in getattr(self, "mesh_groups", []):
            g.set_visible(on("mesh"))
        if hasattr(self, "vhf_grp"):
            self.vhf_grp.set_visible(on("vhf"))
        if hasattr(self, "band_btns"):
            self.band_btns["vhf"].get_parent().set_visible(on("vhf"))
            if not on("vhf") and getattr(self, "_band", "hf") == "vhf":
                self.set_msg_band("hf")
        for attr, key in (("attach_btn", "attachments"), ("new_msg_btn", "outside"),
                          ("other_apps_grp", "other_apps")):
            if hasattr(self, attr):
                getattr(self, attr).set_visible(on(key))
        if hasattr(self, "plan_grp"):
            self.plan_grp.set_visible(on("plans") or self._fsp is not None)
        self._refresh_pace_rows()
        self._fsp_refresh()
        self._refresh_plan_row(remind=False)
        if hasattr(self, "direct_toggle"):
            self._show_compose()

    # ------------------------------------------------- notices (level / status / replies)

    def _my_key(self):
        try:
            return keys.station_pub()
        except keys.KeyError_:
            return ""

    def _notice_stations(self):
        """Who a notice goes to: the stations in the plan's key list and this
        computer's field stations -- never this station or home."""
        mc = self.cfg["mercury"]
        me, home = (mc.get("mycall") or "").upper(), self._home().upper()
        calls = [k["call"] for k in (self._fsp or {}).get("keys") or []] + list(mc.get("field_stations") or [])
        out = []
        for c in calls:
            c = str(c).upper()
            if c and c not in (me, home) and c not in out:
                out.append(c)
        return out

    def _auto_route(self, st):
        return "direct" if st.upper() in self._direct_set() else "home"

    def _queue_to(self, body, category, stations, to_home=False, routes=None, extra=None, lat=None, lon=None,
                  acc=None):
        """Queue one report per station, and optionally one to home itself.
        routes: {station: 'direct' | 'home' | 'relay'}; a station not in it
        goes its Auto way (direct when set to Direct, else via home)."""
        mc = self.cfg["mercury"]
        home = self._home()
        relay_st = (mc.get("relay_station") or "").upper()
        how = []
        for st in list(stations) + ([None] if to_home else []):
            r = (routes or {}).get(st) or (self._auto_route(st) if st else "home")
            if r == "relay" and not relay_st:
                r = "home"
            go_direct = bool(st) and r == "direct"
            content = hf_mail.build_message(mc["mycall"], body, category=category, to=st, direct=go_direct,
                                            relay=relay_st if (st and r == "relay") else None, extra=extra,
                                            lat=lat, lon=lon, acc=acc,
                                            aprs_ok=hf_mail.aprs_ok(self.cfg) if lat is not None else None)
            peer = st if go_direct else relay_st if (st and r == "relay") else home
            self._ensure_peer(peer)
            path = hf_mail.queue_message(mc["outgoing_dir"], peer, content, mc["sent_dir"])
            try:
                hf_mail.save_sent_copy(mc["sent_dir"], path, content)
            except OSError as e:
                self._log(f"[ui] couldn't keep a copy for the message list: {e}")
            how.append(f"{st} direct" if go_direct else f"{st} via {peer}" if st else home)
        self._refresh_mail(scroll=True)
        return how

    def _send_notice(self, kind, stations, to_home=False, routes=None, **fields):
        """Build, sign and queue a notice. Returns the notice or None."""
        mc = self.cfg["mercury"]
        me = (mc.get("mycall") or "").upper()
        pub = self._my_key()
        if not me or not pub:
            self.alert("Can't sign", "Notices are signed with this station's key: set mercury.mycall, and "
                                     "install python3-cryptography if Systems > Station key says it's missing.")
            return None
        role = keys.role_in_plan(self._fsp, me, pub) if self._fsp else None
        try:
            body, n = notices.build(kind, me, self._notices, plan=self._fsp, role=role,
                                    drill=fields.pop("drill", self._fsp_state.get("drill", False)), **fields)
            how = self._queue_to(body, "notice", stations, to_home=to_home, routes=routes)
        except (notices.Bad, ValueError, keys.KeyError_) as e:
            self.alert("Notice not sent", str(e))
            return None
        notices.sent(self._notices, n, stations)
        self._notices_save()
        self._log(f"[notice] queued {notices.first_line(body)} -> {', '.join(how)}")
        return n

    def _notices_save(self):
        try:
            notices.save(self._notices)
        except OSError as e:
            self._log(f"[notice] couldn't save notices: {e}")
        self._refresh_banner()
        self._fsp_ui()

    def _note_notices(self, msgs, quiet):
        """Notices other stations sent: recorded, checked against the keys this
        station trusts, and put in front of you. Nothing applies by itself."""
        me = (self.cfg["mercury"].get("mycall") or "").upper()
        pub = self._my_key()
        new = []
        for x in msgs:
            body = x.get("body") or ""
            if notices.MARK not in body:
                continue
            got = notices.parse(body)
            if not got or got[0]["from"] == me:
                continue
            it = notices.note(self._notices, got[0], got[1], file=x.get("file", ""),
                              relayed_by=x.get("relayed_by", ""), my_pub=pub)
            if not it:
                continue
            n = it["n"]
            self._log(f"[notice] from {n['from']} ({it['trust']}): {notices.sentence(n, self._fsp)}")
            if n["kind"] == "reply":
                if not quiet:
                    self.toast(f"{n['from']} {n['answer']} your notice")
            elif n["kind"] == "checkin" and not n.get("help"):
                if not quiet:
                    self.toast(f"{n['from']} checked in")
            elif n["kind"] == "home":
                if not quiet and it["answer"] != "old":
                    sure = "" if notices.trusted_enough(it["trust"]) else " (unverified)"
                    self.toast(f"{n['from']} is answering as {n['home']}{sure}" if n["acting"]
                               else f"{n['from']} handed {n['home']} back")
            elif it["answer"] == "old":
                self._log(f"[notice] {it['id']} is older than one already seen from {n['from']} -- set aside")
            else:
                new.append(it)
        self._notices_save()
        if not new or not self._fsp:
            return
        if quiet:
            self.toast(f"{len(new)} notice{'s' if len(new) != 1 else ''} waiting -- tap the banner")
        else:
            for it in new:
                self._prompt_notice(it)

    def _prompt_notice(self, it):
        n, p = it["n"], self._fsp
        if not p:
            return
        st = self._fsp_state
        ok = notices.trusted_enough(it["trust"])
        head = ("DRILL · " if n["drill"] else "") + f"{n['from']}: "
        if n["kind"] == "level":
            head += notices.level_words(p, n["level"])
        elif n["kind"] == "checkin":
            head += "checked in -- NEEDS HELP" if n.get("help") else "checked in"
        else:
            head += "all clear" if n["status"] == 1 else f"status {notices.level_words(p, n['status'])}"
        other = next((q for q in self._fsps if n.get("plan") and n["plan"] != p["name"] and q["name"] == n["plan"]),
                     None)                             # the notice is for another plan of yours
        lines = [notices.sentence(n, other or p), "",
                 f"{notices.TRUST_TEXT[it['trust']]} · sent {notices.age_text(n['t'])}"
                 + (f" · via {it['via']}" if it.get("via") else "")]
        if n.get("plan") and n["plan"] != p["name"]:
            if other:
                lines.append(f"For your plan \"{other['name']}\" -- not the active one (\"{p['name']}\").")
            else:
                lines.append(f"For their plan \"{n['plan']}\" -- yours is \"{p['name']}\". Levels match by number.")
        if other and n["kind"] == "level":
            head = ("DRILL · " if n["drill"] else "") + f"{n['from']}: " \
                + notices.level_words(other, n["level"]) + f" -- {other['name']}"
            olv = fspmod.plan_level(st, other["_id"])[0]
            lines.append(f"{other['name']} is at {fspmod.level_label(other, olv)}.")
            resp = [("later", "Not now", None), ("holding", "Hold", None)]
            if n["level"] != olv:
                resp.append(("accepted", f"Accept for {other['name']}", "suggested" if ok else "destructive"))
            resp.append(("switch", f"Switch to {other['name']}" + (" and accept" if n["level"] != olv else ""),
                         "suggested" if ok else None))

            def done_other(rid):
                if rid == "later":
                    return
                if rid == "switch":
                    self.switch_plan(other, then=lambda: self._answer_notice(
                        it, "accepted" if n["level"] != olv else "seen", n["level"] if n["level"] != olv else None))
                    return
                self._answer_notice(it, rid, n["level"] if rid == "accepted" else None, plan=other)
            self.ask(head, "\n".join(lines), done_other, resp, default="later" if not ok else resp[-1][0])
            return
        if n["kind"] == "level":
            lines.append(f"You're at {fspmod.level_label(p, st['level'])}.")
        if self._emcon >= 3:
            lines.append(f"Your answer waits in the outbox at {emcon.label(self._emcon)}.")
        target = n["level"] if n["kind"] == "level" else n.get("recommend") if isinstance(n.get("recommend"), int) \
            else None
        resp = [("later", "Not now", None)]
        if n["kind"] == "level":
            resp.append(("holding", "Hold", None))
        else:
            resp.append(("seen", "Seen", None))
        if target and target != st["level"]:
            label = f"Go to {fspmod.level_label(p, target)}" if n["kind"] == "status" else "Accept"
            resp.append(("accepted", label + ("" if ok else " anyway"), "suggested" if ok else "destructive"))
        elif n["kind"] == "level":
            resp.append(("accepted", "Accept", "suggested" if ok else None))

        def done(rid):
            if rid == "later":
                return
            self._answer_notice(it, rid, target if rid == "accepted" else None)
        self.ask(head, "\n".join(lines), done, resp, default="later" if not ok else resp[-1][0])

    def _answer_notice(self, it, ans, level=None, plan=None):
        n = it["n"]
        notices.answer(self._notices, it["id"], ans)
        self._notices_save()
        self._log(f"[notice] {it['id']}: {ans}")
        if level and plan and (not self._fsp or plan["_id"] != self._fsp["_id"]):
            # another of your plans: its level changes, the active plan's doesn't
            self._fsp_state = fspmod.set_level_of(self._fsp_state, plan["_id"], level, by=n["from"])
            fspmod.save_state(self._fsp_state)
            self._log(f"[fsp] {plan['name']} level -> {fspmod.level_label(plan, level)} (not the active plan)")
            self.toast(f"{plan['name']} now at {fspmod.level_label(plan, level)} -- switch to it on the Plan &amp; Nets page")
            self._fsp_ui()
            level = None
        elif level and level != self._fsp_state["level"]:
            old = self._fsp_state
            self._fsp_set_state(fspmod.set_level(old, level, by=n["from"]), old, "level")
        if notices.trusted_enough(it["trust"]):
            lv = n["level"] if n["kind"] == "level" else n["status"]
            what = "all clear" if n["kind"] == "status" and lv == 1 else notices.level_words(plan or self._fsp, lv)
            self._send_notice("reply", [n["from"]], answer=ans, ref=it["id"], drill=n["drill"],
                              about=f"{what} from {n['from']}")

    def compose_notice(self, kind="status"):
        """Send a level change or this station's status to the other stations."""
        p, st = self._fsp, self._fsp_state
        if not p:
            self.alert("No security plan", "Import or choose a security plan first (Plans…).")
            return
        stations = self._notice_stations()
        names = [f"{lv['n']} · {lv['name']} -- {lv['meaning']}" for lv in p["levels"]]
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        what = Adw.ComboRow(title="Notice", model=Gtk.StringList.new(
            [f"Plan level ({p['scale']['title']})", "My status", "All clear (my status back to 1)"]))
        what.set_selected({"level": 0, "status": 1, "clear": 2}.get(kind, 1))
        lvl = Adw.ComboRow(title="Level", model=Gtk.StringList.new(names))
        rec = Adw.ComboRow(title="Recommend to them", model=Gtk.StringList.new(
            ["Hold your level"] + [f"Go to {fspmod.level_label(p, i)}" for i in (2, 3)]))
        note = Adw.EntryRow(title="Note (optional, plain words -- never an address)")
        g = (self.systems.gps or {}).get("grid")
        grid = Adw.SwitchRow(title="Add my grid square", subtitle=g or "No GPS fix", active=False)
        grid.set_sensitive(bool(g))
        drill = Adw.SwitchRow(title="Drill", subtitle="Marked DRILL everywhere: practice, not real",
                              active=st.get("drill", False))
        home = Adw.SwitchRow(title=f"Also tell home ({self._home()})", subtitle="Shows on HF Desk", active=True)
        for r in (what, lvl, rec, note, grid, drill, home):
            lb.append(r)
        route_rows = self._route_rows(stations)
        for _st, row, _opts in route_rows:
            lb.append(row)

        def sync(*_a):
            k = what.get_selected()
            lvl.set_visible(k != 2)
            rec.set_visible(k == 1)
            grid.set_visible(k == 1)
            lvl.set_selected((st["level"] if k == 0 else max(st["status"], 2 if k == 1 else 1)) - 1)
        what.connect("notify::selected", sync)
        sync()

        def done(rid):
            if rid != "send":
                return
            k = ("level", "status", "clear")[what.get_selected()]
            fields = {"note": note.get_text().strip(), "drill": drill.get_active()}
            chosen = {st: opts[row.get_selected()] for st, row, opts in route_rows}
            stations_ = [st for st, r in chosen.items() if r != "skip"]
            routes = {st: r for st, r in chosen.items() if r not in ("skip", "auto")}
            if not stations_ and not home.get_active():
                self.alert("Nobody to send to", "Pick at least one station, or tell home.")
                return
            old = self._fsp_state
            if drill.get_active() != old.get("drill", False):
                self._fsp_state = dict(old, drill=drill.get_active())
            if k == "level":
                n_ = lvl.get_selected() + 1
                sent = self._send_notice("level", stations_, to_home=home.get_active(), routes=routes,
                                         level=n_, **fields)
                if sent and n_ != old["level"]:
                    self._fsp_set_state(fspmod.set_level(self._fsp_state, n_, by=sent["from"]), old, "level")
            else:
                s_ = 1 if k == "clear" else lvl.get_selected() + 1
                r = rec.get_selected()
                if k == "status":
                    fields["recommend"] = "hold" if r == 0 else r + 1
                    if grid.get_active() and g:
                        fields["grid"] = g
                sent = self._send_notice("status", stations_, to_home=home.get_active(), routes=routes,
                                         status=s_, **fields)
                if sent and s_ != old["status"]:
                    self._fsp_set_state(fspmod.set_status(self._fsp_state, s_), old, "status")
            if sent:
                fspmod.save_state(self._fsp_state)
                self._refresh_banner()
                self.toast("Notice queued" + (f" -- waits at {emcon.label(self._emcon)}" if self._emcon >= 3 else ""))
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=520, child=lb)
        self.ask("Send a notice", "Signed, plain on the air. Pick who gets it and how. Each station decides "
                                  "for itself and answers.",
                 done, [("cancel", "Cancel", None), ("send", "Send", "suggested")], default="send", extra=sc)

    def _route_rows(self, stations):
        """One row per station: whether it gets this, and how it goes.
        [(station, ComboRow, [choice keys])]"""
        mc = self.cfg["mercury"]
        home = self._home()
        relay_st = (mc.get("relay_station") or "").upper() if features.on(self.cfg, "relay") else ""
        out = []
        for st in stations:
            auto = self._auto_route(st)
            opts = ["auto", "skip"]
            names = [f"Auto ({'direct' if auto == 'direct' else 'via ' + home})", "Don't send"]
            if features.on(self.cfg, "direct"):
                opts.append("direct")
                names.append("Direct")
            opts.append("home")
            names.append(f"Via {home}")
            if relay_st and relay_st != st.upper():
                opts.append("relay")
                names.append(f"Via {relay_st} (relay)")
            nick = (mc.get("station_names") or {}).get(st) or (mc.get("station_names") or {}).get(st.upper())
            row = Adw.ComboRow(title=GLib.markup_escape_text(f"{nick} ({st})" if nick else st),
                               subtitle="Gets it · how it goes", model=Gtk.StringList.new(names))
            out.append((st, row, opts))
        return out

    def show_outbox(self):
        """What's waiting to go out: re-route or delete each one."""
        mc = self.cfg["mercury"]
        home = self._home()
        items = outbox.items(mc["outgoing_dir"], hf_mail.all_peers(mc), home)
        held = outbox.held_items(mc, home)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        # Dec 20: encrypted-only mail apart, in amber -- what waits for an encrypted link isn't "going out"
        import mercury_crypto
        every = mercury_crypto.settings(self.cfg)["mode"] == "required"
        if held:
            outer.append(Gtk.Label(label="- WAITING FOR AN ENCRYPTED LINK -", xalign=0,
                                   css_classes=["rig-caption", "amber"]))
            hl = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list", "outbox-held"])
            for it in held:
                hl.append(self._outbox_held_row(it))
            outer.append(hl)
        if every:
            # Dec 20: on ENCRYPTED ONLY the outbox itself only empties onto encrypted links -- say so, in amber,
            # so it doesn't read as the ordinary clear outbox
            outer.append(Gtk.Label(label="- GOING OUT · ENCRYPTED LINKS ONLY -", xalign=0,
                                   css_classes=["rig-caption", "amber"]))
            outer.append(Gtk.Label(label="ENCRYPTED ONLY: Mercury refuses links in the clear, so everything here "
                                         "goes out encrypted.", xalign=0, wrap=True, max_width_chars=44,
                                   css_classes=["dim-label", "caption"]))
        elif held:
            outer.append(Gtk.Label(label="- GOING OUT -", xalign=0, css_classes=["rig-caption"]))
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        if every:
            lb.add_css_class("outbox-enc")
        outer.append(lb)
        if not items:
            lb.append(Adw.ActionRow(title="Nothing waiting" if not held else "Nothing else waiting"))
        link = (getattr(self, "_link_peer", None) or "").upper() if self._link_state in ("connected", "calling") else ""
        for it in items:
            mins = int(it["age"] // 60)
            age = f"{mins} min" if mins < 120 else f"{mins // 60} h"
            who = f"to {it['to']} · {it['how']}" if it["to"] else it["how"]
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=10, margin_bottom=10,
                          margin_start=12, margin_end=12)
            title = Gtk.Label(label=it["summary"], xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
            sub = Gtk.Label(label=f"{who} · waiting {age}" + (" · going out now" if it["peer"] == link else ""),
                            xalign=0, wrap=True)
            sub.add_css_class("dim-label")
            sub.add_css_class("caption")
            if it.get("enc_only"):                 # released for an encrypted link, or ENCRYPTED ONLY
                top = Gtk.Box(spacing=8)
                title.set_hexpand(True)
                top.append(title)
                top.append(Gtk.Label(label="ENC ONLY", css_classes=["rig-tag", "lit-amber", "small-tag"], valign=Gtk.Align.START))
                box.append(top)
            else:
                box.append(title)
            box.append(sub)
            acts = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=6,
                               max_children_per_line=4, homogeneous=False)
            for route, label, peer in outbox.choices(it, mc.get("mycall"), home, mc.get("relay_station")
                                                     if features.on(self.cfg, "relay") else "",
                                                     direct_ok=features.on(self.cfg, "direct")):
                b = Gtk.Button(label=label)
                b.add_css_class("pill")
                b.connect("clicked", lambda _b, it=it, route=route, peer=peer: self._outbox_move(it, route, peer))
                acts.append(b)
            d = Gtk.Button(label="Delete")
            d.add_css_class("pill")
            d.add_css_class("destructive-action")
            d.connect("clicked", lambda _b, it=it: self._outbox_delete(it))
            acts.append(d)
            box.append(acts)
            row = Gtk.ListBoxRow(activatable=False, child=box)
            lb.append(row)
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=520, child=outer,
                                hscrollbar_policy=Gtk.PolicyType.NEVER)      # wraps, never scrolls sideways
        self._outbox_dialog = self.ask(f"Outbox ({len(items) + len(held)})",
                                       "Oldest first. Re-route sends the same message another way; delete takes it "
                                       "out for good." + (" Encrypted-only messages wait apart, in amber, until a "
                                                          "link with their station comes up encrypted." if held else ""),
                                       lambda _r: None, [("close", "Close", "suggested")], default="close", extra=sc)

    def _outbox_held_row(self, it):
        """One encrypted-only message waiting: Call again, Send in the clear… (asks), Delete."""
        mins = int(it["age"] // 60)
        age = f"{mins} min" if mins < 120 else f"{mins // 60} h"
        who = f"to {it['to']} · {it['how']}" if it["to"] else it["how"]
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=10, margin_bottom=10,
                      margin_start=12, margin_end=12)
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=it["summary"], xalign=0, wrap=True, hexpand=True, wrap_mode=Pango.WrapMode.WORD_CHAR))
        top.append(Gtk.Image(icon_name="ogc-lock-symbolic", css_classes=["held-lock"], valign=Gtk.Align.START))
        box.append(top)
        sub = Gtk.Label(label=f"{who} · held {age} · goes only on an encrypted link with {it['peer']}", xalign=0,
                        wrap=True, css_classes=["dim-label", "caption"])
        box.append(sub)
        acts = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=6,
                           max_children_per_line=4, homogeneous=False)
        x = {"file": it["name"]}

        def call():
            self._enc_call_again(x)
            self._outbox_reopen()

        def clear():                             # its own question; the outbox closes under it
            self._outbox_close()
            self._enc_send_clear(x)
        for label, fn, cls in (("Call again", call, None), ("Send in the clear…", clear, None),
                               ("Delete", lambda: self._outbox_delete(it), "destructive-action")):
            b = Gtk.Button(label=label, css_classes=["pill"] + ([cls] if cls else []))
            b.connect("clicked", lambda _b, fn=fn: fn())
            acts.append(b)
        box.append(acts)
        return Gtk.ListBoxRow(activatable=False, child=box, css_classes=["held-row"])

    def _outbox_close(self):
        d = getattr(self, "_outbox_dialog", None)
        if d is not None:
            try:
                d.force_close() if hasattr(d, "force_close") else d.close()
            except Exception:
                pass

    def _outbox_reopen(self):
        self._outbox_close()
        self._mail_sig = None
        self._refresh_mail()
        self.show_outbox()

    def _outbox_busy(self, it):
        link = (getattr(self, "_link_peer", None) or "").upper()
        return self._link_state in ("connected", "calling") and it["peer"] == link

    def _outbox_move(self, it, route, peer):
        mc = self.cfg["mercury"]

        def go():
            try:
                new = outbox.move(it, route, peer, mc["outgoing_dir"], mc["sent_dir"])
            except OSError as e:
                self.alert("Not moved", str(e))
                return
            self._ensure_peer(peer)
            self._log(f"[outbox] {it['name']}: {it['how']} -> {route} {peer} ({new})")
            self.toast(f"Now going {'direct to ' + peer if route == 'direct' else 'via ' + peer}")
            self._outbox_reopen()
        if self._outbox_busy(it):
            self.confirm("It may be going out right now", f"Linked with {it['peer']}: it may already be on its "
                         "way. Send it another way too?", go, yes="Re-route")
        else:
            go()

    def _outbox_delete(self, it):
        mc = self.cfg["mercury"]

        def go():
            outbox.delete(it, mc["sent_dir"])
            self._log(f"[outbox] deleted {it['name']} ({it['how']})")
            self.toast("Deleted")
            self._outbox_reopen()
        busy = " It may be going out right now -- it could still arrive." if self._outbox_busy(it) else ""
        self.confirm("Delete this message?", f"\"{it['summary']}\" -- {it['how']}.{busy}", go,
                     yes="Delete", destructive=True)

    def show_notices(self):
        p = self._fsp
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        items = list(reversed(self._notices["items"]))[:40]
        if not items:
            lb.append(Adw.ActionRow(title="No notices yet"))
        for it in items:
            n = it["n"]
            if it["dir"] == "out":
                ans = ", ".join(f"{c} {a}" for c, a in (it.get("answers") or {}).items()) or "no answers yet"
                sub = f"→ sent {notices.age_text(it['at'])} to {', '.join(it.get('to') or []) or 'home'}"
                if n["kind"] in ("level", "status"):
                    sub += f" · {ans}"
            else:
                a = it.get("answer")
                state = "waiting for you" if a is None else "set aside (older)" if a == "old" else \
                    "" if a == "-" else a
                sub = f"← {notices.age_text(n['t'])} · {notices.TRUST_TEXT[it['trust']]}" + (f" · {state}" if state else "")
                if p and notices.plan_behind(n, p["version"], p["name"]):
                    sub += f" · their plan v{n['pv']}, yours v{p['version']}"
            r = Adw.ActionRow(title=GLib.markup_escape_text(notices.sentence(n, p)),
                              subtitle=GLib.markup_escape_text(sub))
            r.set_title_lines(3)
            if it["dir"] == "out" and n["kind"] in ("level", "status") and it.get("to"):
                rb = Gtk.Button(label="Report", valign=Gtk.Align.CENTER)
                rb.connect("clicked", lambda _b, it=it: self.show_report(it["id"]))
                r.add_suffix(rb)
            if it["dir"] == "in" and it.get("answer") is None and n["kind"] in ("level", "status", "checkin") and p:
                b = Gtk.Button(label="Answer", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, it=it: self._prompt_notice(it))
                r.add_suffix(b)
            lb.append(r)
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=480, child=lb)
        self.ask("Notices", "Level changes and station statuses, and the answers to them.",
                 lambda rid: rid == "send" and self.compose_notice(),
                 [("close", "Close", None), ("send", "Send a notice…", "suggested")], default="close", extra=sc)

    # ------------------------------------------------- check-ins

    def _checkin_interval(self):
        """Minutes between check-ins for this station now (the plan's level,
        or its own status if that's higher); 0 when there's none."""
        p, st = self._fsp, self._fsp_state
        if not p:
            return 0
        return fspmod.checkin_minutes(p, max(st["level"], st["status"]))

    def _checkin_due(self):
        """When the next check-in is due (epoch), or None."""
        mins = self._checkin_interval()
        if not mins:
            return None
        st = self._fsp_state
        return max(st.get("checkin_at") or 0, st.get("level_at") or 0, st.get("status_at") or 0) + mins * 60

    def _checkin_text(self):
        st = self._fsp_state
        last = st.get("checkin_at")
        parts = []
        due = self._checkin_due()
        if due:
            late = time.time() > due
            parts.append(("Due now" if late else "Next due ") + ("" if late else datetime.fromtimestamp(due)
                                                                 .strftime("%H:%M")))
            parts.append(f"every {self._checkin_interval()} min at this level")
        else:
            parts.append("No check-ins at this level")
        if last:
            parts.append("last " + datetime.fromtimestamp(last).strftime("%a %H:%M"))
        return " · ".join(parts)

    def check_in(self, options=False, help_=False):
        """One tap: 'checked in · OK' to home. … : need help, grid square,
        and which stations get it."""
        p = self._fsp
        if not p:
            self.alert("No security plan", "Import or choose a security plan first (Plans…).")
            return
        if not options:
            self._send_checkin(help_, None, "", [], True, None)
            return
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        how = Adw.ComboRow(title="How it is", model=Gtk.StringList.new(["OK", "NEED HELP"]))
        how.set_selected(1 if help_ else 0)
        note = Adw.EntryRow(title="Note (optional, plain words -- never an address)")
        g = (self.systems.gps or {}).get("grid")
        grid = Adw.SwitchRow(title="Add my grid square", subtitle=g or "No GPS fix", active=False)
        grid.set_sensitive(bool(g))
        home = Adw.SwitchRow(title=f"To home ({self._home()})", subtitle="Shows on HBlinkX", active=True)
        for r in (how, note, grid, home):
            lb.append(r)
        route_rows = self._route_rows(self._notice_stations())
        for _st, row, _o in route_rows:
            row.set_selected(1)                     # stations: "Don't send" unless picked
            lb.append(row)
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=520, child=lb)

        def done(rid):
            if rid != "send":
                return
            chosen = {st: opts[row.get_selected()] for st, row, opts in route_rows}
            stations = [st for st, r in chosen.items() if r != "skip"]
            routes = {st: r for st, r in chosen.items() if r not in ("skip", "auto")}
            if not stations and not home.get_active():
                self.alert("Nobody to send to", "Turn on home, or pick a station.")
                return
            self._send_checkin(how.get_selected() == 1, g if grid.get_active() else None, note.get_text().strip(),
                               stations, home.get_active(), routes)
        self.ask("Check in", "Name, where you are (if you choose), OK or need help.", done,
                 [("cancel", "Cancel", None), ("send", "Check in", "suggested")], default="send", extra=sc)

    def _send_checkin(self, help_, grid, note, stations, to_home, routes):
        st = self._fsp_state
        fields = {"status": st["status"], "note": note}
        if help_:
            fields["help"] = True
        if grid:
            fields["grid"] = grid
        sent = self._send_notice("checkin", stations, to_home=to_home, routes=routes, **fields)
        if not sent:
            return
        self._fsp_state = dict(self._fsp_state, checkin_at=time.time())
        self._checkin_snooze = 0
        try:
            fspmod.save_state(self._fsp_state)
        except OSError:
            pass
        self._fsp_ui()
        self.toast(("Help call" if help_ else "Check-in") + " queued"
                   + (f" -- waits at {emcon.label(self._emcon)}" if self._emcon >= 3 else ""))

    def _checkin_tick(self):
        """Every minute: remind when a check-in is due (snooze 15 min)."""
        if self._quitting:
            return False
        if hasattr(self, "fsp_checkin_row") and self._fsp:
            self.fsp_checkin_row.set_subtitle(GLib.markup_escape_text(self._checkin_text()))
            due = self._checkin_due()
            now = time.time()
            if due and now >= due and now >= getattr(self, "_checkin_snooze", 0) and not getattr(self, "_checkin_asking", False):
                self._checkin_asking = True
                lv = fspmod.level(self._fsp, max(self._fsp_state["level"], self._fsp_state["status"]))
                quiet = f"\n\nAt {emcon.label(self._emcon)} it waits in the outbox until you Send now." \
                    if self._emcon >= 3 else ""

                def done(rid):
                    self._checkin_asking = False
                    if rid == "later":
                        self._checkin_snooze = time.time() + 15 * 60
                    elif rid == "ok":
                        self.check_in()
                    elif rid == "help":
                        self.check_in(options=True, help_=True)
                self.ask("Check-in due", (lv.get("checkins") or "Time to check in.") + quiet, done,
                         [("later", "In 15 min", None), ("help", "Need help…", "destructive"),
                          ("ok", "Check in · OK", "suggested")], default="ok")
        return True

    def show_report(self, item_id):
        """Who answered a notice this station sent, and how long it took."""
        r = notices.report(self._notices, item_id, plan=self._fsp)
        if not r:
            return
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        for row in r["rows"]:
            m, s_ = divmod(row["after_s"], 60)
            lb.append(Adw.ActionRow(title=row["call"], subtitle=f"{row['answer']} after {m} min {s_:02d} s"))
        for c in r["missing"]:
            lb.append(Adw.ActionRow(title=c, subtitle="no answer yet"))
        text = notices.report_text(r)

        def done(rid):
            if rid == "copy":
                Gdk.Display.get_default().get_clipboard().set(text)
                self.toast("Report copied")
                self._log("[notice] " + text.replace("\n", " | "))
        self.ask(("Drill report" if r["drill"] else "Report"), r["what"], done,
                 [("close", "Close", None), ("copy", "Copy", "suggested")], default="close", extra=lb)

    # ------------------------------------------------- EMCON

    def _emcon_group(self):
        g = Adw.PreferencesGroup(title="EMCON", description="How much this station transmits")
        names = [f"{n} · {emcon.name(n)}" for n in (1, 2, 3, 4)]
        self.emcon_row = Adw.ComboRow(title="Level", model=Gtk.StringList.new(names))
        self.emcon_row.set_selected(self._emcon - 1)
        self.emcon_row.connect("notify::selected", lambda r, _p: self.set_emcon(r.get_selected() + 1))
        g.add(self.emcon_row)
        self.emcon_desc = wrap_label(emcon.LEVELS[self._emcon][1])
        self.emcon_desc.add_css_class("dimmed")
        self.emcon_desc.set_margin_top(6)
        g.add(self.emcon_desc)
        self.emcon_send = button("Send now", self.emcon_send_now, "suggested-action pill",
                                 tooltip="Send what's in the outbox in one session, then quiet again",
                                 icon="mail-send-symbolic")
        self.emcon_send.set_halign(Gtk.Align.START)
        self.emcon_send.set_margin_top(8)
        g.add(self.emcon_send)
        self._emcon_ui()
        return g

    def _emcon_ui(self):
        if not hasattr(self, "emcon_row"):
            return
        self._emcon_syncing = True
        self.emcon_row.set_selected(self._emcon - 1)
        self._emcon_syncing = False
        self.emcon_desc.set_label(emcon.LEVELS[self._emcon][1])
        self.emcon_send.set_visible(self._emcon == 3)
        self.emcon_send.set_sensitive(self._burst is None)
        self._update_status_line()

    def set_emcon(self, n):
        if getattr(self, "_emcon_syncing", False) or n == self._emcon:
            return
        if n < self._emcon:
            def go():
                self._apply_emcon(n)
            self.confirm(f"Lower to {emcon.label(n)}?",
                         emcon.LEVELS[n][1] + " OffGrid may start transmitting on its own again.",
                         go, yes="Lower it")
            self._emcon_ui()              # snap back until confirmed
            return
        self._apply_emcon(n)

    def _apply_emcon(self, n):
        old, self._emcon = self._emcon, n
        self.cfg["emcon"] = n
        cfgmod.save_config(self.cfg, changed=["emcon"])
        self._log(f"[emcon] {emcon.label(old)} -> {emcon.label(n)}")
        stopped = []
        if not emcon.allows(n, "hf"):
            if self.stack.pat_running:
                self._stop_pat_now(" (EMCON 4)")
                stopped.append("Pat")
            if self._lent:
                self._end_lend(stop_rig=True)
                stopped.append("other apps' rig control")
            if self.stack.mercury_running or self.stack.modem73_running:
                self.hf_off()
                stopped.append("HF")
        elif not emcon.allows(n, "reticulum_hf") and self.stack.modem73_running:
            self.hf_off()
            stopped.append("Reticulum on HF")
        if not emcon.allows(n, "mail_auto") and self.stack.connector_running and self._burst is None:
            ok, _m = self.stack.pause_mail()
            if ok:
                self._set_mail_link("paused", "MAIL HELD (EMCON)")
                stopped.append("mail (held in the outbox)")
        if not emcon.allows(n, "tnc") and (self.anytone.is_bound() or self.aprs_link):
            self._aprs_wanted = False                     # EMCON took it -- don't bring it back by itself
            self._aprs_stop()
            self.disconnect_anytone()
            stopped.append("the TNC")
        if emcon.allows(n, "mail_auto") and not emcon.allows(old, "mail_auto") and self.stack.mail_paused \
                and not self.stack.pat_running:
            self._resume_mail_now(f" ({emcon.label(n)})")
        self._burst = None
        if getattr(self, "_vhf_mode", "off") == "mesh" or self.cfg.get("mesh_hold"):
            self._mesh_settle()                     # EMCON 2+ on MESH: nothing goes out by itself
        if hasattr(self, "_uvpro_settle_soon"):
            self._uvpro_settle_soon()               # the UV-PRO's own location sharing follows EMCON
        self.toast(emcon.label(n) + (f" -- stopped {', '.join(stopped)}" if stopped else ""))
        self._update_hf_selector()
        self._update_pause_button()
        self._emcon_ui()

    def emcon_send_now(self):
        """EMCON 3: one session with home for what's in the outbox, then quiet."""
        if not emcon.allows(self._emcon, "mail_manual"):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, "mail_manual"))
            return
        self._burst, self._burst_linked = time.monotonic(), False
        if not self.stack.mercury_running:
            self.start_mercury()
        elif not self.stack.connector_running:
            self._resume_mail_now(" (Send now)")
        self._log("[emcon] Send now: one session, then quiet")
        self._emcon_ui()

    def _emcon_tick(self):
        """While a Send now session runs: once it has talked to home and the
        outbox is empty (or 10 minutes pass), hold mail again."""
        if emcon.allows(self._emcon, "mail_auto"):
            self._burst = None
            return
        if self._burst is None:
            if self.stack.connector_running and not self._hf_busy:
                self._burst, self._burst_linked = time.monotonic(), False   # started some other way
            return
        if self._link_state == "connected":
            self._burst_linked = True
        done = self._burst_linked and self._link_state not in ("connected", "calling") and not self._outbox_n
        if done or time.monotonic() - self._burst > 600:
            if self.stack.connector_running:
                ok, _m = self.stack.pause_mail()
                if ok:
                    self._set_mail_link("paused", "MAIL HELD (EMCON)")
            self._log("[emcon] session over -- quiet again" + ("" if done else " (10 min limit)"))
            self.toast("Sent -- quiet again" if done else "10 minutes up -- quiet again; mail left waits")
            self._burst = None
            self._update_pause_button()
            self._emcon_ui()

    # ------------------------------------------------- location, templates, comm plans

    def _location_line(self):
        level = (self.cfg.get("gps") or {}).get("loc_outside") or "off"
        return gps_clock.location_line(level if level != "off" else "grid", self.systems.gps)

    def reset_location_pins(self):
        """Back to the usual (Systems > GPS) after a message; greyed out without a fix."""
        gc = self.cfg.get("gps") or {}
        has = bool(self.systems.grid())
        self._loc_once = None
        if hasattr(self, "gps_toggle"):
            self.gps_toggle.set_active(has and (gc.get("loc_hf") or "exact") != "off")
            self.gps_toggle.set_tooltip_text("Location with this message (Systems > GPS sets the usual)")
            self.gps_toggle.set_sensitive(has)
        if hasattr(self, "cc_pin"):
            self.cc_pin.set_active(has and (gc.get("loc_outside") or "off") != "off")
            self.cc_pin.set_sensitive(has)

    def _templates_button(self, entry):
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=6, margin_bottom=6,
                      margin_start=6, margin_end=6)
        pop.set_child(box)

        def fill_menu(*_a):
            child = box.get_first_child()
            while child:
                nxt = child.get_next_sibling()
                box.remove(child)
                child = nxt
            for t in comm_plans.templates(getattr(self, "_plans", [])):
                b = Gtk.Button(label=t["name"] + (f"  ·  {t['plan']}" if t["plan"] else ""))
                b.add_css_class("flat")
                b.get_child().set_xalign(0)
                b.connect("clicked", lambda _b, t=t: (entry.set_text(self._fill_template(t["text"])),
                                                      entry.grab_focus(), entry.set_position(-1), pop.popdown()))
                box.append(b)
        pop.connect("show", fill_menu)
        mb = Gtk.MenuButton(icon_name="document-new-symbolic", popover=pop, tooltip_text="Templates",
                            direction=Gtk.ArrowType.UP)
        return mb

    def _fill_template(self, text):
        g = self.systems.gps or {}
        now = datetime.now(timezone.utc)
        latlon = f"{g['lat']:.4f} {g['lon']:.4f}" if g.get("lat") is not None else ""
        bat = self.battery_label.get_label().replace("battery ", "") if self.battery_box.get_visible() else ""
        return comm_plans.fill(text, call=self.cfg["mercury"].get("mycall") or self.cfg.get("callsign", ""),
                               time=now.strftime("%H%M"), date=now.strftime("%Y-%m-%d"),
                               grid=g.get("grid", ""), latlon=latlon, battery=bat)

    def open_plans(self):
        import plans_gtk
        self._plans_win = plans_gtk.PlansWindow(self)

    def plans_changed(self):
        self._plans = comm_plans.load_all()
        self._pace = comm_plans.load_pace()
        self._fsp_load()
        self._fsp_refresh()
        self._refresh_plan_row()
        self._refresh_pace_rows()
        nd = getattr(self, "net_display", None)
        if nd is not None:                       # the net screen, Today and NETS at once, not on the next tick
            nd.cards.render()
            nd.render()

    def _plan_group(self):
        g = Adw.PreferencesGroup(title="Comm plan")
        b = Gtk.Button(label="Plans…", valign=Gtk.Align.CENTER)
        b.add_css_class("flat")
        b.connect("clicked", lambda _b: self.open_plans())
        g.set_header_suffix(b)
        self.plan_row = Adw.ActionRow(title="No comm plan switched on",
                                      subtitle="Plans…: import one or make your own")
        self.plan_go = Gtk.Button(label="Go", valign=Gtk.Align.CENTER, visible=False)
        self.plan_go.add_css_class("suggested-action")
        self.plan_go.connect("clicked", lambda _b: self._net_go(self._next_net))
        self.plan_row.add_suffix(self.plan_go)
        g.add(self.plan_row)
        self._next_net = None
        self._reminded = set()
        self._plans, self._pace = comm_plans.load_all(), comm_plans.load_pace()
        self.plan_grp = g
        self._refresh_plan_row(remind=False)       # the window isn't built yet: no dialogs, no log
        GLib.idle_add(lambda: (self._refresh_plan_row(), False)[1])
        return g

    def _pace_group(self):
        self.pace_grp = Adw.PreferencesGroup(title="PACE", description="How to reach people, in order")
        self._pace_rows = []
        return self.pace_grp

    def _refresh_pace_rows(self):
        if not hasattr(self, "pace_grp"):
            return
        for r in self._pace_rows:
            self.pace_grp.remove(r)
        self._pace_rows = []
        self.pace_grp.set_visible(bool(self._pace) and features.on(self.cfg, "plans"))
        for s in self._pace:
            r = Adw.ActionRow(title=f"{comm_plans.PACE_NAMES[s['level']]}: {s['title']}", subtitle=s["note"])
            if s["action"]["type"] != "none":
                b = Gtk.Button(label="Go", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, s=s: self._pace_go(s))
                r.add_suffix(b)
            self.pace_grp.add(r)
            self._pace_rows.append(r)

    def _refresh_plan_row(self, remind=True):
        if not hasattr(self, "plan_row"):
            return
        plans, level = self._net_plans()
        group = comm_plans.next_windows(plans, level=level)
        self._next_group = group
        pick = getattr(self, "_net_pick", None)
        nw = next((x for x in group if comm_plans.window_key(x) == pick), group[0] if group else None)
        self._next_net = nw
        self._due_reminders(plans, level, remind)
        if not nw:
            on = any(p.get("enabled") for p in plans)
            self.plan_row.set_title("No nets coming up" if on else "No comm plan switched on")
            self.plan_row.set_subtitle("" if on else "Plans…: import one or make your own")
            self.plan_go.set_visible(False)
            return
        self.plan_row.set_title(("On now: " if nw["live"] else "Next: ") + nw["net"]["name"])
        groups = " ".join(nw["net"].get("groups") or [])
        self.plan_row.set_subtitle(comm_plans.describe_window(nw) + (f" · {groups}" if groups else ""))
        self.plan_go.set_visible(bool(nw["net"].get("freq_mhz")))

    def _due_reminders(self, plans, level, remind=True):
        """Every net's reminder, not just the one on the screen: nets that start together come in
        one box with a Go for each (security plan's first). Once per window."""
        if not (remind and hasattr(self, "log_buf")):
            return
        import net_display_gtk
        extra = {k: net_display_gtk.REMIND_MIN for k in getattr(self, "_remind_me", set())}
        now = datetime.now(timezone.utc)
        for grp in comm_plans.due_reminders(plans, now=now, level=level, extra=extra):
            # remembered with what it overlapped: a net edited to overlap (or not) reminds again with the
            # new picture, without a restart (Dec 20: the old box stood until OffGrid restarted)
            for x in grp:
                x["_with"] = tuple(sorted(comm_plans.window_key(y) for y in comm_plans.overlapping(x, plans, now, level)))
            if all((comm_plans.window_key(x), x["end"], x["_with"]) in self._reminded for x in grp):
                continue
            for x in grp:
                self._reminded.add((comm_plans.window_key(x), x["end"], x["_with"]))
            mins = int((grp[0]["start"] - now).total_seconds() / 60)
            names = " and ".join(x["net"]["name"] for x in grp)
            text = f"{names} start{'s' if len(grp) == 1 else ''} in {mins} min"
            self._log(f"[plans] reminder: {text} · " + " | ".join(comm_plans.describe_window(x) for x in grp))
            quiet = "" if self._emcon < 3 else \
                f"\n\nListen only at {emcon.label(self._emcon)} -- lower EMCON first to check in."
            body = "\n".join(comm_plans.describe_window(x) for x in grp) + quiet
            if len(grp) > 1:
                body += "\n\nThey overlap -- pick one; the other stays on Plan & Nets (◀ ▶)."
            keys = {comm_plans.window_key(x) for x in grp}
            later_ones = {comm_plans.window_key(y): y for x in grp for y in comm_plans.overlapping(x, plans, now, level)
                          if comm_plans.window_key(y) not in keys}
            if later_ones:                    # starts later but runs into it
                body += "\n\nAlso on during it: " + "; ".join(
                    f"{y['net']['name']} {y['start'].astimezone():%H:%M}" for y in later_ones.values())
            go = [(f"go{i}", "Go now" if len(grp) == 1 else f"Go: {x['net']['name']}",
                   "suggested" if i == 0 else None) for i, x in enumerate(grp) if x["net"].get("freq_mhz")]

            def answer(rid, grp=grp):
                if rid.startswith("go"):
                    x = grp[int(rid[2:])]
                    self._net_pick = comm_plans.window_key(x)
                    self._net_go(x)
            # stays on screen until answered -- a toast is gone before you look up
            self.ask(text, body, answer, [("later", "Later", None)] + go, default=go[0][0] if go else "later")
            try:
                n = Gio.Notification.new(grp[0]["plan"]["name"])
                n.set_body(text)
                self.app.send_notification("net-reminder", n)
            except Exception:
                pass

    # ------------------------------------------------- a net on the UV-PRO

    def _uvpro_tnc(self):
        """(name, Bluetooth address) of the UV-PRO in the TNC list, or (None, None)."""
        import tnc
        for name, p in tnc.profiles(self.cfg).items():
            if p.get("preset") == "uvpro-bt" and p.get("mac"):
                return name, p["mac"].upper()
        return None, None

    def _uvpro_on_vhf(self):
        """'aprs' / 'mesh' while VHF is running on the UV-PRO; None when it's free."""
        v = self._vhf_state() if hasattr(self, "_vhf_state") else "off"
        t = getattr(self, "anytone", None)
        if v in ("aprs", "mesh") and t is not None and (t.p or {}).get("preset") == "uvpro-bt":
            return v
        return None

    @staticmethod
    def _net_label(net):
        f = net.get("freq_mhz")
        bits = [f"{float(f):.3f}"] if f else []
        off = comm_plans.offset_text(net)
        if off:
            bits.append(off)
        if net.get("tone_tx"):
            bits.append(net["tone_tx"])
        return f"{net['name']} ({' '.join(bits)})" if bits else net["name"]

    def _uv_switch_ask(self, nw):
        back = self._uvpro_on_vhf()
        ht = self._uvpro_tnc()[0] or "UV-PRO"
        cur = self.vhf_target_freq() if hasattr(self, "vhf_target_freq") else None
        on = f"{back.upper()} ({cur:.3f})" if cur else back.upper()
        self.ask(f"{ht} is on {back.upper()}",
                 f"{ht} is on {on}. Switch it to {self._net_label(nw['net'])}?\n\n{back.upper()} stops while it's "
                 f"on the net -- no beacons, no messages. Back to {back.upper()} puts it back.",
                 lambda rid: rid == "switch" and self._uv_switch(nw, back),
                 [("cancel", "Cancel", None), ("switch", "Switch to net", "suggested")], default="switch")

    def _uv_switch(self, nw, back):
        """Take the UV-PRO to a net: stop APRS / MESH first if it's on one (so nothing goes out on the
        net's frequency), then tune it."""
        net = nw["net"]
        end = nw.get("end")
        prev = getattr(self, "_uv_net", None) or {}
        back = back or prev.get("back")              # TUNE again after a try that didn't reach it: still APRS's
        self._uv_net = {"name": net["name"], "freq": float(net.get("freq_mhz") or 0), "back": back,
                        "end": end.timestamp() if end else None, "asked": False, "plan": nw["plan"]["name"]}
        ctl, up = getattr(self, "_uvpro_ctl", None), getattr(self, "uvpro", None)
        if back and self._uvpro_on_vhf() and ctl is not None and up is not None:
            # hand off, link kept: the bridge holds APRS's / Reticulum's frames back (nothing goes out on
            # the net's frequency), the radio's tuned over the same link; Back lifts the hold
            self._uv_net["held"] = True
            if back == "aprs":
                self._aprs_paused = True
            try:
                ctl.hold_tx(True)
            except OSError as e:
                self._log(f"[vhf] couldn't hold {back.upper()} back ({e}) -- not switching")
                self._uv_net, self._aprs_paused = None, False
                self.alert("Not switched", f"OffGrid couldn't pause {back.upper()} on the {self._uvpro_tnc()[0]}.")
                return
            self._log(f"[vhf] {back.upper()} paused, link kept: the {self._uvpro_tnc()[0]} goes to {net['name']}")
            self._uv_tune(nw, up=up)
        elif back and self._uvpro_on_vhf():
            self._log(f"[vhf] {back.upper()} off: the {self._uvpro_tnc()[0]} goes to {net['name']} "
                      "(dual watch stays off while it's on the net)")
            self._uv_after_off = lambda: self._uv_tune(nw)
            self._uv_keep_hold = True
            self._vhf_clicked("off")
        elif prev.get("kept") and up is not None and ctl is not None and getattr(ctl, "alive", True):
            self._uv_net.update(held=True, kept=True)      # another net, the link kept for the last one
            self._uv_tune(nw, up=up)
        elif self._uv_can_keep():
            self._uv_keep_link(nw)
        else:
            self._uv_tune(nw)

    def _uv_can_keep(self):
        """TUNE with VHF off and the UV-PRO the TNC in use: connect and keep the link (sending held)."""
        t = getattr(self, "anytone", None)
        return (t is not None and (t.p or {}).get("preset") == "uvpro-bt" and hasattr(self, "_vhf_connect")
                and self._vhf_state() == "off" and not getattr(self, "_vhf_busy", None))

    def _uv_keep_link(self, nw):
        """Dec 17: connect to the UV-PRO the way VHF does and keep the link for the net -- the link light
        shows, nothing goes out (the bridge holds everything), and APRS / MESH afterwards come up on it
        without connecting again. VHF OFF or LET GO releases the radio."""
        t = self.anytone
        ht = self._uvpro_tnc()[0]
        self._uv_net.update(held=True, kept=True)
        self._uv_brief = True                                  # the link light: LINKING
        self._uv_redraw_net()
        if getattr(self, "vhf_display", None):
            self.vhf_display.render()
        self._log(f"[vhf] connecting to the {ht} for {nw['net']['name']} -- the link stays, nothing sent")

        def work():
            ok, msg = (True, "already connected") if t.is_bound() else self._vhf_connect(t)
            GLib.idle_add(done, ok, msg)

        def done(ok, msg):
            self._uv_brief = False
            if ok and self._uvpro_attach() and getattr(self, "uvpro", None) is not None:
                self._uv_tune(nw, up=self.uvpro)            # attach held it: _uv_net says held
            else:
                if ok:
                    t.disconnect()
                un = getattr(self, "_uv_net", None)
                if un is not None:
                    un.update(failed=True, held=False, kept=False)
                self._log(f"[vhf] {ht}: not connected for the net -- {msg}")
                self.alert(f"{ht}: not connected", msg)
                self._update_vhf()
            self._uv_redraw_net()
            if getattr(self, "vhf_display", None):
                self.vhf_display.render()
            return False
        threading.Thread(target=work, daemon=True).start()

    def uv_net_letgo(self):
        """Done with the net (VHF OFF or LET GO): dual watch / scan back, the link closed. The radio
        stays on the net's frequency."""
        un = getattr(self, "_uv_net", None) or {}
        if not un.get("kept"):
            return
        t, ht = self.anytone, self._uvpro_tnc()[0]
        self._uv_brief = True

        def work():
            self._uvpro_release(put_back=False)
            t.disconnect()
            GLib.idle_add(done)

        def done():
            self._uv_brief = False
            self._uv_brief_at = time.monotonic()           # the radio takes a few seconds to let go
            self._uv_net = None
            self._log(f"[vhf] let go of the {ht} -- it stays on {un.get('name')}")
            self.toast(f"{ht} let go -- still on {un.get('name')}")
            self._update_vhf()
            self._uv_redraw_net()
            if getattr(self, "vhf_display", None):
                self.vhf_display.render()
            return False
        threading.Thread(target=work, daemon=True).start()

    def _uv_tune(self, nw, up=None):
        import benshi
        import uvpro_channels
        net = nw["net"]
        ht, mac = self._uvpro_tnc()
        ch, why = comm_plans.uv_channel(net)
        if ch is None:
            self.alert(f"{net['name']} can't go on the {ht}", why[0].upper() + why[1:] + ".")
            return
        key = ("fsp:" if nw["plan"].get("_fsp") else "") + nw["plan"]["name"]
        mem = uvpro_channels.plan_slot(self.cfg, key, net["name"], ch)

        def op(up):
            if mem:
                up.select(mem[0], mem[1], ch["rx_hz"])
                return f"its channel {mem[0] + 1:02d}-{mem[1] + 1}"
            up.tune_net(ch["rx_hz"], ch["tx_hz"], ch["tx_tone"], ch["rx_tone"], ch["wide"], rx_only=ch["rx_only"])
            return "the VFO"

        def work():
            try:
                where, msg = (op(up) if up is not None else benshi.with_radio(mac, op)), None
            except benshi.Refused as e:
                where, msg = None, str(e)
            except (OSError, TimeoutError) as e:
                where, msg = None, f"couldn't reach it ({e})"
            if up is None:
                self._uv_brief_at = time.monotonic()      # the radio takes a few seconds to let go of it
            GLib.idle_add(done, where, msg)

        def done(where, msg):
            self._uv_brief = False
            label = self._net_label(net)
            un = getattr(self, "_uv_net", None)
            if un is not None:
                un["failed"] = bool(msg)
            if msg:
                self._log(f"[vhf] {ht}: not on {net['name']} -- {msg}")
                self.alert(f"{ht} not on {net['name']}", msg[0].upper() + msg[1:] + ".")
            else:
                self._log(f"[vhf] {ht} on {label}, {where}" + (" -- receive only" if ch["rx_only"] else ""))
                back = (getattr(self, "_uv_net", None) or {}).get("back")
                if back:
                    self.toast_action(f"{ht} on {net['name']}", f"Back to {back.upper()}", self.uv_net_back,
                                      timeout=30)
                else:
                    self.toast(f"{ht} on {label}")
            self._update_vhf()
            self._uv_redraw_net()
            if getattr(self, "vhf_display", None):
                self.vhf_display.render()
            return False
        self.toast(f"{ht}: going to {net['name']}…")
        self._uv_brief = True                       # the LCD's link light: connecting
        self._uv_redraw_net()
        if getattr(self, "vhf_display", None):
            self.vhf_display.render()
        threading.Thread(target=work, daemon=True).start()

    def _uv_redraw_net(self):
        if getattr(self, "net_display", None):
            self.net_display.render()

    def uv_net_back(self):
        """Back to APRS / MESH, whichever the UV-PRO was on before the net."""
        import benshi
        un = getattr(self, "_uv_net", None) or {}
        back = un.get("back")
        ctl, up = getattr(self, "_uvpro_ctl", None), getattr(self, "uvpro", None)
        if back and un.get("held") and self._uvpro_on_vhf() == back and ctl is not None and up is not None:
            # the link never went: the radio back on its APRS / MESH channel, then lift the hold
            self._uv_brief = True

            def work():
                self._uv_restore = True
                try:
                    self._uvpro_auto_channel(up)
                except (benshi.Refused, TimeoutError, OSError) as e:
                    self.event_q.put(("log", f"[vhf] {self.anytone.name}: not put back on {back.upper()}: {e}"))
                try:
                    ctl.hold_tx(False)
                except OSError:
                    pass
                GLib.idle_add(done)

            def done():
                self._uv_brief = False
                self._uv_net = None
                self._aprs_paused = False
                self._log(f"[vhf] back to {back.upper()} on the {self.anytone.name}")
                self.toast(f"Back to {back.upper()}")
                self._update_vhf()
                self._uv_redraw_net()
                if getattr(self, "vhf_display", None):
                    self.vhf_display.render()
                if back == "aprs" and hasattr(self, "_aprs_tick"):
                    self._aprs_tick()                  # anything queued while on the net goes now
                return False
            self._uv_redraw_net()
            if getattr(self, "vhf_display", None):
                self.vhf_display.render()
            threading.Thread(target=work, daemon=True).start()
            return
        self._uv_net = None
        self._aprs_paused = False
        if back:
            self._uv_restore = True               # its VFO had the net: APRS/MESH put it right
            self._vhf_clicked(back)
        self._update_vhf()

    def _uv_net_tick(self):
        """The net's window is over: ask once about going back."""
        un = getattr(self, "_uv_net", None)
        if not un or un.get("asked") or not (un.get("back") or un.get("kept")) or not un.get("end") \
                or time.time() < un["end"]:
            return
        un["asked"] = True
        if not un.get("back"):
            ht = self._uvpro_tnc()[0]
            self.ask(f"{un['name']} is over", f"Let go of the {ht}? It stays on the net's frequency.",
                     lambda rid: rid == "go" and self.uv_net_letgo(),
                     [("stay", "Keep the link", None), ("go", "Let go", "suggested")], default="go")
            return
        b = un["back"].upper()
        self.ask(f"{un['name']} is over", f"Back to {b}? The {self._uvpro_tnc()[0]} goes back on {b}.",
                 lambda rid: rid == "back" and self.uv_net_back(),
                 [("stay", "Stay on the net", None), ("back", f"Back to {b}", "suggested")], default="back")

    def _radio_for(self, hz):
        """(radio, current_ok, others) -- which of this station's CAT radios can transmit on hz,
        by Hamlib's ranges. current_ok None = Hamlib didn't say (go ahead)."""
        import rig_display_gtk
        import rig_state
        radios = self.cfg.get("radios") or {}

        def ok(name):
            model = (radios.get(name) or {}).get("hamlib_model")
            if model == 2050:                      # Lab599: Hamlib's ranges include 2 m; the radios stop at 56 MHz
                import tx500
                return tx500.HF_LOW <= hz <= tx500.HF_HIGH
            caps = rig_display_gtk._caps_cache.get(model)
            return rig_state.covers(caps, hz)
        cur = ok(self._radio) if self._radio else False
        others = [n for n in radios if n != self._radio and ok(n)]
        return self._radio, cur, others

    def _net_go(self, nw, tune_only=False, checked=False):
        if not nw:
            return
        net = nw["net"]
        freq = net.get("freq_mhz")
        if freq and not checked:                 # the right radio for this frequency -- you pick if several
            hz = int(float(freq) * 1e6)
            cur, ok, others = self._radio_for(hz)
            band = f"{float(freq):.3f} MHz {net.get('mode', '')}".strip()
            picks = ([("cat", cur)] if ok and cur else []) + [("cat", o) for o in others]
            ht, mac = self._uvpro_tnc()
            if mac and uv_band(hz):                  # always offered, and first: it's the 2 m / 70 cm radio
                picks.insert(0, ("uvpro", ht))
            if not picks:
                hint = " Set your VHF/UHF radio to it by hand."
                self.alert(f"No radio here tunes {band}",
                           f"{net['name']} is on {band}, and none of this station's radios "
                           f"({', '.join(self.cfg.get('radios') or {}) or 'none'}) can transmit there."
                           + hint)
                return
            if picks == [("uvpro", ht)] and self._uvpro_on_vhf():
                self._uv_switch_ask(nw)                # the UV-PRO is the only one, and it's on APRS / MESH
                return
            if not (len(picks) == 1 and picks[0] == ("cat", cur)):
                self._net_pick(nw, hz, band, picks[:4], cur)
                return
        app = comm_plans.APP_FOR_MODE.get(net.get("mode"))
        if app:
            self.open_other_app(app, tune=freq)
            return

        def go():
            if freq:
                self.set_frequency(freq)
            self.toast(f"{net['name']}: {freq:.3f} MHz {net.get('mode', '')}".strip())
        voice = comm_plans.is_voice(net.get("mode"))
        if self._lent:
            if voice:                                  # already lent: still put it on VOICE for a voice net
                threading.Thread(target=self.stack.run_prepare, args=(self._radio, "voice"), daemon=True).start()
            go()
        else:
            self.lend_radio(then=go, why="voice" if voice else "apps")

    def _net_pick(self, nw, hz, band, picks, cur):
        """Which radio for this net: one button each (the one you're on first)."""
        net = nw["net"]
        body = f"{net['name']} is on {band}."
        busy = self._uvpro_on_vhf()
        if any(k == "uvpro" for k, _n in picks) and busy:
            body += (f" The {self._uvpro_tnc()[0]} is on {busy.upper()} right now: using it for the net stops "
                     f"{busy.upper()} until you press Back to {busy.upper()}.")

        def picked(rid):
            if not rid or rid == "cancel":
                return
            kind, name = rid.split(":", 1)
            if kind == "uvpro":
                self._uv_switch(nw, self._uvpro_on_vhf())
            elif name == cur:
                self._net_go(nw, checked=True)
            else:
                self._switch_then_go(name, nw)
        resp = [("cancel", "Cancel", None)] + [(f"{k}:{n}", f"Use the {n}", "suggested" if i == 0 else None)
                                               for i, (k, n) in enumerate(picks)]
        self.ask("Which radio?" if len(picks) > 1 else f"Use the {picks[0][1]}?", body, picked, resp,
                 default=resp[1][0])

    def _switch_then_go(self, radio, nw):
        """Pick another radio (as the Radios page's picker does), then tune the net on it."""
        if radio in getattr(self, "radio_names", []):
            self.radio_row.set_selected(self.radio_names.index(radio))
        GLib.timeout_add(600, lambda: (self._net_go(nw, checked=True), False)[1])

    def _pace_go(self, s):
        t, target = s["action"]["type"], s["action"]["target"]
        if t == "thread":
            self.view.set_visible_child_name("mail")
            if not target:
                self.open_outside()
                return
            calls = [d[0].upper() for d in self.mail_dests]
            self.open_thread(target.upper() if target.upper() in calls else threads.contact_key(target))
        elif t == "app":
            parts = target.split()
            key = parts[0].lower() if parts else "js8call"
            if key not in other_apps.APPS:
                self.alert("Can't do that", f"'{key}' isn't an app OffGrid knows: wsjtx, js8call or gridtracker.")
                return
            try:
                freq = float(parts[1]) if len(parts) > 1 else None
            except ValueError:
                freq = None
            self.open_other_app(key, tune=freq)
        elif t == "plan":
            plans = [p for p in self._plans if p["name"].lower() == target.lower()]
            nw = comm_plans.next_window([dict(p, enabled=True) for p in plans]) if plans else None
            if not nw:
                self.alert("No net found", f"No plan called '{target}' with a net coming up.")
                return
            self._net_go(nw)

    def open_other_app(self, key, tune=None, asked=False):
        name = other_apps.APPS[key]["name"]
        if not emcon.allows(self._emcon, "other_apps"):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, "other_apps"))
            return
        if self._emcon >= 3 and key == "js8call":
            self.toast("EMCON 3: turn JS8Call's heartbeat (HB) and auto-reply off")
        path = other_apps.find(key, self.cfg)
        if not path:
            self.alert(f"{name} isn't installed",
                       f"OffGrid couldn't find {name}. Install it, or put its full path in config.json "
                       f"under other_apps.{key}.")
            return
        problem = other_apps.cat_problem(key, self._rig_port())

        def go():
            if self._lent:
                self._launch_with(key, path, tune)
            else:
                self.lend_radio(then=lambda: self._launch_with(key, path, tune), asked=asked)
        if problem:
            self.ask(f"Set {name} up first", problem,
                     lambda rid: rid == "go" and go(),
                     [("no", "Cancel", None), ("go", "Open anyway", None)], default="no")
        else:
            go()

    def _launch_with(self, key, path, tune=None):
        name = other_apps.APPS[key]["name"]
        if tune:
            self.set_frequency(tune)
        running = other_apps.running()
        grid = self.systems.grid()
        ini = other_apps.ini_path(key)
        if key not in running and (self.cfg.get("gps") or {}).get("send_grid") and ini:
            if not grid:
                self._log(f"[gps] no GPS grid yet -- {name} keeps the grid in its own settings")
                self.toast(f"No GPS grid yet -- {name} uses its own")
            elif not os.path.exists(os.path.expanduser(ini)):
                self._log(f"[gps] {ini} isn't there yet -- open {name} once and set it up")
                self.toast(f"Grid not sent: set {name} up once first")
            else:
                try:
                    if gps_push.set_ini_grid(ini, grid):
                        self._log(f"[gps] {name}'s grid set to {grid} in {ini} before opening it")
                        self.toast(f"{name} opens with grid {grid}")
                    else:
                        self._log(f"[gps] {name}'s grid already {grid} (or no [Configuration] in {ini})")
                except OSError as e:
                    self._log(f"[gps] couldn't set {name}'s grid: {e}")
        if key in running:
            self.toast(f"{name} is already open")
        elif other_apps.launch(path, self._log):
            self._log(f"[apps] started {name} ({path})")
            self.toast(f"Starting {name}…")
        if (self.cfg.get("other_apps") or {}).get("with_gridtracker", True) and "gridtracker" not in other_apps.running():
            gt = other_apps.find("gridtracker", self.cfg)
            if not gt:
                self._log("[apps] GridTracker isn't installed (or set its path in Other apps) -- not started")
            elif other_apps.launch(gt, self._log):
                self._log(f"[apps] started GridTracker ({gt})")

    def lend_radio(self, then=None, asked=False, why="apps"):
        """Mercury / modem73 off, rigctld on: the radio is free for WSJT-X & co. asked: the OTHER APPS
        picker already said Mercury/Reticulum stop, so don't ask again. why "voice": a voice net --
        the radio's VOICE setup goes on instead of DATA (data_setup.py)."""
        radio = self._radio
        if not self._radio_plugged(radio):
            return

        def go():
            if self.stack.mercury_running:
                self.stop_mercury()
            if self.stack.modem73_running:
                self._modem_connect_stop.set()
                if self.modem_client:
                    self.modem_client.close()
                    self.modem_client = None
                self.stack.stop_modem73_and_rigctld()
            self._hf_busy = "apps"
            self._update_hf_selector()

            def work():
                st = self.stack
                ok = bool(st.rigctld and st.rigctld.is_running and st.rigctld_radio == radio)
                if not ok:
                    if st.rigctld:
                        st.rigctld.stop()
                    ok = st.start_rigctld(radio)
                if ok:
                    st.run_prepare(radio, why)
                self.event_q.put(("call", lambda: self._lent_ready(radio, ok, then)))
            threading.Thread(target=work, daemon=True).start()

        if (self.stack.mercury_running or self.stack.modem73_running) and not asked:
            who = "Mercury and mail" if self.stack.mercury_running else "Reticulum on HF"
            self.confirm(f"Lend the {radio} to other apps?",
                         f"{who} stop; messages wait in the outbox until you're back on mail. "
                         f"Rig control stays on 127.0.0.1:{self._rig_port(radio)} for WS and JS8Call.",
                         go, yes="Lend the radio")
        else:
            go()

    def _lent_ready(self, radio, ok, then):
        self._hf_busy = None
        if not ok:
            self._lent = False
            self.alert("Rig control didn't start", f"rigctld couldn't open the {radio}. Check the cable "
                                                   "and that the radio is on.")
        else:
            self._lent, self._lent_seen, self._lent_asked = True, set(), False
            self._log(f"[apps] HF radio lent to other apps -- rigctld for the {radio} on "
                      f"127.0.0.1:{self._rig_port(radio)}")
            self.toast(f"{radio} lent to other apps")
            if then:
                then()
        self._update_hf_selector()
        self._refresh_apps_status()

    def _end_lend(self, stop_rig):
        self._lent = False
        if stop_rig and self.stack.rigctld and not (self.stack.mercury_running or self.stack.modem73_running):
            self.stack.rigctld.stop()
        self._log("[apps] radio back from other apps")
        self._refresh_apps_status()

    def back_to_mail(self):
        holder = other_apps.radio_holder()

        def go():
            self._end_lend(stop_rig=False)
            self._update_hf_selector()
            self.start_mercury()
        if holder:
            self.confirm(f"{holder} is still open", f"Mercury takes the sound card back -- {holder} won't "
                         "be able to transmit. Close it first, or take the radio back anyway?",
                         go, yes="Take it back")
        else:
            go()

    def _watch_lent(self):
        """While lent: notice WSJT-X / JS8Call closing and offer mail back, once."""
        holder = other_apps.radio_holder()
        if holder:
            self._lent_seen.add(holder)
            self._lent_asked = False
        elif self._lent_seen and not self._lent_asked:
            self._lent_asked = True
            closed = " and ".join(sorted(self._lent_seen))
            self._lent_seen = set()
            self.ask(f"{closed} closed", "Back to mail? Mercury takes the radio again.",
                     lambda rid: rid == "mail" and self.back_to_mail(),
                     [("stay", "Keep it lent", None), ("mail", "Back to mail", "suggested")], default="mail")
        self._refresh_apps_status()

    def _refresh_apps_status(self):
        if not hasattr(self, "apps_status"):
            return
        self.apps_back.set_visible(self._lent)
        if not self._lent:
            self.apps_status.set_label("Opening one lends the radio to it (Mercury stops while it's open).")
            return
        holder = other_apps.radio_holder()
        lines = [f"Lent: {holder} has the radio." if holder else "Lent: no radio app open yet.",
                 f"Rig control: 127.0.0.1:{self._rig_port()}."]
        clock = getattr(self.systems, "clock", None)
        warn = gps_clock.clock_warning(clock, True) if clock else None
        if warn:
            lines.append(warn)
        self.apps_status.set_label(" ".join(lines))

    def hf_off(self):
        stopped = []
        if self.stack.mercury_running:
            self.stop_mercury()
            stopped.append("Mercury")
        if self.stack.modem73_running:
            self._modem_connect_stop.set()
            if self.modem_client:
                self.modem_client.close()
                self.modem_client = None
            self.stack.stop_modem73_and_rigctld()
            self._log("[ui] Reticulum on HF stopped (modem73 + rigctld) -- MeshChatX keeps running")
            stopped.append("Reticulum")
        if self._lent:
            self._end_lend(stop_rig=True)
            stopped.append("rig control for other apps")
        self._update_hf_selector()
        self.toast(f"HF radio off ({' and '.join(stopped)} stopped)" if stopped else "HF radio is off")

    def start_mercury(self, for_pat=False, restart=False):
        """for_pat: start Mercury with mail held, for Pat (nothing in the
        outbox goes out); Pat is started or restarted once it's up.
        restart: OffGrid is bringing back a Mercury it just stopped (encryption on or off): no outbox question.
        Dec 22 on -4: the restart for encryption stopped Mercury, then asked "Messages waiting in the outbox"
        with nobody there -- HF stayed off for two hours."""
        radio = self._radio
        if not self._radio_plugged(radio):
            return

        def go():
            self._remember_radio(radio)
            if self.stack.modem73_running:
                self.confirm("modem73 is using the radio",
                             "Stop the Reticulum HF stack and start Mercury instead? MeshChatX keeps running.",
                             lambda: self._start_mercury_now(radio, stop_modem=True, for_pat=for_pat),
                             yes="Start Mercury")
            else:
                self._start_mercury_now(radio, for_pat=for_pat)

        if for_pat or restart:
            go()
            return

        # Anything in the outbox goes out on the air as soon as the
        # connector is up -- say so before keying the radio.
        mc = self.cfg["mercury"]
        n = sum(len(v) for v in hf_mail.queued(mc["outgoing_dir"], hf_mail.all_peers(mc)).values())
        if n:
            self.confirm("Messages waiting in the outbox",
                         f"{n} message{'s' if n != 1 else ''} will be sent on the air as soon as "
                         f"Mercury is up on the {radio}.", go, yes="Start Mercury")
        else:
            go()

    def _start_mercury_now(self, radio, stop_modem=False, for_pat=False):
        if stop_modem:
            self._modem_connect_stop.set()
            if self.modem_client:
                self.modem_client.close()
                self.modem_client = None
            self.stack.stop_modem73_and_rigctld()
            self._log("[ui] modem73 stopped to free the radio for Mercury")
        audio = self.stack.mercury_audio_device(radio)
        self._log(f"[ui] starting Mercury on {radio} (audio {audio})")
        self._set_mail_link("calling", "STARTING…")
        self._hf_busy = "mercury"
        self._update_hf_selector()
        self._mercury_for_pat = for_pat
        threading.Thread(target=self._start_mercury_worker, args=(radio, for_pat), daemon=True).start()

    def _start_mercury_worker(self, radio, for_pat=False):
        ok, msg = self.stack.start_mercury(radio, hold_mail=for_pat)
        self.event_q.put(("mercury_result", (ok, msg)))

    def stop_mercury(self):
        keep = self.stack.pat_running             # Pat keeps going on Telnet
        self._hangup_since = None
        self._connector_restart_due = None        # starting again picks up the new call list anyway
        self.stack.stop_mercury(keep_pat=keep)
        if getattr(self.stack, "crypto_turned_off", False):
            self.stack.crypto_turned_off = False
            self._log("[ui] Encryption back to OFF (set to last until HF stops)")
            self.toast("Encryption is OFF again")
        if keep:
            self._log("[ui] Mercury and connector stopped -- Pat stays on for Telnet")
            self._pat_maybe_restart()
            self._pat_link_label()
        else:
            self._set_mail_link("off", "OFF")
            self._log("[ui] Mercury and connector stopped")
        self._update_mercury_button()
        self._refresh_mail()

    def _top_window(self):
        """The window on top: Radio profiles, Comm plans... or the main one.
        Dialogs and Level Check open over it, so they never hide behind it."""
        tops = [t for t in Gtk.Window.list_toplevels()
                if t is not self.win and t.get_visible() and t.get_modal() and t.get_transient_for() is not None]
        top = next((t for t in tops if not any(o.get_transient_for() is t for o in tops)), None)
        if top is not None:
            return top
        # a non-modal window of ours you're working in (the TX-500 controls): over that one,
        # not behind it on the main window
        mine = [t for t in Gtk.Window.list_toplevels()
                if t is not self.win and t.get_visible() and t.get_transient_for() is self.win]
        return next((t for t in mine if t.is_active()), self.win)

    def open_level_check(self):
        import levelcheck_gtk
        if getattr(self, "_levelcheck", None) and self._levelcheck.alive:
            self._levelcheck.win.present()
            return

        def busy():
            if self.stack.mercury_running:
                return "Stop Mercury first -- it holds the sound card and the radio."
            if self.stack.modem73_running:
                return "Stop the Reticulum HF stack (modem73) first -- it holds the sound card and the radio."
            return None

        self._levelcheck = levelcheck_gtk.LevelCheckWindow(
            presets=levelcheck_gtk.presets_from_offgrid_config(self.cfg),
            default=self._radio, busy_check=busy, transient_for=self._top_window(), application=self.app)

    def list_sound_cards(self):
        def work():
            try:
                r = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=5)
                text = r.stdout or r.stderr
            except (OSError, subprocess.TimeoutExpired) as e:
                text = f"arecord failed: {e}"
            cards = re.findall(r"^card (\d+): (\S+) \[(.*?)\], device (\d+)", text, re.M)
            lines = ["[ui] sound cards (use plughw:CARD=<id>,DEV=<n> as mercury_audio):"]
            lines += [f"    plughw:CARD={cid},DEV={dev}   ({name}, card {num})"
                      for num, cid, name, dev in cards] or ["    " + text.strip()]
            lines.append(f"[ui] {self._radio} is set to {self.stack.mercury_audio_device(self._radio)}")
            for line in lines:
                self.event_q.put(("log", line))
            self.event_q.put(("show_log", None))
        threading.Thread(target=work, daemon=True).start()

    def _set_mail_link(self, state, text):
        # who the link is with: the call in the connector's line that isn't ours
        mine = (self.cfg["mercury"].get("mycall") or "").upper()
        import standin
        ours = {mine}
        if standin.acting(self.cfg["mercury"]):
            ours.add(standin.home_call(self.cfg["mercury"]))   # answering as home: AG7JC is us, not the peer
        calls = [c for c in re.findall(r"\b[A-Z0-9]{3,10}(?:-\d{1,2})?\b", text.upper())
                 if any(ch.isdigit() for ch in c) and any(ch.isalpha() for ch in c) and c not in ours]
        if state in ("connected", "calling") and calls:
            self._link_peer = calls[-1] if "INCOMING" not in text.upper() else calls[0]
            self._link_incoming = "INCOMING" in text.upper()
        elif state in ("off", "idle"):
            self._link_peer, self._link_incoming = None, False
        if state != "connected":
            self._link_crypto = None             # each link says again (ENCRYPTED / UNENCRYPTED LINK)
            self._link_fp = None
            if state in ("idle", "off", "failed") and hasattr(self, "_enc_hold_link_end"):
                self._enc_hold_link_end()        # the link ended -- released but unsent: back to held (Dec 20)
            if state in ("idle", "off", "failed") and hasattr(self, "_home_key_link_end"):
                self._home_key_link_end()        # a failed handshake with home's call: try the next key (Dec 21)
            if state in ("idle", "off", "failed") and hasattr(self, "_enc_need_check"):
                GLib.idle_add(lambda: (self._enc_need_check(), False)[1])   # clear again / the deferred restart
        elif hasattr(self, "_standin_tell"):
            try:
                self._standin_tell(getattr(self, "_link_peer", None))   # standing in: say so on this link
            except Exception as e:               # noqa: BLE001
                self._log(f"[home] telling {getattr(self, '_link_peer', None)}: {e}")
        self._link_text = text
        self._link_soft = False
        miss = hf_mail.noanswer_from_text(text) if state == "failed" else None
        if miss:
            last = getattr(self, "_noanswer", None)
            n = last[1] + 1 if last and last[0] == miss[0] else 1
            key, self._retry_key = getattr(self, "_retry_key", None), None
            self._noanswer = (miss[0], n, key, time.time() + miss[1])
            text, self._retry_sentence, self._link_soft = hf_mail.noanswer_words(miss[0], n, key, miss[1])
            self._retry_timer_start()
        elif state in ("connected", "off"):
            self._noanswer = None                # answered, or HF off: the count starts over
        if not miss:
            self._retry_sentence = None
        import mercury_crypto
        if state == "connected" and getattr(self, "_link_crypto", None) and mercury_crypto.armed(self.cfg):
            text += {"enc": " · ENC", "clear": " · CLEAR"}[self._link_crypto]
        self.mail_link_label.set_label(text)
        set_text_color(self.mail_link_label, LINK_STYLE.get("calling" if self._link_soft else state, None))
        self._link_state = state
        self.lights["link"].set_color({"connected": "green", "calling": "orange", "failed": "red"}.get(
            "calling" if self._link_soft else state, "gray"))
        if state in ("off", "idle", "failed"):
            self.lights["tx"].set_color("gray")
            for name in ("rig_display", "msg_strip"):
                part = getattr(self, name, None)
                if part is not None and hasattr(part, "tx_tags"):
                    try:
                        part.tx_tags()
                    except Exception:                     # noqa: BLE001
                        pass
        if state != "connected":
            self._signal = {"snr": None, "bps": None}
            self.mail_signal_label.set_label("")
        self._update_status_line()

    def _retry_timer_start(self):
        if not getattr(self, "_retry_timer", None):
            self._retry_timer = GLib.timeout_add_seconds(1, self._retry_tick)

    def _retry_tick(self):
        """Count the wait down on the panel until the next call (or anything else) replaces it."""
        na = getattr(self, "_noanswer", None)
        if getattr(self, "_link_state", None) != "failed" or not na or not getattr(self, "_retry_sentence", None):
            self._retry_timer = None
            return False
        peer, n, key, at = na
        text, self._retry_sentence, _soft = hf_mail.noanswer_words(peer, n, key, at - time.time())
        self.mail_link_label.set_label(text)
        self._update_status_line()
        if at - time.time() <= 0:
            self._retry_timer = None
            return False
        return True

    def _set_link_crypto(self, which):
        """Mercury said this link is encrypted ("enc") or went in the clear ("clear")."""
        self._link_crypto = which
        if getattr(self, "_link_state", None) == "connected":
            self._set_mail_link("connected", getattr(self, "_link_text", "") or "CONNECTED")

    def _apply_activity(self, act):
        kind, value = act
        if kind == "ptt":
            self.lights["tx"].set_color("red" if value else "gray")
            for name in ("rig_display", "msg_strip"):   # the screen's TX goes with the top bar's, not a poll later
                part = getattr(self, name, None)
                if part is not None and hasattr(part, "tx_tags"):
                    try:
                        part.tx_tags()
                    except Exception:                     # noqa: BLE001 -- a display only
                        pass
        elif kind in ("snr", "bps"):
            self._signal[kind] = value
            snr, bps = self._signal["snr"], self._signal["bps"]
            parts = []
            if snr is not None:
                parts.append(f"SNR {snr:+.1f} dB")
            if bps is not None:
                parts.append(f"{bps} bps")
            color = "gray"
            if snr is not None:
                color = "green" if snr >= 8 else ("orange" if snr >= 0 else "red")
            self.mail_signal_label.set_label("  ".join(parts))
            set_text_color(self.mail_signal_label, color)
        elif kind == "rx_msg":
            self._flash_new_message()

    def _flash_new_message(self, seconds=60):
        self._rxmsg_until = time.time() + seconds
        self.lights["rxmsg"].set_color("green")
        if self.view.get_visible_child_name() != "mail":
            self.mail_page.set_needs_attention(True)
