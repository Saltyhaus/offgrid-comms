"""
The rest of Plan & Nets in the Console theme, as cards under Today (the old
settings list hides): PLAN (the security plan: level, your status, drill,
check in, notices), EMCON, RALLY POINTS, HOME & STATIONS, PACE and (on a
large screen) a small MAP. Every
button runs the same code the settings rows did. Rally points come from the
plan file on this computer; nothing here goes on the air by itself.
"""

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

import comm_plans  # noqa: E402
import emcon  # noqa: E402
import features  # noqa: E402
import fsp as fspmod  # noqa: E402
import map_mini_gtk  # noqa: E402
import notices  # noqa: E402
from station_dash_gtk import _card, _clear, _dot, _row, fit_columns  # noqa: E402

LEVEL_COLOUR = {1: "green", 2: "orange", 3: "red", 4: "red"}


def _seg(items, active, on_pick):
    box = Gtk.Box(css_classes=["msg-seg"], halign=Gtk.Align.START)
    first = None
    for key, label in items:
        b = Gtk.ToggleButton(label=label, css_classes=["flat"], group=first, active=key == active)
        first = first or b
        b.connect("toggled", lambda btn, k=key: btn.get_active() and k != active and on_pick(k))
        box.append(b)
    return box


def _hw(label, cb, *extra):
    b = Gtk.Button(label=label, css_classes=["rig-hw", "small"] + list(extra))
    b.connect("clicked", lambda _b: cb())
    return b


class PlanCards:
    def __init__(self, w):
        self.w = w
        cols = Gtk.Box(spacing=12, homogeneous=True)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        cols.append(left)
        cols.append(right)
        self.box = cols
        # NETS: which plans' nets count (Today, the next net, reminders), switched right here
        c, head, self.nets = _card("NETS")
        head.append(_hw("PLANS…", w.open_plans))
        self.nets_card = c
        left.append(c)
        self._nets_sig = None
        c, head, self.plan = _card("PLAN")              # one PLANS… (on NETS): the same window (Dec 18)
        left.append(c)
        c, _h, self.emc = _card("EMCON")
        left.append(c)
        c, _h, self.pace = _card("PACE")
        self.pace_card = c
        left.append(c)
        c, _h, self.home = _card("HOME & STATIONS")
        right.append(c)
        c, _h, self.rally = _card("RALLY POINTS")
        self.rally_card = c
        right.append(c)
        # a small map, only when the cards sit in two columns (a large screen): the rail's Map is a tap away
        self.map = map_mini_gtk.MiniMap(w, "MAP", source="all", age="6h", height=230)
        right.append(self.map.box)
        GLib.timeout_add_seconds(5, self._tick)

    def _tick(self):
        if getattr(self.w, "_console", False) and self.box.get_mapped():
            self.render()
        return True

    def fit(self):
        fit_columns(self.box, self.w)
        self.map.set_shown(self.box.get_orientation() == Gtk.Orientation.HORIZONTAL and map_mini_gtk.room_ok(self.w))

    # ------------------------------------------------------------ drawing

    def render(self):
        self.fit()
        self._nets()
        self._plan()
        self._emcon()
        self._home()
        self._rally()
        self._pace()
        return False

    def _nets(self):
        """One switch per plan: the security plan first (on unless you turn it off), then the comm plans."""
        w = self.w
        rows = []
        p = getattr(w, "_fsp", None)
        if p and features.on(w.cfg, "fsp"):
            n = len(p.get("nets") or [])
            raised = sum(1 for x in p.get("nets") or [] if int(x.get("min_level") or 1) > 1)
            on = w.fsp_nets_on() if hasattr(w, "fsp_nets_on") else True
            sub = f"{n} net{'s' if n != 1 else ''}" + (f" · {raised} only at a raised level, always on" if raised
                                                         else "")
            rows.append((p["name"], sub, on, True))
        if features.on(w.cfg, "plans"):
            for cp in getattr(w, "_plans", []):
                n = len(cp.get("nets") or [])
                rows.append((cp["name"], f"v{cp.get('version', 1)} · {n} net{'s' if n != 1 else ''}",
                             bool(cp.get("enabled")), False))
        sig = rows
        if sig == self._nets_sig:
            return
        self._nets_sig = sig
        _clear(self.nets)
        if not rows:
            self.nets.append(Gtk.Label(label="No plans with nets yet. PLANS…: import a regional net, an ARES plan or "
                                             "your own, or make one.", xalign=0, wrap=True, css_classes=["rs-note"]))
            return
        for name, sub, on, fsp in rows:
            r = Gtk.Box(spacing=10, css_classes=["rs-row", "net-plan-row"])
            r.append(_dot("green" if on else "gray"))
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            t.append(Gtk.Label(label=name, xalign=0, wrap=True))
            t.append(Gtk.Label(label=sub, xalign=0, wrap=True, css_classes=["rs-note"]))
            r.append(t)
            sw = Gtk.Switch(active=on, valign=Gtk.Align.CENTER,
                            tooltip_text="Its nets in Today, the next net and reminders")
            sw.connect("notify::active", lambda s, _p, name=name, fsp=fsp: w.set_plan_on(name, s.get_active(), fsp))
            r.append(sw)
            self.nets.append(r)
        self.nets.append(Gtk.Label(label="Nets at the same time: the security plan's shows first; ◀ ▶ on the "
                                         "screen for the other, and each gets its reminder.", xalign=0, wrap=True,
                                   css_classes=["rs-note"], margin_top=4))

    def _plan(self):
        w = self.w
        _clear(self.plan)
        p, st = getattr(w, "_fsp", None), getattr(w, "_fsp_state", None) or {}
        if not features.on(w.cfg, "fsp"):
            self.plan.append(Gtk.Label(label="Security plans are switched off in Systems › Features.", xalign=0,
                                       wrap=True, css_classes=["rs-note"]))
            return
        if not p:
            self.plan.append(Gtk.Label(label="NO SECURITY PLAN", xalign=0, css_classes=["dash-big"]))
            self.plan.append(Gtk.Label(label="PLANS… (on Nets): import your plan file (a USB drive works) or "
                                             "start from a template.", xalign=0, wrap=True, css_classes=["rs-note"]))
            return
        n = int(st.get("level") or 1)
        lv = fspmod.level(p, n)
        top = Gtk.Box(spacing=14)
        digit = Gtk.Label(label=str(n), css_classes=["plan-digit", LEVEL_COLOUR.get(n, "green")])
        top.append(digit)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        col.append(Gtk.Label(label=f"{p['name']} · {lv['name']}" + (" · DRILL" if st.get("drill") else ""),
                             xalign=0, wrap=True, css_classes=["heading"]))
        col.append(Gtk.Label(label=lv.get("meaning", ""), xalign=0, wrap=True, css_classes=["rs-note"]))
        if st.get("level_by"):
            col.append(Gtk.Label(label=f"set by {st['level_by']}", xalign=0, css_classes=["rs-note"]))
        top.append(col)
        self.plan.append(top)
        bar = Gtk.Box(spacing=4, homogeneous=True, margin_top=4)
        for i in range(1, len(p["levels"]) + 1):
            seg = Gtk.Box(css_classes=["plan-seg"] + ([LEVEL_COLOUR.get(n, "green")] if i <= n else []))
            bar.append(seg)
        self.plan.append(bar)
        names = [(lvl["n"], f"{lvl['n']} · {lvl['name']}") for lvl in p["levels"]]
        self.plan.append(Gtk.Label(label="LEVEL", xalign=0, css_classes=["rs-section"]))
        self.plan.append(_seg(names, n, lambda k: w._fsp_pick("level", k)))
        self.plan.append(Gtk.Label(label="MY STATUS", xalign=0, css_classes=["rs-section"]))
        self.plan.append(_seg(names, int(st.get("status") or 1), lambda k: w._fsp_pick("status", k)))
        waiting = len(notices.pending(getattr(w, "_notices", []) or []))
        btns = Gtk.Box(spacing=6, homogeneous=True, margin_top=8)
        btns.append(_hw("CHECK IN", w.check_in))
        btns.append(_hw(f"NOTICES ({waiting})" if waiting else "NOTICES", w.show_notices,
                        *(["net"] if waiting else [])))
        btns.append(_hw("SEND…", w.compose_notice))
        btns.append(_hw("MEANS…", w.show_level))
        self.plan.append(btns)
        drill = Gtk.CheckButton(label="Drill (the banner says DRILL: practice, not real)",
                                active=bool(st.get("drill")))
        drill.connect("toggled", lambda b: w._fsp_drill(b.get_active()))
        self.plan.append(drill)

    def _emcon(self):
        w = self.w
        _clear(self.emc)
        n = getattr(w, "_emcon", 1)
        top = Gtk.Box(spacing=14)
        top.append(Gtk.Label(label=str(n), css_classes=["plan-digit", LEVEL_COLOUR.get(n, "green")]))
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        col.append(Gtk.Label(label=f"EMCON {n} · {emcon.name(n)}", xalign=0, wrap=True, css_classes=["heading"]))
        col.append(Gtk.Label(label=emcon.LEVELS[n][1], xalign=0, wrap=True, css_classes=["rs-note"]))
        top.append(col)
        self.emc.append(top)
        self.emc.append(_seg([(k, f"{k} · {emcon.name(k)}") for k in (1, 2, 3, 4)], n, w.set_emcon))
        if getattr(w, "emcon_send", None) is not None and n == 3:
            self.emc.append(_hw("SEND NOW", w.emcon_send_now))

    def _home(self):
        w = self.w
        _clear(self.home)
        if hasattr(w, "_home_status"):
            h = w._home_status()
            self.home.append(_row(h.get("call") or "Home", h["detail"].rstrip("."), h["colour"]))
        for t in getattr(w, "_threads", []):
            if t.get("kind") != "station":
                continue
            colour, heard = w._thread_light(t)
            me = (w.cfg["mercury"].get("mycall") or "").upper()
            self.home.append(_row(t["title"], "you" if t["key"] == me else (heard or "not heard yet"),
                                  "green" if t["key"] == me else colour))

    def _rally(self):
        w = self.w
        _clear(self.rally)
        p = getattr(w, "_fsp", None)
        points = (p or {}).get("rally") or []
        self.rally_card.set_visible(bool(points))
        if not points:
            return
        st = getattr(w, "_fsp_state", None) or {}
        now_id = fspmod.level(p, int(st.get("level") or 1)).get("rally")
        for r in points:
            row = _row(r["name"], "for this level" if r["id"] == now_id else "",
                       "orange" if r["id"] == now_id else "gray")
            details = (r.get("details") or "").strip().splitlines()
            if details:
                row.set_tooltip_text("\n".join(details))
            self.rally.append(row)

    def _pace(self):
        w = self.w
        _clear(self.pace)
        steps = getattr(w, "_pace", None) or []
        self.pace_card.set_visible(bool(steps) and features.on(w.cfg, "plans"))
        for s in steps:
            r = Gtk.Box(spacing=10, css_classes=["rs-row"])
            r.append(Gtk.Label(label=s["level"], css_classes=["pace-letter"], valign=Gtk.Align.CENTER))
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            col.append(Gtk.Label(label=f"{comm_plans.PACE_NAMES[s['level']]}: {s['title']}", xalign=0, wrap=True))
            if s.get("note"):
                col.append(Gtk.Label(label=s["note"], xalign=0, wrap=True, css_classes=["rs-note"]))
            r.append(col)
            if s["action"]["type"] != "none":
                r.append(_hw("GO", lambda s=s: w._pace_go(s)))
            self.pace.append(r)
