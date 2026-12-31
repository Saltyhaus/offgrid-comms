"""
The Map page: every station this computer has a position for, on a plot --
range rings and bearings from this station -- with the station list beside
it (a panel over the plot on a narrow window).

  HF     amber diamond: a position in an HF mail header
  VHF    cyan circle: the last APRS position heard
  YOU    cyan dot with an accuracy ring (gpsd's own estimate)
  home   green diamond
  pins   markers: Meet here, Hazard, Water / fuel, Camp, Note

Older than an hour: drawn faded. Tap a station or a marker for its card.
Right-click (or long-press) the plot: Mark here / Mark my position.
LAYERS switches rings and bearings, grid squares, labels and markers.

Sending only happens from a card's SHARE button, and only to the stations
you tick (HF mail). Your own markers can also go on APRS, after a "this is
public" question. An HF position is never passed on to APRS, and rally
points from the security plan never go on the air from here.
"""

import math
import time

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import hf_mail  # noqa: E402
import map_areas  # noqa: E402
import map_street_gtk  # noqa: E402
import markers  # noqa: E402
import positions  # noqa: E402

REFRESH_S = 5
LIST_MIN = 900          # under this much width the station list becomes a panel over the plot
LAYERS = [("street", "Street map", True), ("rings", "Rings and bearings", True), ("grid", "Grid squares", False), ("labels", "Labels", True),
          ("markers", "Markers", True)]

COL = {"bg": (0.031, 0.043, 0.051), "ring": (0.118, 0.227, 0.251), "tick": (0.169, 0.314, 0.345),
       "lbl": (0.31, 0.53, 0.565), "cyan": (0.31, 0.847, 0.941), "amber": (0.961, 0.725, 0.259),
       "green": (0.2, 0.82, 0.478), "text": (0.894, 0.902, 0.918), "dim": (0.54, 0.565, 0.6),
       "grid": (0.16, 0.2, 0.23), "gridlbl": (0.29, 0.36, 0.4), "red": (1.0, 0.42, 0.42),
       "blue": (0.31, 0.66, 0.94), "note": (0.79, 0.8, 0.83)}
MARK_COL = {"meet": "green", "hazard": "red", "water": "blue", "camp": "amber", "note": "note"}


def _rgb(cr, key, a=1.0):
    r, g, b = COL[key]
    cr.set_source_rgba(r, g, b, a)


def kind_of(s, home):
    if s["src"] == "me":
        return "me"
    if s["call"] == home:
        return "home"
    return s["src"]


def colour_of(kind):
    return {"me": "cyan", "home": "green", "hf": "amber", "aprs": "cyan"}.get(kind, "dim")


def _seg(items, active, on_pick):
    box = Gtk.Box(css_classes=["msg-seg", "map-seg"])
    first, btns = None, {}
    for key, label in items:
        b = Gtk.ToggleButton(label=label, css_classes=["flat"], group=first, active=key == active)
        first = first or b
        b.connect("toggled", lambda btn, k=key: btn.get_active() and on_pick(k))
        box.append(b)
        btns[key] = b
    return box, btns


def _icon_btn(icon, tip, cb):
    b = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=["rig-hw", "map-btn"])
    b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
    b.connect("clicked", lambda _b: cb())
    return b


def _clear(box):
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def _hw(label, cb, *extra):
    b = Gtk.Button(label=label, css_classes=["rig-hw"] + list(extra))
    b.connect("clicked", lambda _b: cb())
    return b


class MapPage:
    def __init__(self, w):
        self.w = w
        mcfg = w.cfg.get("map") or {}
        self.age = mcfg.get("age", "6h")
        self.layers = {k: (mcfg.get("layers") or {}).get(k, d) for k, _l, d in LAYERS}
        self.source = "all"
        self.outer_km = None            # None = fit everyone
        self.sel = None                 # a callsign, or "mk:<marker id>"
        self.stations = []
        self.me = None
        self.mstore = markers.Store()
        self._hits = []                 # (x, y, key) of what was drawn, for taps
        self._list_sig = None
        self._view = None               # (centre, outer, radius, cx, cy) of the last drawing

        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True, css_classes=["map-plot"])
        self.area.set_draw_func(self._draw)
        self.area.update_property([Gtk.AccessibleProperty.LABEL],
                                  ["Plot of stations and markers by distance and bearing from this station"])
        # under the drawing: nothing (the plot paints its own background) or the street map
        self.base = Gtk.Stack(hexpand=True, vexpand=True)
        self.base.add_named(Gtk.Box(), "plot")
        self.street = None                      # map_street_gtk.StreetMap, once there's an area and libshumate
        self._street_ok = False
        self.inner = Gtk.Overlay(hexpand=True, vexpand=True)
        self.inner.set_child(self.base)
        self.inner.add_overlay(self.area)
        click = Gtk.GestureClick()
        click.connect("released", self._tap)
        self.inner.add_controller(click)
        rc = Gtk.GestureClick(button=3)
        rc.connect("pressed", lambda _g, _n, x, y: self._menu_at(x, y))
        self.inner.add_controller(rc)
        lp = Gtk.GestureLongPress()
        lp.connect("pressed", lambda _g, x, y: self._menu_at(x, y))
        self.inner.add_controller(lp)

        over = Gtk.Overlay(css_classes=["map-frame"], hexpand=True)
        over.set_child(self.inner)
        self.attrib = Gtk.Label(label=map_areas.ATTRIBUTION, css_classes=["map-attrib"], halign=Gtk.Align.CENTER,
                                valign=Gtk.Align.END, margin_bottom=4, visible=False, can_target=False)
        over.add_overlay(self.attrib)

        top = Gtk.Box(spacing=8, halign=Gtk.Align.START, valign=Gtk.Align.START, margin_top=12, margin_start=12)
        ages, self.age_btns = _seg([(k, l) for k, l, _s in positions.AGES], self.age, self._set_age)
        srcs, self.src_btns = _seg(positions.SOURCES, self.source, self._set_source)
        top.append(ages)
        top.append(srcs)
        over.add_overlay(top)

        # two short columns, so they fit a short screen (the tablet in landscape)
        side = Gtk.Grid(row_spacing=8, column_spacing=8, halign=Gtk.Align.END, valign=Gtk.Align.START,
                        margin_top=12, margin_end=12)
        self.list_btn = _icon_btn("view-list-symbolic", "Stations", self._toggle_list)
        for i, b in enumerate((_icon_btn("list-add-symbolic", "Zoom in", lambda: self._zoom(-1)),
                               _icon_btn("list-remove-symbolic", "Zoom out", lambda: self._zoom(+1)),
                               _icon_btn("find-location-symbolic", "Go to my position", self._centre_me),
                               _icon_btn("zoom-fit-best-symbolic", "Fit everyone", self._fit))):
            side.attach(b, 1, i, 1, 1)
        for i, b in enumerate((self._layers_button(),
                               _icon_btn("mark-location-symbolic", "Mark my position", self._mark_me),
                               self.list_btn)):
            side.attach(b, 0, i, 1, 1)
        self.side_btns = side
        over.add_overlay(side)

        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["map-card"],
                            halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=12, margin_bottom=12,
                            visible=False, width_request=320)
        over.add_overlay(self.card)

        # a note (no GPS fix, nothing heard): a small caution icon; tap it for the words
        self.note = Gtk.Label(wrap=True, max_width_chars=36, xalign=0, margin_top=4, margin_bottom=4,
                              margin_start=4, margin_end=4)
        self.note_btn = Gtk.MenuButton(icon_name="dialog-warning-symbolic", css_classes=["rig-hw", "map-btn",
                                                                                         "map-caution"],
                                       halign=Gtk.Align.START, valign=Gtk.Align.END, margin_start=12,
                                       margin_bottom=12, visible=False, direction=Gtk.ArrowType.UP,
                                       popover=Gtk.Popover(child=self.note), tooltip_text="Why the map looks empty")
        over.add_overlay(self.note_btn)

        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        head = Gtk.Box(spacing=8, css_classes=["map-list-head"])
        head.append(Gtk.Label(label="STATIONS", xalign=0, hexpand=True, css_classes=["rs-section"]))
        self.count = Gtk.Label(css_classes=["rs-note"])
        head.append(self.count)
        lscroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=self.list)
        foot = Gtk.Label(label="HF positions stay on this computer: they're never passed on to APRS.",
                         wrap=True, xalign=0, css_classes=["rs-note"], max_width_chars=34)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["msg-card", "map-list"],
                        width_request=290, hexpand=False)
        panel.append(head)
        panel.append(lscroll)
        panel.append(foot)
        self.panel = panel
        # beside the plot on a wide window; over it (a slide-in) on a narrow one
        self.reveal = Gtk.Revealer(child=None, transition_type=Gtk.RevealerTransitionType.SLIDE_LEFT,
                                   halign=Gtk.Align.END, reveal_child=True)
        over.add_overlay(self.reveal)
        self._over = over
        self._narrow = None

        self.box = Gtk.Box(spacing=12, margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        self.box.append(over)
        self.box.append(panel)
        self._fit_layout(narrow=True)          # start narrow: the list only goes beside the plot once there's room
        self.reload_areas()
        self.mstore.prune()
        self.refresh()
        GLib.timeout_add_seconds(REFRESH_S, self._tick)
        GLib.timeout_add(500, lambda: (self.box.get_mapped() and self._fit_layout(), True)[1])

    # ------------------------------------------------------------ layout

    def _fit_layout(self, narrow=None):
        if narrow is None:
            if not self.box.get_width():
                return
            # the room the page would have with the list beside it (the box is as wide as the page)
            narrow = self.box.get_width() < LIST_MIN
        if narrow == self._narrow:
            return
        self._narrow = narrow
        if narrow:
            if self.panel.get_parent() is self.box:
                self.box.remove(self.panel)
                self.reveal.set_child(self.panel)
                self.panel.set_margin_top(12)
                self.panel.set_margin_bottom(12)
                self.panel.set_margin_end(12)
            self.reveal.set_reveal_child(False)
        else:
            if self.panel.get_parent() is not self.box:
                self.reveal.set_child(None)
                self.box.append(self.panel)
                for m in (self.panel.set_margin_top, self.panel.set_margin_bottom, self.panel.set_margin_end):
                    m(0)
        self.list_btn.set_visible(narrow)

    def _toggle_list(self):
        self.reveal.set_reveal_child(not self.reveal.get_reveal_child())

    def _layers_button(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6, margin_bottom=6,
                      margin_start=6, margin_end=6)
        box.append(Gtk.Label(label="LAYERS", xalign=0, css_classes=["rs-section"]))
        self.layer_checks = {}
        for key, label, _d in LAYERS:
            c = Gtk.CheckButton(label=label, active=self.layers[key])
            c.connect("toggled", lambda b, k=key: self._set_layer(k, b.get_active()))
            box.append(c)
            self.layer_checks[key] = c
        self.street_note = Gtk.Label(wrap=True, max_width_chars=28, xalign=0, css_classes=["rs-note"])
        box.append(self.street_note)
        areas = Gtk.Button(label="Map areas…", css_classes=["flat"], halign=Gtk.Align.START)
        areas.connect("clicked", lambda _b: self.w.systems.open_section("maps") if hasattr(self.w, "systems") else None)
        box.append(areas)
        mb = Gtk.MenuButton(icon_name="view-paged-symbolic", tooltip_text="Layers",
                            css_classes=["rig-hw", "map-btn"], direction=Gtk.ArrowType.LEFT,
                            popover=Gtk.Popover(child=box))
        mb.update_property([Gtk.AccessibleProperty.LABEL], ["Layers"])
        return mb

    # ------------------------------------------------------------ controls

    def _save_cfg(self):
        try:
            import config as cfgmod
            cfgmod.save_config(self.w.cfg, changed=["map"])
        except Exception:      # noqa: BLE001 -- a view setting; never worth an error
            pass

    def _set_age(self, key):
        self.age = key
        self.w.cfg.setdefault("map", {})["age"] = key
        self._save_cfg()
        self.refresh()

    def _set_layer(self, key, on):
        self.layers[key] = on
        self.w.cfg.setdefault("map", {}).setdefault("layers", {})[key] = on
        self._save_cfg()
        if key == "street":
            self._apply_mode(refit=True)
        self.area.queue_draw()

    # ------------------------------------------------------------ the street map

    def reload_areas(self):
        """After a map area is downloaded, imported or removed (and at start)."""
        if not map_street_gtk.shumate_here():
            self._street_ok = False
            self.street_note.set_label("Street maps need libshumate: sudo apt install gir1.2-shumate-1.0")
        else:
            have = map_areas.usable()
            if have and self.street is None:
                self.street = map_street_gtk.StreetMap()
                self.base.add_named(self.street.map, "street")
                vp = self.street.viewport
                for prop in ("zoom-level", "latitude", "longitude"):
                    vp.connect(f"notify::{prop}", lambda *_a: self.area.queue_draw())
            self._street_ok = bool(self.street and self.street.load(have))
            names = ", ".join(f"{a['name']} ({map_areas.detail_name(a.get('max_zoom'))})" for a in have)
            self.street_note.set_label(
                f"Street map: {names}." if self._street_ok else
                "No street map here yet: get one in Systems › Maps (or import one from a USB drive).")
            self.attrib.set_label((names + "  ·  " if self._street_ok else "") + map_areas.ATTRIBUTION)
        self.layer_checks["street"].set_sensitive(self._street_ok)
        self._apply_mode(refit=True)

    def _street_on(self):
        return bool(self._street_ok and self.layers.get("street"))

    def _apply_mode(self, refit=False):
        on = self._street_on()
        self.base.set_visible_child_name("street" if on else "plot")
        self.area.set_can_target(not on)          # on the street map, dragging moves the map
        self.attrib.set_visible(on)
        if on and refit:
            GLib.idle_add(lambda: (self._fit(), False)[1])
        self.area.queue_draw()

    def _set_source(self, key):
        self.source = key
        self.refresh()

    def _zoom(self, step):
        if self._street_on():
            self.street.zoom(step)
            return
        cur = self.outer_km or self._fit_km()
        self.outer_km = positions.zoom(cur, step)
        self.area.queue_draw()

    def _centre_me(self):
        """Back to this station: on the street map it moves there (keeping the zoom); the plot is always
        centred on you, so there it just comes back to the scale that fits everyone."""
        if not self.me:
            self.w.toast("No GPS fix here yet")
            return
        if self._street_on():
            self.street.centre_on(self.me["lat"], self.me["lon"])
            return
        self.outer_km = None
        self.area.queue_draw()

    def _fit(self):
        self.outer_km = None
        if self._street_on():
            c = self._centre()
            if c:
                far = self._far_km(c)
                self.street.fit(c, far or 3, self.area.get_width() or 800, self.area.get_height() or 600)
        self.area.queue_draw()

    def select(self, key):
        self.sel = key
        self._render_card()
        self._render_list(force=True)
        self.area.queue_draw()

    def show_marker(self, m):
        """From a message bubble: put a shared marker on the map and open it."""
        if not self.mstore.get(m["id"]):
            self.mstore.add(m)
            self.mstore.save()
        self.w.view.set_visible_child_name("map")
        self.refresh()
        self.select("mk:" + m["id"])

    # ------------------------------------------------------------ data

    def open(self, source=None, select=None):
        """From a map card on another page: the Map page, showing what that card showed."""
        if source and source in self.src_btns:
            self.src_btns[source].set_active(True)        # its toggled handler refreshes
        self.w.view.set_visible_child_name("map")
        self.refresh()
        if select:
            self.select(select)

    def _gather(self):
        return self.gather(self.age, self.source)

    def gather(self, age, source):
        """(stations, me): what the Map page would show for this age and source (the cards use it too)."""
        w = self.w
        mc = w.cfg["mercury"]
        try:
            msgs = hf_mail.inbox(mc["incoming_dir"], limit=300)
        except OSError:
            msgs = []
        if self.mstore.take_in(msgs, mc.get("mycall", "")):
            self.mstore.save()
        heard = getattr(getattr(w, "aprs_store", None), "heard", {}) or {}
        me = positions.me_from_gps(mc.get("mycall"), getattr(w.systems, "gps", None))
        merged = positions.merge(positions.from_hf(msgs), positions.from_aprs(heard), [me] if me else [])
        here = (me["lat"], me["lon"]) if me else None
        positions.measure(merged, here)
        age_s = dict((k, s) for k, _l, s in positions.AGES)[age]
        return positions.shown(merged, age_s, source), me

    def refresh(self):
        self.stations, self.me = self._gather()
        if self.sel and not self._selected():
            self.sel = None
        n = sum(1 for s in self.stations if s["src"] != "me")
        self.count.set_label(f"{n} · last {dict((k, l) for k, l, _s in positions.AGES)[self.age].lower()}")
        if not self.me:
            self.note.set_label("No GPS fix here: distances and bearings need one. Stations are placed "
                                "from the first one heard.")
        elif not n and not self.mstore.active():
            self.note.set_label("No positions heard in this time. HF mail with a position, or an APRS "
                                "position on VHF, puts a station here. Right-click or long-press to mark a spot.")
        else:
            self.note.set_label("")
        self.note_btn.set_visible(bool(self.note.get_label()))
        self._render_list()
        self._render_card()
        self.area.queue_draw()

    def _tick(self):
        if self.box.get_mapped():
            self._fit_layout()
            if self.mstore.prune():
                self.mstore.save()
            self.refresh()
        return True

    def _selected(self):
        if not self.sel:
            return None
        if self.sel.startswith("mk:"):
            m = self.mstore.get(self.sel[3:])
            return m if m and m in self.mstore.active() else None
        return next((x for x in self.stations if x["call"] == self.sel), None)

    # ------------------------------------------------------------ the list and the card

    def _home(self):
        mc = self.w.cfg["mercury"]
        return (mc.get("peers") or [""])[0].upper()

    def _render_list(self, force=False):
        now = time.time()
        sig = tuple((s["call"], round(s["lat"], 5), round(s["lon"], 5), positions.age_text(now - s["t"]))
                    for s in self.stations) + (self.sel,)
        if sig == self._list_sig and not force:
            return
        self._list_sig = sig
        _clear(self.list)
        home = self._home()
        for s in self.stations:
            kind = kind_of(s, home)
            b = Gtk.Button(css_classes=["flat", "map-row"] + (["current"] if s["call"] == self.sel else [])
                           + (["stale"] if kind != "me" and now - s["t"] > positions.STALE_S else []))
            g = Gtk.Grid(column_spacing=10, row_spacing=2)
            g.attach(Gtk.Box(css_classes=["conv-dot", {"cyan": "cyan", "green": "green", "amber": "orange"}
                                          .get(colour_of(kind), "")], valign=Gtk.Align.CENTER), 0, 0, 1, 1)
            g.attach(Gtk.Label(label=s["call"], xalign=0, hexpand=True, css_classes=["map-call"]), 1, 0, 1, 1)
            right = "you" if kind == "me" else (
                f"{positions.dist_text(s['km'])} {s['brg']:03.0f}°" if s.get("km") is not None else s["grid"])
            g.attach(Gtk.Label(label=right, xalign=1, css_classes=["conv-time"]), 2, 0, 1, 1)
            meta = Gtk.Box(spacing=8)
            for src in s.get("heard", [s["src"]]):
                meta.append(Gtk.Label(label={"hf": "HF", "aprs": "APRS", "me": "GPS"}.get(src, src.upper()),
                                      css_classes=["map-src", src]))
            if s.get("acc"):
                meta.append(Gtk.Label(label=f"±{s['acc']:.0f} m", css_classes=["rs-note"]))
            meta.append(Gtk.Label(label="home" if kind == "home" else
                                  ("now" if kind == "me" else positions.age_text(now - s["t"])),
                                  css_classes=["rs-note"]))
            g.attach(meta, 1, 1, 2, 1)
            b.set_child(g)
            b.connect("clicked", lambda _b, c=s["call"]: self.select(c))
            self.list.append(b)
        act = self.mstore.active()
        if act:
            self.list.append(Gtk.Label(label="MARKERS", xalign=0, margin_top=10, margin_start=8,
                                       css_classes=["rs-section"]))
        for m in sorted(act, key=lambda m: -m["t"]):
            key = "mk:" + m["id"]
            b = Gtk.Button(css_classes=["flat", "map-row"] + (["current"] if key == self.sel else []))
            g = Gtk.Grid(column_spacing=10, row_spacing=2)
            g.attach(Gtk.Box(css_classes=["map-pin-dot", m["kind"]], valign=Gtk.Align.CENTER), 0, 0, 1, 1)
            g.attach(Gtk.Label(label=m["name"], xalign=0, hexpand=True, ellipsize=3), 1, 0, 1, 1)
            dist = self._from_me(m)
            g.attach(Gtk.Label(label=dist, xalign=1, css_classes=["conv-time"]), 2, 0, 1, 1)
            who = f"from {m['from']}" if m.get("from") else "yours"
            g.attach(Gtk.Label(label=f"{markers.KIND_NAME[m['kind']]} · {who}", xalign=0,
                               css_classes=["rs-note"]), 1, 1, 2, 1)
            b.set_child(g)
            b.connect("clicked", lambda _b, k=key: self.select(k))
            self.list.append(b)

    def _from_me(self, p):
        if not self.me:
            return ""
        km = positions.distance_km((self.me["lat"], self.me["lon"]), (p["lat"], p["lon"]))
        brg = positions.bearing_deg((self.me["lat"], self.me["lon"]), (p["lat"], p["lon"]))
        return f"{positions.dist_text(km)} {brg:03.0f}°"

    def _card_head(self, title, chips, right):
        head = Gtk.Box(spacing=10)
        head.append(Gtk.Label(label=title, css_classes=["map-card-call"], ellipsize=3, max_width_chars=18))
        for text, cls in chips:
            head.append(Gtk.Label(label=text, css_classes=["map-src", cls]))
        head.append(Gtk.Box(hexpand=True))
        head.append(Gtk.Label(label=right, css_classes=["rs-note"]))
        close = Gtk.Button(icon_name="window-close-symbolic", css_classes=["flat", "circular"], tooltip_text="Close")
        close.connect("clicked", lambda _b: self.select(None))
        head.append(close)
        self.card.append(head)

    def _card_rows(self, rows):
        grid = Gtk.Grid(column_spacing=14, row_spacing=3, css_classes=["map-card-grid"])
        for i, (k, v) in enumerate(rows):
            grid.attach(Gtk.Label(label=k, xalign=0, css_classes=["rs-section"]), 0, i, 1, 1)
            grid.attach(Gtk.Label(label=v, xalign=0, selectable=True, wrap=True, max_width_chars=30,
                                  css_classes=["map-card-val"]), 1, i, 1, 1)
        self.card.append(grid)

    def _render_card(self):
        _clear(self.card)
        it = self._selected()
        self.card.set_visible(it is not None)
        if it is None:
            return
        if self.sel.startswith("mk:"):
            self._marker_card(it)
            return
        s = it
        now = time.time()
        kind = kind_of(s, self._home())
        chips = [({"hf": "HF MAIL", "aprs": "APRS", "me": "GPS"}.get(src, src.upper()), src)
                 for src in s.get("heard", [s["src"]])]
        self._card_head(s["call"], chips, "now" if kind == "me" else positions.age_text(now - s["t"]) + " ago")
        rows = [("POSITION", f"{s['lat']:.5f}, {s['lon']:.5f}" + (f" · ±{s['acc']:.0f} m" if s.get("acc") else ""))]
        if s.get("km") is not None:
            rows.append(("FROM YOU", f"{positions.dist_text(s['km'])} · bearing {s['brg']:03.0f}° "
                                     f"({positions.compass(s['brg'])})"))
        rows.append(("GRID", s["grid"]))
        self._card_rows(rows)
        btns = Gtk.Box(spacing=8, homogeneous=True, margin_top=4)
        if kind == "me":
            btns.append(_hw("SHARE MY POSITION…", lambda x=s: self._share_position(x, mine=True)))
        else:
            btns.append(_hw("MESSAGE", lambda x=s: self._message(x)))
            btns.append(_hw("SHARE…", lambda x=s: self._share_position(x)))
        self.card.append(btns)

    def _marker_card(self, m):
        exp = ("keeps" if not m.get("exp") else
               f"until {time.strftime('%H:%M %a', time.localtime(m['exp']))}")
        self._card_head(m["name"], [(markers.KIND_NAME[m["kind"]].upper(), "mark-" + m["kind"])],
                        exp)
        rows = []
        if m.get("note"):
            rows.append(("NOTE", m["note"]))
        rows.append(("POSITION", f"{m['lat']:.5f}, {m['lon']:.5f}"))
        d = self._from_me(m)
        if d:
            rows.append(("FROM YOU", d))
        rows.append(("GRID", positions.grid(m["lat"], m["lon"])))
        rows.append(("FROM" if m.get("from") else "SHARED",
                     m["from"] if m.get("from") else (", ".join(m.get("shared") or []) or "not yet")))
        self._card_rows(rows)
        btns = Gtk.Box(spacing=8, homogeneous=True, margin_top=4)
        btns.append(_hw("SHARE…", lambda: self._share_marker(m)))
        btns.append(_hw("HIDE" if m.get("from") else "DELETE", lambda: self._drop_marker(m)))
        self.card.append(btns)

    def _drop_marker(self, m):
        self.mstore.remove(m["id"])
        self.mstore.save()
        self.select(None)
        self.refresh()

    def _message(self, s):
        w = self.w
        if s["src"] == "aprs" and "hf" not in s.get("heard", []) and hasattr(w, "open_aprs"):
            w.view.set_visible_child_name("mail")
            w.open_aprs(s["call"])
            return
        w.view.set_visible_child_name("mail")
        if hasattr(w, "set_msg_band"):
            w.set_msg_band("hf")
        keys = {t["key"] for t in getattr(w, "_threads", [])}
        if s["call"] in keys:
            w.open_thread(s["call"])

    # ------------------------------------------------------------ marking

    def _menu_at(self, x, y):
        pos = self._unproject(x, y)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        pop = Gtk.Popover(child=box, has_arrow=True)
        pop.set_parent(self.area)
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = int(x), int(y), 1, 1
        pop.set_pointing_to(r)

        def item(label, cb, sensitive=True):
            b = Gtk.Button(label=label, css_classes=["flat"], sensitive=sensitive)
            b.get_child().set_xalign(0)
            b.connect("clicked", lambda _b: (pop.popdown(), cb()))
            box.append(b)
        item("Mark here", lambda: self._edit_marker(pos), sensitive=pos is not None)
        item("Mark my position", self._mark_me, sensitive=self.me is not None)
        if pos and self.me:
            d = self._from_me({"lat": pos[0], "lon": pos[1]})
            box.append(Gtk.Label(label=f"From you: {d}", xalign=0, margin_start=10, margin_top=4,
                                 css_classes=["rs-note"]))
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def _mark_me(self):
        if not self.me:
            self.w.alert("No GPS fix", "Mark my position needs a GPS fix (Systems › GPS).")
            return
        self._edit_marker((self.me["lat"], self.me["lon"]))

    def _edit_marker(self, pos):
        if pos is None:
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        kinds, kbtn = _seg([(k, n.upper()) for k, n in markers.KINDS], "meet", lambda _k: None)
        kinds.set_halign(Gtk.Align.CENTER)
        box.append(kinds)
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        try:
            from gi.repository import Adw
            name = Adw.EntryRow(title="Name")
            note = Adw.EntryRow(title="Note (optional)")
        except ImportError:
            name, note = Gtk.Entry(placeholder_text="Name"), Gtk.Entry(placeholder_text="Note")
        name.set_max_length(markers.NAME_MAX) if hasattr(name, "set_max_length") else None
        lb.append(name)
        lb.append(note)
        box.append(lb)
        exp_box = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        exp_box.append(Gtk.Label(label="Expires"))
        exps, ebtn = _seg([(k, l) for k, l, _s in markers.EXPIRES], "24h", lambda _k: None)
        exp_box.append(exps)
        box.append(exp_box)
        where = f"{pos[0]:.5f}, {pos[1]:.5f}"
        d = self._from_me({"lat": pos[0], "lon": pos[1]}) if self.me else ""
        box.append(Gtk.Label(label=where + (f" · {d} from you" if d else ""), css_classes=["rs-note"]))

        def picked(btns):
            return next(k for k, b in btns.items() if b.get_active())

        def done(rid):
            if rid == "cancel":
                return
            kind = picked(kbtn)
            secs = dict((k, s) for k, _l, s in markers.EXPIRES)[picked(ebtn)]
            try:
                m = markers.new(kind, name.get_text(), note.get_text(), pos[0], pos[1],
                                self.w.cfg["mercury"].get("mycall"), secs)
            except ValueError as e:
                self.w.alert("Marker not made", str(e))
                return
            self.mstore.add(m)
            self.mstore.save()
            self.refresh()
            self.select("mk:" + m["id"])
            if rid == "share":
                self._share_marker(m)
        self.w.ask("New marker", "Only on this map until you share it.", done,
                   [("cancel", "Cancel", None), ("save", "Save", None), ("share", "Share…", "suggested")],
                   default="save", extra=box)

    # ------------------------------------------------------------ sharing

    def _picker(self, aprs_ok=False):
        """Tick-boxes for the HF stations (all ticked), and an APRS box when it's allowed. -> (box, chosen())"""
        mc = self.w.cfg["mercury"]
        me = (mc.get("mycall") or "").upper()
        home = self._home()
        calls = [c.upper() for c in hf_mail.all_peers(mc) if c.upper() != me]
        heard = {s["call"]: s for s in self.stations}
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        checks = {}
        for c in calls:
            s = heard.get(c)
            sub = "home" if c == home else (f"heard {positions.age_text(time.time() - s['t'])} ago" if s else
                                            "goes next time it's reached")
            cb = Gtk.CheckButton(label=f"{c}  ·  {sub}", active=True)
            box.append(cb)
            checks[c] = cb
        aprs_cb = None
        if aprs_ok:
            aprs_cb = Gtk.CheckButton(label="Also send on APRS -- public: it shows on aprs.fi", active=False,
                                      margin_top=6)
            box.append(aprs_cb)
        import emcon
        e = getattr(self.w, "_emcon", 1)
        if not emcon.allows(e, "mail_auto"):
            box.append(Gtk.Label(label=f"EMCON {e}: it waits in the outbox until mail is allowed or you SEND NOW.",
                                 wrap=True, xalign=0, max_width_chars=40, css_classes=["rs-note"], margin_top=6))

        def chosen():
            return [c for c, cb in checks.items() if cb.get_active()], bool(aprs_cb and aprs_cb.get_active())
        return box, chosen

    def _queue(self, body, extra, stations, lat=None, lon=None, acc=None):
        home = self._home()
        st = [c for c in stations if c != home]
        to_home = home in stations
        if not st and not to_home:
            return []
        return self.w._queue_to(body, "status", st, to_home=to_home, extra=extra, lat=lat, lon=lon, acc=acc)

    def _share_marker(self, m):
        mine = not m.get("from")
        box, chosen = self._picker(aprs_ok=mine and hasattr(self.w, "_aprs_tx"))

        def done(rid):
            if rid != "share":
                return
            stations, on_aprs = chosen()
            how = self._queue(markers.body(m), markers.headers(m), stations)
            if how:
                m["shared"] = sorted(set(m.get("shared") or []) | set(stations))
                self.mstore.save()
                self.w._log(f"[map] shared marker {m['name']!r} -> {', '.join(how)}")
                self.w.toast(f"Marker queued for {len(how)} station{'s' if len(how) != 1 else ''}")
            if on_aprs:
                self._marker_on_aprs(m)
            self._render_card()
        self.w.ask(f"Share “{m['name']}”", f"{markers.KIND_NAME[m['kind']]} · plain text on the air, "
                   "exact position. Each station gets it as HF mail.", done,
                   [("cancel", "Cancel", None), ("share", "Share", "suggested")], default="share", extra=box)

    def _marker_on_aprs(self, m):
        import aprs
        w = self.w
        a = w.cfg.get("aprs") or {}
        e, lv, me = w._plan_quiet() if hasattr(w, "_plan_quiet") else (getattr(w, "_emcon", 1), 1, 1)
        ok, why = aprs.may_send_position(e, lv, me, a.get("follow_plan", True), True)
        if ok is False:
            w.alert("Not sent on APRS", why[0].upper() + why[1:] + ".")
            return
        info = aprs.object_info(m["name"], m["lat"], m["lon"], m["kind"], m.get("note", ""))

        def go():
            if w._aprs_tx(info):
                w._log(f"[aprs] marker sent: {info}")
                w.toast("Marker sent on APRS")
        w.confirm("Send this marker on APRS?", "APRS is public: it shows on aprs.fi for anyone to see.", go,
                  yes="Send")

    def _share_position(self, s, mine=False):
        box, chosen = self._picker()

        def done(rid):
            if rid != "share":
                return
            stations, _a = chosen()
            if mine:
                how = self._queue(f"My position: {s['lat']:.5f},{s['lon']:.5f}" +
                                  (f" ±{s['acc']:.0f} m" if s.get("acc") else ""), None, stations,
                                  lat=s["lat"], lon=s["lon"], acc=s.get("acc"))
            else:
                how = self._queue(markers.forward_body(s), markers.forward_headers(s), stations)
            if how:
                self.w._log(f"[map] shared position of {s['call']} -> {', '.join(how)}")
                self.w.toast(f"Position queued for {len(how)} station{'s' if len(how) != 1 else ''}")
        what = "your position" if mine else f"where {s['call']} was ({positions.age_text(time.time() - s['t'])} " \
                                            "ago, marked not live)"
        self.w.ask("Share position", f"Sends {what} as HF mail: plain text, exact. Never on APRS.", done,
                   [("cancel", "Cancel", None), ("share", "Share", "suggested")], default="share", extra=box)

    # ------------------------------------------------------------ drawing

    def _far_km(self, c):
        pts = [(s["lat"], s["lon"]) for s in self.stations]
        if self.layers.get("markers"):
            pts += [(m["lat"], m["lon"]) for m in self.mstore.active()]
        return max((positions.distance_km(c, p) for p in pts), default=0) if c else 0

    def _fit_km(self):
        return positions.fit_scale(self._far_km(self._centre()) or 5)

    def _centre(self):
        if self.me:
            return (self.me["lat"], self.me["lon"])
        return (self.stations[0]["lat"], self.stations[0]["lon"]) if self.stations else None

    def _project(self, lat, lon):
        if self._street_on():
            x, y = self.street.project(lat, lon)
            return x, y, 0.0
        centre, outer, radius, cx, cy = self._view
        km = positions.distance_km(centre, (lat, lon))
        brg = positions.bearing_deg(centre, (lat, lon))
        rr = radius * km / outer
        a = math.radians(brg - 90)
        return cx + math.cos(a) * rr, cy + math.sin(a) * rr, rr

    def _unproject(self, x, y):
        if self._street_on():
            return self.street.unproject(x, y)
        if not self._view or not self._view[0]:
            return None
        centre, outer, radius, cx, cy = self._view
        dx, dy = x - cx, y - cy
        km = math.hypot(dx, dy) / radius * outer
        brg = (math.degrees(math.atan2(dx, -dy)) + 360) % 360
        return positions.destination(centre[0], centre[1], brg, km)

    def _draw(self, _area, cr, wd, ht):
        street = self._street_on()
        centre = self._centre()
        radius = max(40, min(wd, ht) / 2 - 46)
        cr.select_font_face("Share Tech Mono")
        cr.set_font_size(11)
        ring_boxes = []
        if street:
            # the map is underneath; rings sit on this station, scaled to the map
            if centre:
                cx, cy = self.street.project(*centre)
                ppk = self.street.px_per_km(*centre)
                outer = radius / ppk
            else:
                cx, cy, outer, ppk = wd / 2, ht / 2, 5, radius / 5
            self._view = (centre, outer, radius, cx, cy)
            if centre and self.layers.get("grid"):
                self._draw_grid(cr, centre, outer, radius, cx, cy, clip=False)
            if centre and self.layers.get("rings"):
                self._draw_rings(cr, outer, radius, cx, cy, ring_boxes, ticks=False)
        else:
            _rgb(cr, "bg")
            cr.paint()
            cx, cy = wd / 2, ht / 2
            outer = self.outer_km or self._fit_km()
            self._view = (centre, outer, radius, cx, cy)
            if centre and self.layers.get("grid"):
                self._draw_grid(cr, centre, outer, radius, cx, cy)
            if self.layers.get("rings"):
                self._draw_rings(cr, outer, radius, cx, cy, ring_boxes)
        self._hits = []
        if centre is None:
            return
        home = self._home()
        now = time.time()
        cr.set_font_size(12)
        taken = list(ring_boxes)                      # label boxes drawn so far: nudge new ones clear
        if self.layers.get("markers"):
            for m in self.mstore.active():
                x, y, rr = self._project(m["lat"], m["lon"])
                if not street and rr > radius + 20:
                    continue
                self._pin(cr, x, y, m)
                if self.layers.get("labels"):
                    self._label(cr, x + 12, y - 14, m["name"], MARK_COL.get(m["kind"], "note"), 1.0, taken)
                self._hits.append((x, y - 14, "mk:" + m["id"]))
        for s in sorted(self.stations, key=lambda x: x["src"] == "me"):
            kind = kind_of(s, home)
            if kind == "me" and not street:
                x, y = cx, cy
            else:
                x, y, rr = self._project(s["lat"], s["lon"])
                if not street and rr > radius:            # past the edge: on the edge, pointing the way
                    k = radius / rr
                    x, y = cx + (x - cx) * k, cy + (y - cy) * k
            alpha = 0.45 if kind != "me" and now - s["t"] > positions.STALE_S else 1.0
            col = colour_of(kind)
            if s["call"] == self.sel and kind != "me" and self.me:
                _rgb(cr, col, 0.8)
                cr.set_dash([6, 5])
                cr.set_line_width(1.5)
                cr.new_path()
                cr.move_to(cx, cy)
                cr.line_to(x, y)
                cr.stroke()
                cr.set_dash([])
            self._marker(cr, kind, x, y, alpha, s, outer, radius)
            if self.layers.get("labels") or s["call"] == self.sel:
                label = "YOU" if kind == "me" else s["call"]
                if kind != "me" and s.get("km") is not None:
                    label += f" · {positions.dist_text(s['km']).upper()} {s['brg']:03.0f}°"
                self._label(cr, x + 14, y + 4, label, "text" if kind != "me" else "cyan", alpha, taken,
                            must=kind in ("me", "home") or s["call"] == self.sel)
            self._hits.append((x, y, s["call"]))

    def _label(self, cr, lx, ly, text, colour, alpha, taken, must=True):
        """Draw a label clear of the ones already drawn (nudged down). must=False: leave it off if
        there's no clear spot -- the station's still there, tap it for its name (Dec 18)."""
        ext = cr.text_extents(text)
        for _i in range(8):
            box = (lx, ly - ext.height, lx + ext.x_advance, ly + 3)
            if not any(box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for b in taken):
                break
            ly += ext.height + 5
        else:
            if not must:
                return False
        taken.append((lx, ly - ext.height, lx + ext.x_advance, ly + 3))
        # a dark outline first: readable over the street map's own place names
        cr.new_path()
        cr.move_to(lx, ly)
        cr.text_path(text)
        _rgb(cr, "bg", 0.85 * alpha)
        cr.set_line_width(3.5)
        cr.set_line_join(1)                       # round
        cr.stroke()
        _rgb(cr, colour, alpha)
        cr.new_path()
        cr.move_to(lx, ly)
        cr.show_text(text)
        cr.new_path()
        return True

    def _draw_rings(self, cr, outer, radius, cx, cy, ring_boxes, ticks=True):
        cr.set_line_width(1.2)
        # on the plot the edge ring marks the scale; on the street map only round distances
        rings = positions.rings_for(outer) if ticks else [r for r in positions.NICE_KM if r <= outer][-4:]
        for r in rings:
            rr = radius * r / outer
            _rgb(cr, "ring")
            cr.new_path()
            cr.arc(cx, cy, rr, 0, 2 * math.pi)
            cr.stroke()
            t = positions.dist_text(r).upper()
            ext = cr.text_extents(t)
            _rgb(cr, "lbl")
            cr.move_to(cx + 5, cy + rr - 5)            # just inside the ring, below centre
            cr.show_text(t)
            cr.new_path()
            ring_boxes.append((cx + 5, cy + rr - 5 - ext.height, cx + 5 + ext.x_advance, cy + rr - 2))
        for d in (range(0, 360, 10) if ticks else ()):    # bearing ticks every 10°, numbers every 30°
            a = math.radians(d - 90)
            r1 = radius - (14 if d % 30 == 0 else 7)
            _rgb(cr, "tick")
            cr.new_path()
            cr.move_to(cx + math.cos(a) * r1, cy + math.sin(a) * r1)
            cr.line_to(cx + math.cos(a) * (radius + 2), cy + math.sin(a) * (radius + 2))
            cr.stroke()
            if d % 30 == 0:
                t = f"{d:03d}"
                ext = cr.text_extents(t)
                _rgb(cr, "lbl")
                cr.move_to(cx + math.cos(a) * (radius + 18) - ext.width / 2,
                           cy + math.sin(a) * (radius + 18) + ext.height / 2)
                cr.show_text(t)
                cr.new_path()

    def _draw_grid(self, cr, centre, outer, radius, cx, cy, clip=True):
        """Maidenhead squares (2° x 1°), and the 6-character ones when zoomed in close."""
        fine = outer <= 25
        dlon, dlat = (2 / 24, 1 / 24) if fine else (2.0, 1.0)
        span_lat = outer / 111.0 * 1.6
        span_lon = span_lat / max(0.2, math.cos(math.radians(centre[0])))
        lat0 = math.floor((centre[0] - span_lat) / dlat) * dlat
        lon0 = math.floor((centre[1] - span_lon) / dlon) * dlon
        nlat = int(2 * span_lat / dlat) + 2
        nlon = int(2 * span_lon / dlon) + 2
        if nlat * nlon > 900:
            return
        cr.save()
        if clip:
            cr.arc(cx, cy, radius, 0, 2 * math.pi)
            cr.clip()
        cr.new_path()
        _rgb(cr, "grid")
        cr.set_line_width(1)
        cr.set_dash([3, 6])
        steps = 24
        for i in range(nlat + 1):                       # lines of latitude
            la = lat0 + i * dlat
            for j in range(steps + 1):
                lo = lon0 + (nlon * dlon) * j / steps
                x, y, _r = self._project(la, lo)
                (cr.move_to if j == 0 else cr.line_to)(x, y)
            cr.stroke()
        for i in range(nlon + 1):                       # and longitude
            lo = lon0 + i * dlon
            for j in range(steps + 1):
                la = lat0 + (nlat * dlat) * j / steps
                x, y, _r = self._project(la, lo)
                (cr.move_to if j == 0 else cr.line_to)(x, y)
            cr.stroke()
        cr.set_dash([])
        cr.set_font_size(12 if not fine else 10)
        _rgb(cr, "gridlbl")
        for i in range(nlat):
            for j in range(nlon):
                la, lo = lat0 + (i + 0.5) * dlat, lon0 + (j + 0.5) * dlon
                x, y, rr = self._project(la, lo)
                if clip and rr > radius - 10:
                    continue
                g = positions.grid(la, lo)[:6 if fine else 4]
                ext = cr.text_extents(g)
                cr.move_to(x - ext.width / 2, y + ext.height / 2)
                cr.show_text(g)
                cr.new_path()
        cr.restore()

    def _pin(self, cr, x, y, m):
        col = MARK_COL.get(m["kind"], "note")
        sel = self.sel == "mk:" + m["id"]
        cr.new_path()
        cr.move_to(x, y)                                # the tip sits on the spot
        cr.curve_to(x - 4, y - 8, x - 11, y - 12, x - 11, y - 20)
        cr.arc(x, y - 20, 11, math.pi, 0)
        cr.curve_to(x + 11, y - 12, x + 4, y - 8, x, y)
        cr.close_path()
        cr.set_source_rgba(0.086, 0.094, 0.106, 1)
        cr.fill_preserve()
        _rgb(cr, col)
        cr.set_line_width(3 if sel else 2)
        cr.stroke()
        cr.new_path()
        _rgb(cr, col)
        cr.arc(x, y - 20, 4, 0, 2 * math.pi)
        cr.fill()

    def _marker(self, cr, kind, x, y, alpha, s, outer, radius):
        col = colour_of(kind)
        cr.set_line_width(2.5)
        cr.new_path()
        if kind == "me":
            if s.get("acc"):
                ra = max(10, radius * (s["acc"] / 1000.0) / outer)
                _rgb(cr, "cyan", 0.10)
                cr.arc(x, y, ra, 0, 2 * math.pi)
                cr.fill_preserve()
                _rgb(cr, "cyan", 0.45)
                cr.set_line_width(1)
                cr.stroke()
            _rgb(cr, "cyan")
            cr.new_path()
            cr.arc(x, y, 7, 0, 2 * math.pi)
            cr.fill()
            return
        if kind in ("hf", "home"):
            cr.move_to(x, y - 10)
            cr.line_to(x + 10, y)
            cr.line_to(x, y + 10)
            cr.line_to(x - 10, y)
            cr.close_path()
            cr.set_source_rgba(0.165, 0.122, 0.055, alpha)
            cr.fill_preserve()
            _rgb(cr, col, alpha)
            cr.stroke()
            if s["call"] == self.sel:
                _rgb(cr, col, 0.7 * alpha)
                cr.set_line_width(1.5)
                cr.new_path()
                cr.arc(x, y, 18, 0, 2 * math.pi)
                cr.stroke()
            return
        cr.arc(x, y, 6, 0, 2 * math.pi)
        cr.set_source_rgba(0.047, 0.051, 0.059, alpha)
        cr.fill_preserve()
        _rgb(cr, col, alpha)
        cr.stroke()
        if s["call"] == self.sel:
            cr.set_line_width(1.5)
            cr.new_path()
            cr.arc(x, y, 16, 0, 2 * math.pi)
            cr.stroke()

    def _tap(self, _g, _n, x, y):
        best, d = None, 26
        for hx, hy, key in self._hits:
            dd = math.hypot(hx - x, hy - y)
            if dd < d:
                best, d = key, dd
        self.select(best)
