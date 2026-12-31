"""
The Console theme's Plan & Nets screen: the next net on its own radio-style
screen (amber countdown, frequency, voice or data), grey buttons beside it --
TUNE TO IT, CHECK IN, REMIND ME -- and today's nets underneath with a light
each (done, on now, next, later). The plan settings stay on the page below.
"""

from datetime import datetime, timezone

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

import comm_plans  # noqa: E402
from rig_display_gtk import _apply_fit, fit_for, set_look, tag  # noqa: E402

REMIND_MIN = 10
STATE = {"done": ("green", "Done"), "live": ("orange", "On now"), "next": ("orange", "Next"),
         "later": ("gray", "Later")}


class NetDisplay:
    def __init__(self, w):
        self.w = w
        self._fit = None
        screen = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True,
                         css_classes=["rig-screen"])
        r1 = Gtk.Box(spacing=8)
        self.t_when = tag("NEXT NET", "lit-amber")
        self.t_kind = tag()
        self.t_freq = tag()
        self.t_link = tag("", "dim")               # the UV-PRO's link light, as on the VHF screen
        self.t_link.set_visible(False)
        for x in (self.t_when, self.t_kind, self.t_freq, self.t_link):
            r1.append(x)
        # nets at the same time: "1/2 NETS" and ◀ ▶ (the security plan's comes first)
        self.more = Gtk.Box(spacing=4, visible=False)
        self.b_prev = Gtk.Button(label="◀", css_classes=["rig-tag", "press"], tooltip_text="The other net at this time")
        self.b_prev.connect("clicked", lambda _b: w.pick_net(-1))
        self.t_more = tag("", "lit-amber")
        self.b_next = Gtk.Button(label="▶", css_classes=["rig-tag", "press"], tooltip_text="The other net at this time")
        self.b_next.connect("clicked", lambda _b: w.pick_net(1))
        for x in (self.b_prev, self.t_more, self.b_next):
            self.more.append(x)
        r1.append(self.more)
        r1.append(Gtk.Box(hexpand=True))
        self.day = Gtk.Label(css_classes=["rig-band"])
        r1.append(self.day)
        screen.append(r1)
        self.name = Gtk.Label(xalign=0, wrap=True, css_classes=["net-name"])
        screen.append(self.name)
        self.sub = Gtk.Label(xalign=0, wrap=True, css_classes=["rig-info"])
        screen.append(self.sub)
        cd = Gtk.Box(spacing=10, halign=Gtk.Align.END)
        self.cd_word = Gtk.Label(label="STARTS IN", valign=Gtk.Align.END, css_classes=["net-cd-word"])
        self.cd = Gtk.Label(css_classes=["net-cd"])
        cd.append(self.cd_word)
        cd.append(self.cd)
        screen.append(cd)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["rig-side"])
        self.side = side
        self._captions = [Gtk.Label(label="- THIS NET -", css_classes=["rig-caption", "amber"])]
        side.append(self._captions[0])
        self.b_tune = self._hw("TUNE TO IT", lambda: w._net_go(getattr(w, "_next_net", None)))
        self.b_tune.add_css_class("on-amber")
        self.b_check = self._hw("CHECK IN", lambda: w.check_in())
        self.b_remind = self._hw("REMIND ME", self.remind_me)
        self.b_back = self._hw("BACK TO APRS", lambda: w.uv_net_back() if (getattr(w, "_uv_net", None) or {})
                               .get("back") else w.uv_net_letgo())
        self.b_back.add_css_class("on-amber")
        self.b_back.set_visible(False)
        for b in (self.b_tune, self.b_back, self.b_remind):
            side.append(b)
        self.hint = Gtk.Label(label="Tune to it sets the frequency and mode", wrap=True, max_width_chars=16,
                              justify=Gtk.Justification.CENTER, css_classes=["rs-note"])
        side.append(self.hint)
        self._captions.append(self.hint)
        self.spacer = Gtk.Box(vexpand=True)
        side.append(self.spacer)
        # CHECK IN goes to home and needs no net (Dec 18): its own place, not under THIS NET
        home = Gtk.Label(label="- HOME -", css_classes=["rig-caption"])
        side.append(home)
        self._captions.append(home)
        side.append(self.b_check)

        bezel = Gtk.Box(spacing=10, css_classes=["rig-bezel"])
        bezel.append(screen)
        bezel.append(side)
        self.bezel = bezel

        self.today = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["net-today"])
        today_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["msg-card", "net-card"])
        self.today_title = Gtk.Label(label="TODAY", xalign=0, css_classes=["rs-section"])
        today_card.append(self.today_title)
        today_card.append(self.today)
        self.today_card = today_card

        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, visible=False)
        self.box.append(bezel)
        self.box.append(today_card)
        import plan_cards_gtk                       # the rest of Plan & Nets, as cards
        self.cards = plan_cards_gtk.PlanCards(w)
        self.box.append(self.cards.box)
        self.render()
        GLib.timeout_add_seconds(1, self._tick)

    def _hw(self, label, cb):
        b = Gtk.Button(label=label, css_classes=["rig-hw"])
        b.connect("clicked", lambda _b: cb())
        return b

    # ------------------------------------------------------------ actions

    def remind_me(self):
        nw = getattr(self.w, "_next_net", None)
        if not nw:
            return
        key = (nw["plan"]["name"], nw["net"]["name"], nw["start"].isoformat())
        rem = getattr(self.w, "_remind_me", set())
        rem.add(key)
        self.w._remind_me = rem
        self.w.toast(f"I'll remind you {REMIND_MIN} min before {nw['net']['name']}")
        self.render()

    # ------------------------------------------------------------ drawing

    def _tick(self):
        if getattr(self.w, "_console", False) and self.box.get_mapped():
            from rig_display_gtk import room_for, room_height
            room = room_for(self.w)
            mode = fit_for(room, room_height(self.w))
            self.cards.fit()
            if mode != self._fit:
                self._fit = mode
                _apply_fit(self.bezel, self.side, self._captions, self.spacer, mode)
            self.render()
        return True

    def render(self):
        w = self.w
        nw = getattr(w, "_next_net", None)
        now = datetime.now(timezone.utc)
        have = bool(nw)
        for b in (self.b_tune, self.b_remind):
            b.set_sensitive(have)
        self.b_tune.set_sensitive(have and bool((nw or {}).get("net", {}).get("freq_mhz")))
        g = getattr(w, "_next_group", None) or []
        self.more.set_visible(have and len(g) > 1)
        if have and len(g) > 1:
            i = next((n for n, x in enumerate(g) if x is nw), 0)
            self.t_more.set_label(f"{i + 1}/{len(g)} NETS")
        if not have:
            self.t_when.set_label("NO NET")
            set_look(self.t_when, "ghost")
            for t in (self.t_kind, self.t_freq):
                t.set_visible(False)
            self.name.set_label("NO NETS COMING UP")
            self.sub.set_label("SWITCH A PLAN ON IN NETS BELOW · PLANS… TO ADD ONE")
            self.cd.set_label("--:--:--")
            self.cd_word.set_label("")
            self.day.set_label("")
        else:
            net = nw["net"]
            live = nw["live"]
            self.t_when.set_label("ON NOW" if live else "NEXT NET")
            set_look(self.t_when, "lit-amber")
            voice = comm_plans.is_voice(net.get("mode"))
            self.t_kind.set_label("VOICE" if voice else "DATA")
            set_look(self.t_kind, "lit-cyan" if voice else "lit-green")
            self.t_kind.set_visible(True)
            f = net.get("freq_mhz")
            self.t_freq.set_label(f"{float(f):.3f} {net.get('mode', '')}".strip().upper() if f else
                                  (net.get("mode") or "").upper())
            set_look(self.t_freq, "plain")
            self.t_freq.set_visible(bool(f or net.get("mode")))
            local = nw["start"].astimezone()
            self.day.set_label(("TODAY · " if local.date() == datetime.now().date() else
                                local.strftime("%a · ").upper()) + local.strftime("%H:%M"))
            self.name.set_label(net["name"].upper())
            groups = " ".join(net.get("groups") or [])
            bits = [nw["plan"].get("name", "").upper(), f"{nw['start']:%H:%M} UTC"]
            if groups:
                bits.append(groups.upper())
            key = (nw["plan"]["name"], net["name"], nw["start"].isoformat())
            if key in getattr(w, "_remind_me", set()):
                bits.append(f"REMINDER {REMIND_MIN} MIN BEFORE")
            self.sub.set_label(" · ".join(b for b in bits if b))
            if live:
                left = max(0, int((nw["end"] - now).total_seconds() // 60))
                self.cd_word.set_label("ON NOW ·")
                self.cd.set_label(f"{left} MIN LEFT")
            else:
                self.cd_word.set_label("STARTS IN")
                self.cd.set_label(comm_plans.countdown(nw["start"], now))
        self._render_uvpro()
        self._render_today(now)
        return False

    def _render_uvpro(self):
        """While the UV-PRO is attached or on a net: its link light, and Back to APRS / MESH."""
        w = self.w
        un = getattr(w, "_uv_net", None) or {}
        vd = getattr(w, "vhf_display", None)
        show = vd is not None and (bool(un) or getattr(w, "uvpro", None) is not None)
        self.t_link.set_visible(show)
        if show:
            try:
                import vhf_state
                lt = vhf_state.model(vd.snapshot())["tags"][0]
                label = lt["label"]
                if un and not un.get("failed") and not label.endswith("LINKING"):
                    label = label.replace(" LINK", "") + (" ON NET · LINK" if lt["look"] == "lit-green" else " ON NET")
                self.t_link.set_label(label)
                set_look(self.t_link, lt["look"])
            except Exception:                                   # the light is a nicety: never break the screen
                self.t_link.set_visible(False)
        back = un.get("back")
        self.b_back.set_visible(bool(back or un.get("kept")))
        if back or un.get("kept"):
            self.b_back.set_label(f"BACK TO {back.upper()}" if back else "LET GO")
            self.b_back.set_sensitive(not getattr(w, "_uv_brief", False))

    def _render_today(self, now):
        w = self.w
        try:
            plans, level = w._net_plans()
        except Exception:
            plans, level = [], 1
        items = comm_plans.today_windows(plans, now=now, level=level)
        # all that's drawn, so an edited net (its end, frequency, what it overlaps) shows at once (Dec 20)
        sig = [(x["net"]["name"], x["start"], x["end"], x["state"], x["net"].get("freq_mhz"), x["net"].get("mode"),
                tuple(y["net"]["name"] for y in x.get("overlaps") or [])) for x in items]
        if sig == getattr(self, "_today_sig", None):
            return
        self._today_sig = sig
        child = self.today.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.today.remove(child)
            child = nxt
        self.today_card.set_visible(bool(items))
        for x in items:
            colour, word = STATE[x["state"]]
            row = Gtk.Box(spacing=14, css_classes=["net-row"] + (["next"] if x["state"] in ("next", "live") else []))
            dot = Gtk.Box(css_classes=["conv-dot"] + ([colour] if colour != "gray" else []), valign=Gtk.Align.CENTER)
            row.append(dot)
            row.append(Gtk.Label(label=x["start"].astimezone().strftime("%H:%M"), css_classes=["conv-time", "net-t"]))
            row.append(Gtk.Label(label=x["net"]["name"], xalign=0, hexpand=True, ellipsize=3))
            if x.get("overlaps"):
                row.append(Gtk.Label(label="OVERLAPS", css_classes=["net-overlap"],
                                     tooltip_text="At the same time as " + ", ".join(
                                         y["net"]["name"] for y in x["overlaps"])))
            f = x["net"].get("freq_mhz")
            row.append(Gtk.Label(label=f"{float(f):.3f} {x['net'].get('mode', '')}".strip() if f else
                                 x["net"].get("mode", ""), css_classes=["conv-time"]))
            row.append(Gtk.Label(label=word, width_chars=7, xalign=1, css_classes=["net-state", x["state"]]))
            self.today.append(row)
