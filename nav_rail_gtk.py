"""
The Console theme's navigation rail: the pages down the left side (Messages,
Radios, Map, Plan & Nets, Systems) instead of tabs in the title bar, as in the
mockups. The Mail menu (check mail, pause, Pat…) sits at its foot. On a
narrow window (tablet portrait) the rail steps aside for the bottom bar.
"""

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

import status_bar_gtk  # noqa: E402

PAGES = [("mail", "Messages", "ogc-mail-symbolic"), ("radio", "Radios", "ogc-radio-symbolic"),
         ("map", "Map", "ogc-map-symbolic"), ("plan", "Plan & Nets", "ogc-plan-symbolic"),
         ("systems", "Systems", "ogc-gear-symbolic")]


def _item(icon, label, labels=None, dots=None):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER)
    status_bar_gtk._theme()                    # our icons on the search path
    ov = Gtk.Overlay(halign=Gtk.Align.CENTER)
    ov.set_child(Gtk.Image.new_from_icon_name(icon))
    # the page wants a look (a new message while on another page): a dot on its icon, as the title-bar
    # tabs show (Dec 21: the tablet's rail had none)
    dot = Gtk.Box(css_classes=["rail-dot"], halign=Gtk.Align.END, valign=Gtk.Align.START, visible=False,
                  can_target=False)
    ov.add_overlay(dot)
    box.append(ov)
    if dots is not None:
        dots.append(dot)
    lbl = Gtk.Label(label=label, css_classes=["rail-label"], wrap=True, justify=Gtk.Justification.CENTER)
    box.append(lbl)
    if labels is not None:
        labels.append(lbl)
    return box


COMPACT_SLACK = 24     # px of spare height before the labels come back


class NavRail:
    def __init__(self, w):
        self.w = w
        # the rail never makes the window taller than the screen: on a short window (the tablet in
        # landscape) its labels go (icons only, names as tooltips), and past that it scrolls
        self.inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, vexpand=True)
        self.box = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                      vscrollbar_policy=Gtk.PolicyType.AUTOMATIC, propagate_natural_width=True,
                                      css_classes=["nav-rail"], visible=False, child=self.inner)
        self._labels = []
        self._full_h = None
        self.compact = False
        logo = Gtk.Box(css_classes=["rail-logo"], halign=Gtk.Align.CENTER)
        logo.append(Gtk.Image.new_from_icon_name("ogc-wave-symbolic"))
        self.inner.append(logo)
        self._logo = logo
        self.btns = {}
        first = None
        self.dots = {}
        for name, label, icon in PAGES:
            dots = []
            b = Gtk.ToggleButton(child=_item(icon, label, self._labels, dots), css_classes=["flat", "rail-item"],
                                 group=first, tooltip_text=label)
            self.dots[name] = dots[0]
            self._watch_attention(name)
            first = first or b
            b.connect("toggled", lambda btn, n=name: btn.get_active() and self._go(n))
            self.inner.append(b)
            self.btns[name] = b
        self.inner.append(Gtk.Box(vexpand=True))
        self.mail = Gtk.MenuButton(child=_item("ogc-mail-symbolic", "Mail ▸", self._labels), css_classes=["rail-item"],
                                   has_frame=False,
                                   tooltip_text="Check mail, pause mail, Pat", direction=Gtk.ArrowType.RIGHT,
                                   visible=False)
        # hidden (Dec 22): the Messages list's ☰ has the whole menu now; without a menu of its own this button
        # showed grey and did nothing
        self.inner.append(self.mail)
        w.view.connect("notify::visible-child-name", lambda *_a: self.sync())
        self.sync()
        GLib.timeout_add(700, self._fit)

    def _watch_attention(self, name):
        child = self.w.view.get_child_by_name(name)
        if child is None:
            return
        page = self.w.view.get_page(child)
        page.connect("notify::needs-attention", lambda pg, _p, n=name: self.dots[n].set_visible(pg.get_needs_attention()))

    def _fit(self):
        """Labels on when there's height for them, off when there isn't."""
        avail = self.box.get_height()
        if self.box.get_mapped() and avail > 0:
            if not self.compact:
                need = self.inner.measure(Gtk.Orientation.VERTICAL, -1)[0]
                if need > avail:
                    self._full_h = need
                    self.set_compact(True)
            elif self._full_h and self._full_h + COMPACT_SLACK <= avail:
                self.set_compact(False)
        return True

    def set_compact(self, on):
        self.compact = on
        for lbl in self._labels:
            lbl.set_visible(not on)
        self._logo.set_visible(not on)
        (self.box.add_css_class if on else self.box.remove_css_class)("compact")

    def _go(self, name):
        if self.w.view.get_visible_child_name() != name:
            self.w.view.set_visible_child_name(name)

    def sync(self):
        cur = self.w.view.get_visible_child_name()
        b = self.btns.get(cur)
        if b is not None and not b.get_active():
            b.set_active(True)

    def adopt_mail_menu(self, on):
        """Console: the Mail menu stays on the list's ☰ (Dec 22: moved to the rail's button, the ☰ beside it
        opened nothing, and moving it back and forth on a press doesn't take in GTK). The rail's Mail
        button opens Messages and that same menu."""
        self.mail.set_popover(None)
        self.mail.set_visible(False)
        self.w.mail_menu_btn.set_popover(self.w.mail_menu_pop)

