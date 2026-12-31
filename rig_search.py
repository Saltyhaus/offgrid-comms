"""
Picking a rig from Hamlib's list (several hundred) by typing any part of it:
"991", "yaesu 991", "tx-500", "2050". A row that shows the pick; tapping it
opens a search box with the matches.

    row = RigRow(rigs, current=1035, placeholder="Pick the rig…", on_pick=lambda model, title: ...)
    row.model -> 1035 or None, row.title -> 'Yaesu FT-991' or ''
"""

from gi.repository import Adw, GLib, Gtk

MAX_SHOWN = 200


def label(model, title):
    return f"{title} ({model})"


def matches(rigs, query):
    """Every word typed has to be somewhere in 'Make Model (number)'; dashes and spaces don't matter."""
    words = [w for w in query.lower().replace("-", "").split() if w]
    out = []
    for model, title in rigs:
        hay = label(model, title).lower().replace("-", "")
        if all(w in hay for w in words):
            out.append((model, title))
    # exact model number first, then names that start with what was typed
    q = query.strip().lower()
    out.sort(key=lambda r: (str(r[0]) != q, not r[1].lower().startswith(q), r[1].lower()))
    return out


class RigRow(Adw.ActionRow):
    def __init__(self, rigs, current=None, placeholder="Pick the rig…", on_pick=None, title="Rig"):
        super().__init__(title=title, activatable=True)
        self.rigs = list(rigs)
        self.placeholder, self.on_pick = placeholder, on_pick
        self.model, self.title_ = None, ""
        b = Gtk.Button(icon_name="system-search-symbolic", valign=Gtk.Align.CENTER,
                       tooltip_text="Search the rigs", css_classes=["flat"])
        b.connect("clicked", lambda _b: self.open())
        self.add_suffix(b)
        self.connect("activated", lambda _r: self.open())
        self.set_rigs(self.rigs, current)

    @property
    def rig_title(self):
        return self.title_

    def set_rigs(self, rigs, current=None):
        self.rigs = list(rigs)
        cur = current if current is not None else self.model
        hit = next(((m, t) for m, t in self.rigs if m == cur), None)
        self.model, self.title_ = hit if hit else (None, "")
        self.set_subtitle(GLib.markup_escape_text(label(*hit)) if hit else (self.placeholder if self.rigs else "Looking up rigs…"))

    def pick(self, model, title):
        self.model, self.title_ = model, title
        self.set_subtitle(GLib.markup_escape_text(label(model, title)))
        if self.on_pick:
            self.on_pick(model, title)

    def open(self):
        if not self.rigs:
            return None
        root = self.get_root()
        win = Adw.Window(transient_for=root if isinstance(root, Gtk.Window) else None, modal=True,
                         title="Pick the rig", default_width=460, default_height=560)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        entry = Gtk.SearchEntry(placeholder_text="Type any part: 991, yaesu, tx-500, kx3…", hexpand=True)
        hb.set_title_widget(entry)
        tv.add_top_bar(hb)
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"],
                         margin_start=12, margin_end=12, margin_top=8, margin_bottom=12)
        count = Gtk.Label(xalign=0, css_classes=["dim-label", "caption"], margin_start=14, margin_top=8)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(count)
        box.append(lb)
        tv.set_content(Gtk.ScrolledWindow(child=box, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        win.set_content(tv)
        shown = []

        def chose(model, title):
            self.pick(model, title)
            win.close()

        def fill(*_a):
            while (row := lb.get_row_at_index(0)) is not None:
                lb.remove(row)
            shown[:] = matches(self.rigs, entry.get_text())
            for model, title in shown[:MAX_SHOWN]:
                r = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=f"Hamlib {model}",
                                  activatable=True)
                r.connect("activated", lambda _r, m=model, t=title: chose(m, t))
                lb.append(r)
            n = len(shown)
            count.set_label("Nothing matches -- try fewer letters" if not n else
                            (f"{n} rig" + ("s" if n != 1 else "")) + (f" -- showing {MAX_SHOWN}, type more" if n > MAX_SHOWN else ""))

        entry.connect("search-changed", fill)
        entry.connect("activate", lambda _e: shown and chose(*shown[0]))
        entry.connect("stop-search", lambda _e: win.close())
        fill()
        win.present()
        entry.grab_focus()
        self._search = (win, entry, lb)              # for the tests
        return win
