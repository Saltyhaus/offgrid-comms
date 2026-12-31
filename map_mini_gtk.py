"""
A small map card for large screens: the same plot as the Map page (rings
from this station, stations and markers), no street map, nothing to set.
Tap it, or OPEN MAP, for the Map page showing the same thing.

  VHF tab (Radio)  the VHF stations heard in the last hour, with a short list
                   beside the plot: call, distance and bearing, how long ago
  Radio, HF tab    the HF stations (positions in HF mail) from the last 24 hours
  Plan & Nets      everyone from the last 6 hours, and your markers

STREET (in the card's corner, only when a map area is downloaded): the plot's
rings and stations over the street map. Off by default; each card remembers it
(cfg["map"]["card_street"]).

It only shows where there's room (the page decides: see set_shown); on the
tablet the full Map page is one tap away on the rail. It reads; it never sends.
"""

import math
import time

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

import positions  # noqa: E402
from map_page_gtk import MARK_COL, _rgb, colour_of, kind_of  # noqa: E402

REFRESH_S = 5
EMPTY = {"aprs": "No VHF stations heard in the last hour.",
         "hf": "No HF positions in the last 24 hours (they come with HF mail that carries one)."}
ROW_H = 26             # one station row in the list beside the plot
CARD_EXTRA = 96        # the card around the plot: title row, padding, spacing
PLOT_MIN, PLOT_MAX = 110, 240


def plot_height(spare):
    """How tall the plot can be in `spare` px under the screens -- None: not worth showing."""
    h = int(spare) - CARD_EXTRA
    return None if h < PLOT_MIN else min(h, PLOT_MAX)


MIN_H = 860            # only with this much height for the page (the MSI; not the tablet in landscape)
LABELS_MAX = 8          # more stations than this: no labels on the plot (the list has them)


def summary(stations, me, now=None):
    """The card's one line: how many, and the nearest one (or why there's nothing)."""
    now = now or time.time()
    others = [s for s in stations if s["src"] != "me"]
    if not others:
        return "Nothing heard in this time" + ("" if me else " · no GPS fix")
    n = f"{len(others)} station" + ("" if len(others) == 1 else "s")
    near = [s for s in others if s.get("km") is not None]
    if not near:
        return n + " · no GPS fix here"
    s = min(near, key=lambda x: x["km"])
    return f"{n} · nearest {s['call']} {positions.dist_text(s['km'])} {s['brg']:03.0f}°"


def rows(stations, n, now=None, enc=()):
    """The list beside the plot: (call, 'distance  bearing', age), newest first. enc: the
    encrypted links' (start, end) from the signal log -- an HF position that came in
    during one says ENC."""
    import signal_log
    now = now or time.time()
    out = []
    for s in stations:
        if s["src"] == "me":
            continue
        where = f"{positions.dist_text(s['km'])} {s['brg']:03.0f}°" if s.get("km") is not None else s["grid"][:6]
        age = positions.age_text(now - s["t"])
        if enc and s["src"] == "hf" and signal_log.in_windows(s["t"], enc):
            age += " · ENC"
        out.append((s["call"], where, age))
        if len(out) >= n:
            break
    return out


def room_ok(w):
    from rig_display_gtk import room_height
    return room_height(w) >= MIN_H


class MiniMap:
    def __init__(self, w, title, source="all", age="6h", list_rows=0, height=220, key=None):
        self.w = w
        self.key = key or source
        self.street = None                      # map_street_gtk.StreetMap, made the first time STREET goes on
        self.source, self.age, self.list_rows = source, age, list_rows
        self._rows0, self._h = list_rows, height
        self.stations, self.me = [], None
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                           css_classes=["msg-card", "net-card", "map-mini"], visible=False)
        head = Gtk.Box(spacing=8)
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        top.append(Gtk.Label(label=title, xalign=0, css_classes=["rs-section"]))
        self.line = Gtk.Label(xalign=0, css_classes=["rs-note"], ellipsize=Pango.EllipsizeMode.END)
        top.append(self.line)
        head.append(top)
        self.street_btn = Gtk.ToggleButton(label="STREET", css_classes=["rig-hw", "small"], valign=Gtk.Align.CENTER,
                                           active=self._street_saved(), visible=False,
                                           tooltip_text="Show the street map under the rings")
        self.street_btn.connect("toggled", lambda b: self._set_street(b.get_active()))
        head.append(self.street_btn)
        b = Gtk.Button(label="OPEN MAP", css_classes=["rig-hw", "small"], valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda _b: self.open())
        head.append(b)
        self.box.append(head)

        body = Gtk.Box(spacing=12)
        self.area = Gtk.DrawingArea(hexpand=True, height_request=height, css_classes=["map-plot", "map-mini-plot"])
        self.area.set_draw_func(self._draw)
        self.area.update_property([Gtk.AccessibleProperty.LABEL], [f"{title}: stations by distance and bearing"])
        tap = Gtk.GestureClick()
        tap.connect("released", lambda *_a: self.open())
        self.area.add_controller(tap)
        self.area.set_cursor_from_name("pointer")
        # the street map sits under the plot when STREET is on (the plot then draws without its background)
        self.under = Gtk.Stack(hexpand=True)
        self.under.add_named(Gtk.Box(), "none")
        self.over = Gtk.Overlay(hexpand=True, css_classes=["map-mini-frame"])
        self.over.set_child(self.under)
        self.over.add_overlay(self.area)
        self.over.set_measure_overlay(self.area, True)
        body.append(self.over)
        self.list = None
        if list_rows:
            self.over.set_hexpand(False)
            self.under.set_hexpand(False)
            self.area.set_hexpand(False)
            self.area.set_size_request(height + 80, height)
            self.list = Gtk.Grid(column_spacing=24, row_spacing=6, hexpand=True, halign=Gtk.Align.START,
                                 valign=Gtk.Align.START, css_classes=["map-mini-list"])
            body.append(self.list)
        self.box.append(body)
        self._sig = None
        GLib.timeout_add_seconds(REFRESH_S, self._tick)

    # ------------------------------------------------------------ the page's side

    def set_height(self, h):
        """The plot's height for the room there is (Dec 18: the tablet has ~150 px under the screens,
        not 240) -- fewer list rows when it's short."""
        h = int(h)
        if h == self._h:
            return
        self._h = h
        if self.list is not None:
            self.area.set_size_request(h + 80, h)
            self.list_rows = max(2, min(self._rows0, (h - 6) // ROW_H))
        else:
            self.area.set_size_request(-1, h)
        self._sig = None
        if self.box.get_visible():
            self.refresh()

    def set_shown(self, on):
        """The page says whether there's room. Coming into view, it reads straight away."""
        if on != self.box.get_visible():
            self.box.set_visible(on)
            if on:
                self._street_check()
                self.refresh()

    # ------------------------------------------------------------ STREET

    def _street_saved(self):
        return bool(((self.w.cfg.get("map") or {}).get("card_street") or {}).get(self.key))

    def _street_check(self):
        """STREET only shows when there's a street map to show (libshumate and a downloaded area)."""
        try:
            import map_areas
            import map_street_gtk
            have = map_street_gtk.shumate_here() and bool(map_areas.usable())
        except Exception:          # noqa: BLE001
            have = False
        self.street_btn.set_visible(have)
        if not have and self.street is not None:
            self.under.set_visible_child_name("none")
        elif have and self.street_btn.get_active():
            self._set_street(True, save=False)

    def _street_on(self):
        return self.street is not None and self.street_btn.get_visible() and self.street_btn.get_active()

    def _set_street(self, on, save=True):
        if save:
            import config as cfgmod
            self.w.cfg.setdefault("map", {}).setdefault("card_street", {})[self.key] = bool(on)
            cfgmod.save_config(self.w.cfg, changed=["map"])
        if on and self.street is None:
            try:
                import map_street_gtk
                st = map_street_gtk.StreetMap()
                if not st.load():
                    self.street_btn.set_active(False)
                    return
            except Exception as e:  # noqa: BLE001
                self.w._log(f"[map] street map for the {self.key} card: {e}")
                self.street_btn.set_active(False)
                return
            st.map.set_can_target(False)          # a tap on the card opens the Map page; no dragging here
            self.street = st
            self.under.add_named(st.map, "street")
            for prop in ("zoom-level", "latitude", "longitude"):
                st.viewport.connect(f"notify::{prop}", lambda *_a: self.area.queue_draw())
        self.under.set_visible_child_name("street" if on and self.street else "none")
        self._fit_street()
        self.area.queue_draw()

    def _fit_street(self, outer=None):
        if not self._street_on():
            return
        c = self._centre()
        if c is None:
            return
        outer = outer or self._outer(c)
        w, h = self.area.get_width() or 320, self.area.get_height() or 240
        # the plot's outer ring sits ~12 px in from the edge; StreetMap.fit leaves 50, so ask for a bit more
        self.street.fit(c, outer * (min(w, h) / 2 - 50) / max(1, min(w, h) / 2 - 12) / 1.1, w, h)

    def open(self):
        mp = getattr(self.w, "map_page", None)
        if mp is not None:
            mp.open(self.source)

    # ------------------------------------------------------------ data

    def _tick(self):
        if self.box.get_visible() and self.box.get_mapped():
            self.refresh()
        return True

    def refresh(self):
        mp = getattr(self.w, "map_page", None)
        if mp is None:
            return
        try:
            self.stations, self.me = mp.gather(self.age, self.source)
        except Exception:          # noqa: BLE001 -- a glance card: never worth an error dialog
            self.stations, self.me = [], None
        self.line.set_label(summary(self.stations, self.me))
        self._fit_street()
        if self.list is not None:
            self._render_list()
        self.area.queue_draw()

    def _render_list(self):
        log = getattr(self.w, "signal_log", None)
        enc = log.enc_windows() if log is not None and self.source in ("hf", "all") else ()
        got = rows(self.stations, self.list_rows, enc=enc)
        if got == self._sig:
            return
        self._sig = got
        child = self.list.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.list.remove(child)
            child = nxt
        if not got:
            self.list.attach(Gtk.Label(label=EMPTY.get(self.source, "Nothing heard yet."), xalign=0, wrap=True,
                                       css_classes=["rs-note"]), 0, 0, 3, 1)
            return
        for c, h in enumerate(("STATION", "FROM HERE", "HEARD")):
            self.list.attach(Gtk.Label(label=h, xalign=1 if c == 2 else 0, css_classes=["rs-section"]), c, 0, 1, 1)
        for i, (call, where, age) in enumerate(got, start=1):
            self.list.attach(Gtk.Label(label=call, xalign=0, css_classes=["map-call"]), 0, i, 1, 1)
            self.list.attach(Gtk.Label(label=where, xalign=0, css_classes=["map-card-val"]), 1, i, 1, 1)
            self.list.attach(Gtk.Label(label=age, xalign=1, css_classes=["rs-note"] + (["enc-meta"] if
                                                                                    "ENC" in age else [])), 2, i, 1, 1)

    # ------------------------------------------------------------ drawing

    def _markers(self):
        mp = getattr(self.w, "map_page", None)
        if mp is None or self.source == "aprs" or not mp.layers.get("markers"):
            return []
        return mp.mstore.active()

    def _centre(self):
        if self.me:
            return self.me["lat"], self.me["lon"]
        return (self.stations[0]["lat"], self.stations[0]["lon"]) if self.stations else None

    def _outer(self, centre):
        pts = [(s["lat"], s["lon"]) for s in self.stations] + [(m["lat"], m["lon"]) for m in self._markers()]
        far = max((positions.distance_km(centre, p) for p in pts), default=0) if centre else 0
        return positions.fit_scale(far or 5)

    def _draw(self, _a, cr, wd, ht):
        street = self._street_on()
        if not street:
            _rgb(cr, "bg")
            cr.paint()
        cr.select_font_face("Share Tech Mono")
        cr.set_font_size(11)
        centre = self._centre()
        cx, cy = wd / 2, ht / 2
        radius = max(30, min(wd, ht) / 2 - 12)
        marks = self._markers()
        outer = self._outer(centre) if centre else positions.fit_scale(5)
        if street and centre:
            # on the street map: the map decides where things are; rings at true size round us
            cx, cy = self.street.project(*centre)
            radius = outer * self.street.px_per_km(*centre)
        # rings, the outer one labelled; a north tick
        cr.set_line_width(1)
        for r in positions.rings_for(outer):
            _rgb(cr, "ring")
            cr.new_path()
            cr.arc(cx, cy, radius * r / outer, 0, 2 * math.pi)
            cr.stroke()
        _rgb(cr, "lbl")
        t = positions.dist_text(outer).upper()
        cr.move_to(cx + 4, cy + radius - 4)
        cr.show_text(t)
        cr.new_path()
        _rgb(cr, "tick")
        cr.move_to(cx, cy - radius - 2)
        cr.line_to(cx, cy - radius + 8)
        cr.stroke()
        _rgb(cr, "lbl")
        cr.move_to(cx - 3, cy - radius + 20)
        cr.show_text("N")
        cr.new_path()
        if centre is None:
            _rgb(cr, "dim")
            cr.set_font_size(12)
            t = "NO POSITIONS YET"
            ext = cr.text_extents(t)
            cr.move_to(cx - ext.width / 2, cy + ext.height / 2)
            cr.show_text(t)
            cr.new_path()
            return

        def place(lat, lon):
            if street:
                return self.street.project(lat, lon)
            km = positions.distance_km(centre, (lat, lon))
            rr = min(radius, radius * km / outer)
            a = math.radians(positions.bearing_deg(centre, (lat, lon)) - 90)
            return cx + math.cos(a) * rr, cy + math.sin(a) * rr

        for m in marks:
            x, y = place(m["lat"], m["lon"])
            _rgb(cr, MARK_COL.get(m["kind"], "note"))
            cr.new_path()
            cr.move_to(x, y)
            cr.line_to(x - 4, y - 8)
            cr.arc(x, y - 9, 4, math.pi, 0)
            cr.close_path()
            cr.fill()
        home = (self.w.cfg["mercury"].get("peers") or [""])[0].upper()
        now = time.time()
        others = [s for s in self.stations if s["src"] != "me"]
        labels = len(others) <= LABELS_MAX and self.list is None
        taken = []                                   # label boxes so far: the Map page's nudge keeps them apart
        cr.set_font_size(11)
        for s in others:
            kind = kind_of(s, home)
            x, y = place(s["lat"], s["lon"])
            alpha = 0.45 if now - s["t"] > positions.STALE_S else 1.0
            col = colour_of(kind)
            cr.new_path()
            cr.set_line_width(2)
            if kind in ("hf", "home"):
                cr.move_to(x, y - 6)
                cr.line_to(x + 6, y)
                cr.line_to(x, y + 6)
                cr.line_to(x - 6, y)
                cr.close_path()
            else:
                cr.arc(x, y, 4.5, 0, 2 * math.pi)
            cr.set_source_rgba(0.047, 0.051, 0.059, alpha)
            cr.fill_preserve()
            _rgb(cr, col, alpha)
            cr.stroke()
            if labels:
                self.w.map_page._label(cr, x + 9, y + 4, s["call"], "text", alpha, taken)
        if self.me:
            _rgb(cr, "cyan")
            cr.new_path()
            cr.arc(cx, cy, 5, 0, 2 * math.pi)
            cr.fill()
