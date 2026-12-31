"""
The programs list (first-run setup's "This computer" page, and Systems >
Status and updates > Programs): each program with ✓ installed (version,
where) or what it's for and how to get it; Install… for the two OffGrid
can install itself, with the output shown as it runs.
"""

import subprocess
import threading
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk, Pango

import deps
import programs


def _lbl(text, css=None):
    lb = Gtk.Label(label=text, wrap=True, xalign=0)
    if css:
        lb.add_css_class(css)
    return lb


def _clear(box):
    c = box.get_first_child()
    while c:
        n = c.get_next_sibling()
        box.remove(c)
        c = n


class ProgramsList:
    """A box with the list; refresh() checks again (in the background)."""

    def __init__(self, w, cfg_fn=None):
        self.w = w
        self.cfg_fn = cfg_fn or (lambda: w.cfg)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.needed = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.needed.add_css_class("boxed-list")
        self.off = Adw.ExpanderRow(title="Not needed -- turned off in Features",
                                   subtitle="Turn a part on and its programs move up")
        offlist = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        offlist.add_css_class("boxed-list")
        offlist.append(self.off)
        self.box.append(self.needed)
        self.box.append(offlist)
        self._offlist = offlist
        self.box.append(Gtk.Label(label="Optional -- only with the hardware", xalign=0, css_classes=["heading"],
                                  margin_top=6))
        self.optional = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.optional.add_css_class("boxed-list")
        self.box.append(self.optional)

    def refresh(self):
        _clear(self.needed)
        self.needed.append(Adw.ActionRow(title="Looking…"))
        cfg = self.cfg_fn()

        def work():
            res = programs.check_all(cfg)
            GLib.idle_add(self._show, res)
        threading.Thread(target=work, daemon=True).start()

    def _row(self, p):
        if p["here"]:
            sub = "Installed · " + (p["detail"] or "")
        elif p["needed"]:
            sub = f"Not installed -- {p['why']}. Get it: {p['how']}"
        else:
            sub = f"Not installed -- {p['why']}."
        r = Adw.ActionRow(title=p["name"], subtitle=GLib.markup_escape_text(sub))
        r.set_subtitle_lines(0)
        warn = p["needed"] and not p.get("optional")
        icon = "object-select-symbolic" if p["here"] else (
            "dialog-warning-symbolic" if warn else "dialog-information-symbolic" if p["needed"]
            else "list-remove-symbolic")
        im = Gtk.Image.new_from_icon_name(icon)
        im.add_css_class("success" if p["here"] else "warning" if warn else "dim-label")
        r.add_prefix(im)
        if p["install"] == "mercury":
            b = Gtk.Button(label="Check for update…" if p["here"] else "Install…", valign=Gtk.Align.CENTER)
            if not p["here"]:
                b.add_css_class("suggested-action")
            b.connect("clicked", lambda _b: self.mercury_check())
            r.add_suffix(b)
        elif p["install"] and p["install"].startswith("apt:"):
            st, pin = p.get("state"), p.get("pin")
            if st in ("missing", "older"):
                if st == "older":
                    r.set_subtitle(GLib.markup_escape_text(f"{sub} · Ubuntu has {pin}"))
                b = Gtk.Button(label=f"Update to {pin}…" if st == "older" else "Install…", valign=Gtk.Align.CENTER)
                if st == "missing":
                    b.add_css_class("suggested-action")
                b.connect("clicked", lambda _b, k=p["install"], n=p["name"]: self.install(k, n))
                r.add_suffix(b)
        elif p["install"] and p["install"].startswith("app:") and (p["needed"] or p["here"]):
            key, st, pin = p["install"][4:], p.get("state"), p.get("pin")
            if st == "older":
                r.set_subtitle(GLib.markup_escape_text(f"{sub} · OffGrid's version is {pin}"))
            if st in ("missing", "older"):
                b = Gtk.Button(label=f"Update to {pin}…" if st == "older" else "Install…", valign=Gtk.Align.CENTER)
                if st == "missing":
                    b.add_css_class("suggested-action")
                b.connect("clicked", lambda _b, k=p["install"], n=p["name"]: self.install(k, n))
                r.add_suffix(b)
            if p["here"]:
                c = Gtk.Button(label="Check for update…", valign=Gtk.Align.CENTER)
                c.add_css_class("flat")
                c.connect("clicked", lambda _b, k=key, n=p["name"], h=p.get("have"): self.check_update(k, n, h))
                r.add_suffix(c)
            f = Gtk.Button(icon_name="document-open-symbolic", valign=Gtk.Align.CENTER,
                           tooltip_text="Install from a file… (a USB stick)")
            f.add_css_class("flat")
            f.connect("clicked", lambda _b, k=key, n=p["name"]: self.install_file(k, n))
            r.add_suffix(f)
        elif p["install"] and (p["needed"] or p["here"]):
            b = Gtk.Button(label="Update…" if p["here"] else "Install…", valign=Gtk.Align.CENTER)
            if not p["here"]:
                b.add_css_class("suggested-action")
            b.connect("clicked", lambda _b, k=p["install"], n=p["name"]: self.install(k, n))
            r.add_suffix(b)
        return r

    def _show(self, res):
        _clear(self.needed)
        # the ExpanderRow keeps its own rows: rebuild it
        self._offlist.remove(self.off)
        self.off = Adw.ExpanderRow(title="Not needed -- turned off in Features",
                                   subtitle="Turn a part on and its programs move up")
        self._offlist.append(self.off)
        n_off = 0
        for p in res:
            if p["needed"]:
                self.needed.append(self._row(p))
            else:
                self.off.add_row(self._row(p))
                n_off += 1
        self._offlist.set_visible(n_off > 0)
        self.results = res
        _clear(self.optional)
        for o in deps.optional_status():
            sub = ("Installed" if o["here"] else f"Not installed -- {o['why']}.") + f" ({', '.join(o['packages'])})"
            r = Adw.ActionRow(title=o["title"], subtitle=GLib.markup_escape_text(sub))
            r.set_subtitle_lines(0)
            im = Gtk.Image.new_from_icon_name("object-select-symbolic" if o["here"] else "dialog-information-symbolic")
            im.add_css_class("success" if o["here"] else "dim-label")
            r.add_prefix(im)
            if not o["here"]:
                b = Gtk.Button(label="Install…", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, o=o: self.install_optional(o))
                r.add_suffix(b)
            self.optional.append(r)
        self.optional_results = deps.optional_status()
        return False

    def install_optional(self, o):
        if o["script"]:
            argvs = [["pkexec", "bash", str(programs.HERE / o["script"])]]
        else:
            argvs = [["pkexec", "apt-get", "install", "-y", *o["packages"]]]
        self.w.ask(f"Install {o['title']}?", "apt will install: " + " ".join(o["packages"])
                   + (" -- and set gpsd to find a USB GPS by itself and chrony to take the time from it"
                      if o["key"] == "gps" else "") + ".\n\nYour system password is asked for next.",
                   lambda rid: rid == "go" and self._run(o["title"], argvs),
                   [("cancel", "Cancel", None), ("go", "Install", "suggested")], default="cancel")

    # ------------------------------------------------------------ Mercury

    def mercury_check(self):
        """Look for a newer Mercury (needs the internet), then ask."""
        import mercury_check as mc
        import mercury_update as mu
        cfg = self.cfg_fn()
        binp = mu.binary_path(cfg)
        st, have = mc.binary_version(binp)
        self.w.toast("Looking for a newer Mercury…")

        def work():
            new = mu.latest()
            src = mu.find_source(cfg)
            groups = mu.parse_groups(mu.release_notes(new, src)) if new else None
            if groups:
                mu.remember_groups(groups)
            home = mc.home_version((cfg.get("mercury") or {}).get("home_status_url"))
            GLib.idle_add(self._mercury_ask, have if st == "ok" else None, new, groups, home)
        threading.Thread(target=work, daemon=True).start()

    def _mercury_ask(self, have, new, groups, home):
        import mercury_update as mu
        cfg = self.cfg_fn()
        if not new:
            self.w.alert("Couldn't check", "Mercury's releases aren't reachable from here -- no internet? "
                         "Nothing was changed.")
            return False
        kept = [k for k in mu.old_binaries(cfg) if k[0] != have]
        if have and mu.vt(have) >= mu.vt(new):
            import mercury_crypto
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.append(_lbl(f"This computer runs Mercury {have}, the newest release."))
            responses = [("ok", "OK", "suggested")]
            if kept:
                box.append(_lbl(f"Kept from before: {', '.join(v for v, _p in kept)}.", "dim-label"))
                responses.insert(0, ("back", f"Go back to {kept[0][0]}…", None))
            noenc = mercury_crypto.has_crypto(mu.binary_path(cfg)) is False
            if noenc:     # built by hand without libsodium: same version, built again with it
                box.append(_lbl("This build has no encryption (it was built without libsodium), so Radio "
                                "settings > Encryption can't be turned on. Rebuilding installs libsodium-dev and "
                                f"builds {have} again with it; this build is kept to go back to. With encryption "
                                "OFF it behaves exactly the same.", "dim-label"))
                responses.insert(0, ("rebuild", "Rebuild with encryption", None))

            def answer(rid):
                if rid == "back":
                    self._mercury_back(kept[0])
                elif rid == "rebuild":
                    pl = mu.plan(cfg, have, have)
                    pl["argvs"][1][-1] = f"{have}-noenc"       # keep this build as mercury-<ver>-noenc
                    self._mercury_go(have, pl)
            self.w.ask("Mercury is up to date", "", answer, responses, default="ok", extra=box)
            return False
        pl = mu.plan(cfg, have, new)
        v = mu.verdict(have, new, groups) if have else "new"
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(_lbl(f"This computer: {have or 'not installed'} · newest: {new}"))
        if v == "same":
            box.append(_lbl(f"{new} connects to {have} stations -- safe to update this one on its own.", "success"))
        elif v == "breaks":
            box.append(_lbl(f"{new} can't connect to stations on {have}. Update home and every station together: "
                            f"until they're all on {new}, this one can't reach them (and they can't reach it).",
                            "warning"))
        elif v == "unknown":
            box.append(_lbl(f"The release notes don't say whether {new} connects to {have} -- read them before "
                            "updating.", "warning"))
        if home:
            hv = mu.verdict(home, new, groups)
            box.append(_lbl(f"Home runs {home}" + (" -- connects to it." if hv == "same" else
                                                   " -- it CAN'T connect to that." if hv == "breaks" else ".")))
        tilde = lambda x: str(x).replace(str(Path.home()), "~", 1)              # noqa: E731
        how = (f"Builds it in {tilde(pl['dest'])}" + ("" if pl["src"] else " (a new clone)")
               + f" as you, then installs it to {pl['bin']} with your system password"
               + (f", keeping this one as {pl['keep_as']} to go back to" if pl["keep_as"] else "")
               + ". mercury.ini isn't changed. Running Mercury keeps the old version until HF is turned off "
                 "and on again.")
        box.append(_lbl(how, "dim-label"))
        # the release page, not docs/RELEASE-<ver>.md: 1.9.28 shipped without one
        link = Gtk.LinkButton(uri=f"https://github.com/Rhizomatica/mercury/releases/tag/v{new}",
                              label=f"What's new in {new}", halign=Gtk.Align.START)
        box.append(link)
        go_label = "Update anyway" if v == "breaks" else ("Install" if not have else "Update")
        self.w.ask(f"Mercury {new}", "", lambda rid: rid == "go" and self._mercury_go(new, pl),
                   [("cancel", "Cancel", None), ("go", go_label, "destructive" if v == "breaks" else "suggested")],
                   default="cancel" if v == "breaks" else "go", extra=box)
        return False

    def _mercury_go(self, new, pl):
        import mercury_update as mu
        need = [p for p in mu.NEEDS if deps.installed(p) is False]
        argvs = ([["pkexec", "apt-get", "install", "-y", *need]] if need else []) + pl["argvs"]
        self._run(f"Mercury {new}", argvs,
                  after=f"Turn HF off and on again to start Mercury {new}.")

    def _mercury_back(self, kept):
        import mercury_update as mu
        ver, path = kept
        binp = mu.binary_path(self.cfg_fn())
        script = str(programs.HERE / "tools" / "update-mercury.sh")
        self.w.ask(f"Go back to Mercury {ver}?", f"{binp} becomes the kept {path} again. Your password is asked "
                   "for. Remember the version families: home and the stations must match.",
                   lambda rid: rid == "go" and self._run(f"Mercury {ver}", [["pkexec", "bash", script, "back", path,
                                                                             binp], mu.check(binp, ver)],
                                                         after=f"Turn HF off and on again to start Mercury {ver}."),
                   [("cancel", "Cancel", None), ("go", f"Go back to {ver}", "destructive")], default="cancel")

    # ------------------------------------------------------------ installing

    def install(self, kind, name):
        need = [p for p in programs.install_needs(kind) if deps.installed(p) is False]
        argvs = ([["pkexec", "apt-get", "install", "-y", *need]] if need else []) \
            + [programs.install_cmd(kind, self.cfg_fn())]
        self._run(name, argvs)

    def check_update(self, key, name, have):
        """Check for update… -- the project's newest release, offered when it's newer (Dec 30)."""
        import app_updates

        def work():
            try:
                rel, err = app_updates.latest(key), None
            except app_updates.Unavailable as e:
                rel, err = None, str(e)
            GLib.idle_add(self._update_answer, key, name, have, rel, err)
        self.w.toast(f"{name}: checking for a newer release…")
        threading.Thread(target=work, daemon=True).start()

    def _update_answer(self, key, name, have, rel, err):
        import app_pins
        import app_updates
        pin = app_pins.PINS[key]["version"]
        if err:
            self.w.alert(f"{name}: couldn't check", err)
            return False
        how = app_updates.compare(key, have, rel["version"])
        self.w._log(f"[programs] {name}: newest {rel['version']} at {rel['source']} -- this computer has "
                    f"{have or '?'}")
        if how != "newer":
            self.w.alert(f"{name} is up to date",
                         f"This computer has {have or 'it'}; the newest at {rel['source']} is {rel['version']}."
                         + (" (This computer is ahead of it.)" if how == "older" else ""))
            return False
        body = (f"{name} {rel['version']} is out -- this computer has {have or '?'}.\n\n"
                f"From {rel['source']}: {rel['file']}\nChecked before it goes in: {rel['checked']}.\n\n"
                f"The other stations stay on {pin} (OffGrid's version) until they update too -- "
                f"they still work together.")
        argvs = [app_updates.update_cmd(key, programs.HERE, rel)]
        self.w.ask(f"Update {name} to {rel['version']}?", body,
                   lambda rid: rid == "go" and self._run(name, argvs),
                   [("cancel", "Not now", None), ("go", "Update", "suggested")], default="cancel")
        return False

    def install_file(self, key, name):
        """Install from a file… -- the .deb or AppImage on a USB stick (no internet in the field)."""
        import app_pins
        pin = app_pins.PINS[key]
        dlg = Gtk.FileDialog(title=f"{name}: the {'.deb' if pin['kind'] == 'deb' else 'AppImage'} to install")
        flt = Gtk.FileFilter()
        flt.add_pattern("*.deb" if pin["kind"] == "deb" else "*.AppImage")
        flt.set_name(pin["file"])
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(flt)
        dlg.set_filters(store)

        def chosen(d, res):
            try:
                gf = d.open_finish(res)
            except GLib.Error:
                return
            path = gf.get_path() if gf else None
            if path:
                need = [p for p in programs.install_needs("app:" + key) if deps.installed(p) is False]
                argvs = ([["pkexec", "apt-get", "install", "-y", *need]] if need else []) \
                    + [app_pins.install_cmd(key, programs.HERE, source=path)]
                self._run(name, argvs)
        dlg.open(self.w._top_window(), None, chosen)

    def _run(self, name, argvs, after=None):
        """Run each command in turn (stop at the first that fails), output shown as it comes."""
        win = Adw.Window(transient_for=self.w._top_window(), modal=True, title=f"Installing {name}",
                         default_width=640, default_height=460)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            left_margin=10, right_margin=10, top_margin=8, bottom_margin=8)
        sc = Gtk.ScrolledWindow(vexpand=True, child=view)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(sc)
        self._status = Gtk.Label(label="", xalign=0, margin_start=12, margin_end=12, margin_top=6, margin_bottom=8,
                                 wrap=True, ellipsize=Pango.EllipsizeMode.NONE)
        box.append(self._status)
        tv.set_content(box)
        win.set_content(tv)
        win.present()
        buf = view.get_buffer()

        def add(line):
            buf.insert(buf.get_end_iter(), line + "\n")
            GLib.idle_add(lambda: (sc.get_vadjustment().set_value(sc.get_vadjustment().get_upper()), False)[1])
            return False

        def run(argv):
            GLib.idle_add(add, "$ " + " ".join(argv))
            try:
                p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     stdin=subprocess.DEVNULL)
            except OSError as e:
                GLib.idle_add(add, f"!! {e}")
                return 127
            for line in p.stdout:
                GLib.idle_add(add, line.rstrip())
            return p.wait()

        def work():
            rc = 0
            for argv in argvs:
                if argv[0] == "pkexec":
                    GLib.idle_add(add, ">> your system password is asked for")
                rc = run(argv)
                if rc != 0:
                    break
            GLib.idle_add(done, rc)

        def done(rc):
            ok = rc == 0
            self._status.set_label((f"✓ {name} installed" + (f" -- {after}" if after else "")) if ok
                                   else f"✗ didn't finish (code {rc}) -- see above. If it stopped before the install "
                                        "step, the installed Mercury wasn't changed.")
            self.w._log(f"[programs] install {name}: {'done' if ok else f'failed ({rc})'}")
            self.refresh()
            return False
        threading.Thread(target=work, daemon=True).start()


def open_window(w):
    """Systems > Status and updates > Programs."""
    win = Adw.Window(transient_for=w.win, modal=True, title="Programs", default_width=640, default_height=640)
    tv = Adw.ToolbarView()
    hb = Adw.HeaderBar()
    tv.add_top_bar(hb)
    pl = ProgramsList(w)
    again = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Check again")
    again.connect("clicked", lambda _b: pl.refresh())
    hb.pack_start(again)
    inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=12,
                    margin_start=16, margin_end=16)
    inner.append(Gtk.Label(label="What OffGrid uses on this computer. Programs for parts you've turned off in "
                                 "Features aren't needed.", wrap=True, xalign=0, css_classes=["dim-label"]))
    inner.append(pl.box)
    tv.set_content(Gtk.ScrolledWindow(child=inner, hscrollbar_policy=Gtk.PolicyType.NEVER))
    win.set_content(tv)
    pl.refresh()
    win.present()
    return pl
