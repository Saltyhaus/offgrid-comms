"""
A frequency readout you can tune: point at a digit and turn the mouse wheel
(up = higher), or click a digit to pick it and use the wheel anywhere on the
dial or the Up/Down keys (Left/Right move to the next digit). On a touch
screen, drag a digit up or down.

    dial = FreqDial(digits=9, on_change=lambda hz: ..., low=100_000, high=470_000_000)
    dial.set_hz(14074000)        # from the radio; ignored for a moment while you're tuning
    dial.set_hz(None)            # "-- MHz"

on_change(hz) is called once you stop for a quarter second.
"""

import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

SETTLE_MS = 250
HOLD_S = 1.5                     # radio readings don't jump the dial back while you tune
DRAG_PX = 18                     # touch: one step per this much drag


def group(hz, digits):
    """(char, place) for each digit, with a ('.', None) after the MHz and kHz digits and
    leading zeros above 1 MHz blanked: 7074000, 8 -> ' 7.074.000'."""
    s = f"{int(hz):0{digits}d}"[-digits:]
    out, lead = [], True
    for i, ch in enumerate(s):
        place = 10 ** (digits - 1 - i)
        if lead and ch == "0" and place > 1_000_000:
            out.append((" ", place))
        else:
            lead = False
            out.append((ch, place))
        if place in (1_000_000, 1_000):
            out.append((".", None))
    return out


def x_in(widget, parent):
    """widget's left edge in parent's coordinates, or None. translate_coordinates gives (ok, x, y) on some
    PyGObject/GTK versions and (x, y) -- or None -- on others."""
    try:
        r = widget.translate_coordinates(parent, 0, 0)
    except (TypeError, ValueError):
        return None
    if not r:
        return None
    if len(r) == 3:
        return r[1] if r[0] else None
    return r[0]


def step(hz, place, n, low, high):
    return max(low, min(high, int(hz) + place * n))


class FreqDial(Gtk.Box):
    def __init__(self, digits=8, on_change=None, low=0, high=None, css="big-readout"):
        super().__init__(spacing=0, focusable=True, valign=Gtk.Align.CENTER, halign=Gtk.Align.START)
        self.digits, self.on_change = digits, on_change
        self.low, self.high = low, high or (10 ** digits - 1)
        self.hz = None
        self.sel = 1000                          # the digit the wheel/keys move (1 kHz to start)
        self._touched = 0.0
        self._timer = None
        self._cells = []
        self.add_css_class("freq-dial")
        if css:
            self.add_css_class(css)
        self.unit = Gtk.Label(label=" MHz")
        self.none = Gtk.Label(label="-- . --- MHz")
        self.append(self.none)
        self.set_tooltip_text("Point at a digit and turn the mouse wheel to tune (or drag it on a touch screen). "
                              "Click a digit, then Up/Down keys.")

        sc = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL
                                           | Gtk.EventControllerScrollFlags.DISCRETE)
        sc.connect("scroll", self._scroll)
        self.add_controller(sc)
        mo = Gtk.EventControllerMotion()
        mo.connect("motion", self._hover)
        mo.connect("leave", lambda *_a: self._mark(None))
        self.add_controller(mo)
        ck = Gtk.GestureClick()
        ck.connect("pressed", self._click)
        self.add_controller(ck)
        dr = Gtk.GestureDrag()
        dr.set_touch_only(True)
        dr.connect("drag-begin", self._drag_begin)
        dr.connect("drag-update", self._drag_update)
        self.add_controller(dr)
        kc = Gtk.EventControllerKey()
        kc.connect("key-pressed", self._key)
        self.add_controller(kc)
        self._hover_place = None

    # ------------------------------------------------------------ showing

    def set_hz(self, hz, force=False):
        if not force and time.monotonic() - self._touched < HOLD_S:
            return
        self.hz = int(hz) if hz else None
        self._draw()

    def tuning(self):
        return time.monotonic() - self._touched < HOLD_S

    # a USB knob (or anything else) tuning the dial
    def nudge(self, n, place=None):
        """n steps of the selected digit (or PLACE): what a knob click does."""
        self._move(place or self.sel, int(n))

    def set_step(self, place):
        """Which digit the knob, the wheel and Up/Down move: 10, 100, 1000 ... Hz."""
        if place and place != self.sel:
            self.sel = int(place)
            self._draw()

    def _draw(self):
        # same layout as now (the usual case: a new reading, a tuning step): change the digits in place, so
        # the one under the pointer stays put -- rebuilding them lost track of it between wheel clicks
        if self.hz is not None and self._cells:
            parts = group(self.hz, self.digits)
            if [p for _c, p in parts] == [p for _l, p in self._cells]:
                for (lab, place), (ch, _p) in zip(self._cells, parts):
                    if lab.get_label() != ch:
                        lab.set_label(ch)
                    if place:
                        (lab.add_css_class if place == self.sel else lab.remove_css_class)("freq-sel")
                return
        child = self.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.remove(child)
            child = nxt
        self._cells = []
        if self.hz is None:
            self.append(self.none)
            return
        for ch, place in group(self.hz, self.digits):
            lab = Gtk.Label(label=ch)
            lab.add_css_class("freq-digit" if place else "freq-dot")
            if place == self.sel:
                lab.add_css_class("freq-sel")
            self._cells.append((lab, place))
            self.append(lab)
        self.append(self.unit)

    def _place_at(self, x):
        laid_out = False
        for lab, place in self._cells:
            w = lab.get_width()
            if w <= 0:
                continue
            laid_out = True
            bx = x_in(lab, self)
            if bx is not None and bx <= x < bx + w:
                return place
        # digits just redrawn and not placed yet: keep the one we had rather than drop to the selected one
        return None if laid_out else self._hover_place

    def _mark(self, place):
        self._hover_place = place
        for lab, p in self._cells:
            if p is None:
                continue
            (lab.add_css_class if p == place else lab.remove_css_class)("freq-hover")

    # ------------------------------------------------------------ tuning

    def _move(self, place, n):
        if self.hz is None or not place or not n:
            return
        self.hz = step(self.hz, place, n, self.low, self.high)
        self._touched = time.monotonic()
        self._draw()
        self._mark(self._hover_place)
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(SETTLE_MS, self._fire)

    def _fire(self):
        self._timer = None
        self._touched = time.monotonic()
        if self.on_change and self.hz is not None:
            self.on_change(self.hz)
        return False

    def _scroll(self, _ctl, _dx, dy):
        n = -int(dy) if dy else 0
        if n == 0 and dy:
            n = -1 if dy > 0 else 1
        self._move(self._hover_place or self.sel, n)
        return True

    def _hover(self, _c, x, _y):
        self._mark(self._place_at(x))

    def _click(self, _g, _n, x, _y):
        place = self._place_at(x)
        if place:
            self.sel = place
            self._draw()
        self.grab_focus()

    def _drag_begin(self, _g, x, _y):
        self._drag_place = self._place_at(x) or self.sel
        self._drag_done = 0

    def _drag_update(self, _g, _ox, oy):
        steps = int(-oy / DRAG_PX)
        if steps != self._drag_done:
            self._move(self._drag_place, steps - self._drag_done)
            self._drag_done = steps

    def _key(self, _c, keyval, _code, _state):
        places = [p for _l, p in self._cells if p]
        if keyval in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            self._move(self.sel, 1)
        elif keyval in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            self._move(self.sel, -1)
        elif keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and places:
            i = places.index(self.sel) if self.sel in places else 0
            i = max(0, min(len(places) - 1, i + (-1 if keyval == Gdk.KEY_Left else 1)))
            self.sel = places[i]
            self._draw()
        else:
            return False
        return True
