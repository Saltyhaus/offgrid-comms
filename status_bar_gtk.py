"""
The Console theme's status bar (see status_bar.py for what it shows and
why). Icons with a light; words only when something needs you; tap an icon
for details and a way to it. The TX audio check keeps its own button and
popover (Fix, level slider, Balanced) -- it's moved into this bar while the
Console theme is on, and back to the classic status line when it's off.
"""

import os
from datetime import datetime, timezone

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Pango, Gdk, GLib, Gtk  # noqa: E402

import status_bar  # noqa: E402

# our own icons ship in assets/icons (newer GNOME icon themes dropped several stock names, which
# left blank squares); the stock names are only a fallback
ICONS = {
    "panel": ["ogc-controls-symbolic", "sidebar-show-right-symbolic"],    # the radio side panel (TX-500)
    "cat": ["ogc-radio-symbolic", "audio-card-symbolic"],
    "audio": ["ogc-speaker-symbolic", "audio-speakers-symbolic"],
    "mercury": ["ogc-wave-symbolic", "network-transmit-receive-symbolic"],
    "vhf": ["ogc-antenna-symbolic", "network-wireless-symbolic"],
    "outbox": ["ogc-mail-symbolic", "mail-unread-symbolic"],
    "home": ["ogc-home-symbolic", "go-home-symbolic"],
    "gps": ["ogc-pin-symbolic", "find-location-symbolic"],
    "battery": ["ogc-battery-symbolic", "battery-symbolic"],
    "net": ["ogc-bell-symbolic", "alarm-symbolic"],
}
DOTS = ("green", "orange", "red")
ICON_PX = 20            # a touch bigger than the 16 px default, next to the clock
ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icons")
_added = False


def _theme():
    global _added
    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    if not _added:
        theme.add_search_path(ICON_DIR)
        _added = True
    return theme


def icon_name(key):
    names = ICONS.get(key) or ["dialog-information-symbolic"]
    try:
        theme = _theme()
        for n in names:
            if theme.has_icon(n):
                return n
    except (TypeError, AttributeError):
        pass
    return names[0]


class Icon:
    def __init__(self, bar, key):
        self.bar, self.key, self.page = bar, key, None
        self.image = Gtk.Image.new_from_icon_name(icon_name(key))
        self.image.set_pixel_size(ICON_PX)
        self.words = Gtk.Label(visible=False, css_classes=["sb-words"])
        inner = Gtk.Box(spacing=6)
        inner.append(self.image)
        inner.append(self.words)
        ov = Gtk.Overlay(child=inner, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)   # dot stays on the icon
        self.dot = Gtk.Box(halign=Gtk.Align.END, valign=Gtk.Align.END, css_classes=["sb-dot"])
        self.dot.set_can_target(False)
        ov.add_overlay(self.dot)
        self.badge = Gtk.Label(halign=Gtk.Align.END, valign=Gtk.Align.START, visible=False, css_classes=["sb-badge"])
        self.badge.set_can_target(False)
        ov.add_overlay(self.badge)
        self.title = Gtk.Label(xalign=0, css_classes=["heading"], wrap=True)
        self.detail = Gtk.Label(xalign=0, wrap=True, max_width_chars=42)
        self.go = Gtk.Button(label="Open", halign=Gtk.Align.START)
        self.go.connect("clicked", self._go)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8, margin_bottom=8,
                      margin_start=10, margin_end=10)
        for x in (self.title, self.detail, self.go):
            box.append(x)
        self.pop = Gtk.Popover(child=box)
        self.button = Gtk.MenuButton(child=ov, popover=self.pop, has_frame=False, css_classes=["sb-ic"])

    def set(self, it):
        self.button.set_visible(True)
        for c in DOTS:
            self.dot.remove_css_class(c)
        if it["colour"] in DOTS:
            self.dot.add_css_class(it["colour"])
        (self.button.add_css_class if it["colour"] == "red" else self.button.remove_css_class)("bad")
        self.words.set_label(it["words"])
        self.words.set_visible(bool(it["words"]))
        self.badge.set_label(str(it["badge"] or ""))
        self.badge.set_visible(bool(it["badge"]))
        self.dot.set_visible(not it["badge"])
        tip = f"{it['title']}: {it['detail']}" if it["detail"] else it["title"]
        self.button.set_tooltip_text(tip)
        self.title.set_label(it["title"])
        self.detail.set_label(it["detail"])
        self.page = it.get("page")
        self.go.set_visible(bool(self.page))
        self.go.set_label({"outbox": "Open the outbox", "mail": "Go to Messages", "radio": "Go to Radios",
                           "systems": "Go to Systems", "plan": "Go to Plan & Nets"}.get(self.page, "Open"))

    def _go(self, _b):
        self.pop.popdown()
        self.bar.open_page(self.page)


class StatusBar:
    ORDER = [["cat", "audio", "mercury", "vhf"], ["outbox", "home"], ["gps", "battery"]]

    def __init__(self, w):
        self.w = w
        self.box = Gtk.Box(spacing=4, css_classes=["sbar"], visible=False)
        # Dec 28: this bar set the window's narrowest width -- with HF on (MIXED appears) it passed the
        # tablet's screen beside the dock, and the whole window ran off the right edge. The icons now
        # sit in a strip that can be narrower than they are (clipped, never pushing the window), and
        # the net reminder shortens with "…".
        icons_box = Gtk.Box(spacing=4)
        strip = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.EXTERNAL,
                                   vscrollbar_policy=Gtk.PolicyType.NEVER,
                                   propagate_natural_width=True, propagate_natural_height=True,
                                   hexpand=True, child=icons_box)
        self.box.append(strip)
        self.icons, self.seps, self.groups = {}, [], []
        self.audio_slot = Gtk.Box(css_classes=["sb-audio"])
        for gi_, keys in enumerate(self.ORDER):
            if gi_:
                sep = Gtk.Box(css_classes=["sb-sep"], valign=Gtk.Align.CENTER)
                self.seps.append(sep)
                icons_box.append(sep)
            g = Gtk.Box(spacing=2)
            self.groups.append(g)
            for k in keys:
                if k == "audio":
                    g.append(self.audio_slot)
                    continue
                ic = Icon(self, k)
                self.icons[k] = ic
                g.append(ic.button)
            icons_box.append(g)
        icons_box.append(Gtk.Box(hexpand=True))
        # the right-hand readouts sit together in one panel (Console: an LCD like the radio's frequency)
        self.lcd = Gtk.Box(spacing=10, css_classes=["sb-lcd"], valign=Gtk.Align.CENTER)
        self.box.append(self.lcd)
        self.net = Gtk.Button(css_classes=["flat", "sb-net"], visible=False)
        nb = Gtk.Box(spacing=6)
        nb.append(Gtk.Image.new_from_icon_name(icon_name("net")))
        self.net_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, width_chars=5, max_width_chars=16)
        nb.append(self.net_label)
        self.net.set_child(nb)
        self.net.connect("clicked", lambda _b: self.open_page("plan"))
        self.lcd.append(self.net)
        self.net_sep = Gtk.Box(css_classes=["sb-lcd-sep"], valign=Gtk.Align.CENTER, visible=False)
        self.lcd.append(self.net_sep)
        self.emcon = Gtk.Button(css_classes=["flat", "sb-emcon"])
        eb = Gtk.Box(spacing=4)
        eb.append(Gtk.Label(label="EMCON", css_classes=["sb-emcon-word"]))
        self.emcon_digit = Gtk.Label(css_classes=["sb-emcon-digit"])
        eb.append(self.emcon_digit)
        self.emcon.set_child(eb)
        self.emcon.connect("clicked", lambda _b: self._emcon_menu())
        self.lcd.append(self.emcon)
        self.lcd.append(Gtk.Box(css_classes=["sb-lcd-sep"], valign=Gtk.Align.CENTER))
        self.clock = Gtk.Label(css_classes=["sb-clock"], single_line_mode=True, wrap=False)
        self.lcd.append(self.clock)
        self.enc = Gtk.Label(label="ENC", css_classes=["sb-enc", "armed"], visible=False)
        self.lcd.append(self.enc)
        self.lamp = Gtk.Label(label="OFF", css_classes=["sb-lamp", "off"])
        self.lcd.append(self.lamp)
        self._timer = GLib.timeout_add_seconds(15, self._tick)

    def _tick(self):
        if self.box.get_visible():
            self.clock.set_label(status_bar.clock(datetime.now(timezone.utc)))
        return True

    def _emcon_menu(self):
        """Tap EMCON: pick the level right here (lowering it still asks), or go to Plan & Nets."""
        import emcon
        pop = Gtk.Popover(has_arrow=True)
        pop.set_parent(self.emcon)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=4, margin_bottom=4)
        cur = int(getattr(self.w, "_emcon", 1) or 1)
        for n in (1, 2, 3, 4):
            b = Gtk.Button(css_classes=["flat", "sb-emcon-pick"] + (["current"] if n == cur else []))
            row = Gtk.Box(spacing=10)
            row.append(Gtk.Label(label=str(n), css_classes=["sb-emcon-digit"]))
            row.append(Gtk.Label(label=emcon.name(n), xalign=0, hexpand=True))
            b.set_child(row)
            b.connect("clicked", lambda _b, n=n: (pop.popdown(), self.w.set_emcon(n)))
            box.append(b)
        box.append(Gtk.Separator())
        go = Gtk.Button(label="Plan & Nets…", css_classes=["flat"])
        go.connect("clicked", lambda _b: (pop.popdown(), self.open_page("plan")))
        box.append(go)
        pop.set_child(box)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def open_page(self, page):
        if page == "outbox":
            self.w.show_outbox()
        elif page:
            self.w.view.set_visible_child_name(page)

    def adopt_audio(self, button):
        """Move the TX audio button into this bar (Console on)."""
        if button.get_parent() is not self.audio_slot:
            parent = button.get_parent()
            if parent is not None:
                parent.remove(button)
            self.audio_slot.append(button)

    def show(self, snap):
        m = status_bar.model(snap)
        for keys, items, g, i in zip(self.ORDER, m["groups"], self.groups, range(3)):
            seen = {it["key"]: it for it in items}
            for k in keys:
                if k == "audio":
                    continue
                if k in seen:
                    self.icons[k].set(seen[k])
                else:
                    self.icons[k].button.set_visible(False)
            if i:
                self.seps[i - 1].set_visible(bool(items))
        if m["net"]:
            self.net_label.set_label(m["net"]["text"])
            self.net.set_tooltip_text(m["net"]["title"])
            (self.net.add_css_class if m["net"]["live"] else self.net.remove_css_class)("live")
        self.net.set_visible(bool(m["net"]))
        self.net_sep.set_visible(bool(m["net"]))
        self.emcon_digit.set_label(str(m["emcon"]))
        self.emcon.set_tooltip_text(f"EMCON {m['emcon']}" + (f" · {m['emcon_name']}" if m["emcon_name"] else ""))
        enc = m.get("enc")
        self.enc.set_visible(bool(enc))
        if enc:
            for c in ("armed", "mixed", "live", "clear", "pending"):
                self.enc.remove_css_class(c)
            self.enc.set_label(enc[0])
            self.enc.add_css_class(enc[1])
            self.enc.set_tooltip_text(enc[2])
        for c in ("rx", "tx", "off"):
            self.lamp.remove_css_class(c)
        self.lamp.set_label(m["lamp"][0])
        self.lamp.add_css_class(m["lamp"][1])
        self.clock.set_label(m["clock"])
        return m
