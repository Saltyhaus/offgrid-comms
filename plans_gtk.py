"""
Comm plans and PACE windows (Systems > Station > Comm plans and PACE).
Everything is editable here; plans can be imported from and exported to
files, and shared with other stations (over HF via home, or a file). See comm_plans.py and plan_share.py.
"""

import callhint  # noqa: E402
import os
from datetime import datetime
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk

import comm_plans as cp
import features
import fsp
import hf_mail
import keys
import plan_share as ps

NET_LEVELS = ["Always", "From level 2 up", "From level 3 only"]


def _esc(t):
    return GLib.markup_escape_text(str(t or ""))


def _usb_folder():
    """Where a USB drive shows up, if one is plugged in and mounted.
    Folders left behind after a drive was pulled (still listed, nothing
    mounted, or not readable) are skipped -- the file picker can't open them."""
    user = os.environ.get("USER") or Path.home().name
    for base in (Path("/media") / user, Path("/run/media") / user):
        try:
            drives = [d for d in base.iterdir()
                      if d.is_dir() and os.path.ismount(d) and os.access(d, os.R_OK | os.X_OK)]
        except OSError:
            continue
        if drives:
            return drives[0] if len(drives) == 1 else base
    return None


def _entry(title, text=""):
    r = Adw.EntryRow(title=title)
    r.set_text(text or "")
    return r


class PlansWindow:
    def __init__(self, w):
        self.w = w
        self.win = Adw.Window(transient_for=w.win, modal=True, title="Plans",
                              default_width=640, default_height=800)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        tv.add_top_bar(hb)
        self.scroller = Gtk.ScrolledWindow(vexpand=True)
        tv.set_content(self.scroller)
        self.win.set_content(tv)
        self.build()
        self.win.connect("close-request", lambda *_a: (self.w.plans_changed(), False)[1])
        self.win.present()

    def build(self):
        page = Adw.PreferencesPage()
        plans = cp.load_all()
        self.steps = cp.load_pace()
        got = ps.received()
        if got:
            page.add(self._received_group(got, plans))
        if features.on(self.w.cfg, "fsp"):
            page.add(self._fsp_group())
        if not features.on(self.w.cfg, "plans"):
            self.scroller.set_child(page)
            return

        g = Adw.PreferencesGroup(
            title="Comm plans",
            description="Nets with their frequencies and times, and message templates. Only plans that are on "
                        "show up on the Radios page. Import one (a regional net, an ARES plan, a friend's) or make your own.")
        hdr = Gtk.Box(spacing=6)
        hdr.append(self._btn("Import…", self.import_plan))
        hdr.append(self._btn("New plan", lambda: PlanEditor(self, None)))
        g.set_header_suffix(hdr)
        if not plans:
            g.add(Adw.ActionRow(title="No plans yet", subtitle="Import a plan file, or make a new one"))
        for p in plans:
            nets = len(p["nets"])
            sub = f"v{p.get('version', 1)} · {nets} net{'s' if nets != 1 else ''}"
            if p.get("author"):
                sub += f" · {p['author']}"
            if p.get("license"):
                sub += f" · {p['license']}"
            r = Adw.SwitchRow(title=p["name"], subtitle=sub, active=p["enabled"])
            r.connect("notify::active", lambda row, _x, p=p: self._toggle(p, row.get_active()))
            for label, cb in (("Edit", lambda p=p: PlanEditor(self, p)), ("Share…", lambda p=p: self.share("plan", p))):
                b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
                b.add_css_class("flat")
                b.connect("clicked", lambda _b, cb=cb: cb())
                r.add_suffix(b)
            g.add(r)
        page.add(g)

        page.add(self._pace_group())
        self.scroller.set_child(page)

    def _btn(self, label, cb, css=None):
        b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
        if css:
            b.add_css_class(css)
        b.connect("clicked", lambda _b: cb())
        return b

    def _toggle(self, p, on):
        p["enabled"] = on
        cp.save(p)
        self.w.plans_changed()

    # ------------------------------------------------------------ security plans

    def _fsp_group(self):
        plans, st = fsp.load_all(), fsp.load_state()
        act = fsp.active(plans, st)
        g = Adw.PreferencesGroup(
            title="Security plan",
            description="Your FSP, or any plan with levels. The active one sets the level banner and suggests "
                        "EMCON. It holds private details, so it's kept readable by you only and never goes "
                        "on the air.")
        hdr = Gtk.Box(spacing=6)
        hdr.append(self._btn("Import…", self.import_fsp))
        hdr.append(self._btn("New…", self.new_fsp))
        hdr.append(self._btn("Folder", self.open_fsp_folder))
        g.set_header_suffix(hdr)
        if not plans:
            g.add(Adw.ActionRow(title="No security plan yet",
                                subtitle="Import your plan file (from HBlinkX, or a USB drive), or start a "
                                         "new one from a template"))
        for p in plans:
            is_act = act is not None and p["_id"] == act["_id"]
            r = Adw.ActionRow(title=_esc(p["name"]),
                              subtitle=_esc(fsp.summary(p) + (" · active" if is_act else "")))
            if is_act:
                r.add_prefix(Gtk.Image.new_from_icon_name("object-select-symbolic"))
            r.add_suffix(self._btn("Look", lambda p=p: self.look_fsp(p), "flat"))
            if not is_act:
                r.add_suffix(self._btn("Make active", lambda p=p: self.activate_fsp(p), "flat"))
            r.add_suffix(self._btn("Export…", lambda p=p: self.export_fsp(p), "flat"))
            g.add(r)
        return g

    def _fsp_rows(self, p):
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        for lv in p["levels"]:
            extra = [x for x in (lv["what"], f"where: {lv['where']}" if lv["where"] else "") if x]
            lb.append(Adw.ActionRow(
                title=_esc(f"{lv['n']} · {lv['name']} -- {lv['meaning']}"),
                subtitle=_esc(" · ".join(extra + [f"suggests EMCON {lv['emcon']}"
                                                  + (f" (your own status: {lv['my_emcon']})"
                                                     if lv["my_emcon"] != lv["emcon"] else "")]))))
        if p["rally"]:
            lb.append(Adw.ActionRow(title=f"{len(p['rally'])} rally points",
                                    subtitle=_esc(", ".join(r["name"] for r in p["rally"]))))
        if p["contacts"]:
            lb.append(Adw.ActionRow(title=f"{len(p['contacts'])} contacts",
                                    subtitle=_esc(", ".join(c["name"] for c in p["contacts"]))))
        for n in p["nets"]:
            freq = f"{n['freq_mhz']:.4f} MHz " if n.get("freq_mhz") else ""
            lb.append(Adw.ActionRow(title=_esc(f"Net: {n['name']}"), subtitle=_esc(
                f"{freq}{n.get('mode', '')} · {cp.format_windows(n.get('windows')) or 'no set times'} UTC · "
                f"{NET_LEVELS[n.get('min_level', 1) - 1].lower()}")))
        if p["emcon_names"] != fsp.EMCON_DEFAULT:
            lb.append(Adw.ActionRow(title="EMCON names", subtitle=_esc(" / ".join(p["emcon_names"]))))
        if p.get("pace"):
            lb.append(Adw.ActionRow(title="PACE", subtitle=_esc(" → ".join(f"{s['level']}: {s['title']}"
                                                                            for s in p["pace"]))))
        if p.get("phases"):
            lb.append(Adw.ActionRow(title="Checklists", subtitle=_esc(", ".join(
                f"{ph['name']} ({len(ph['items'])})" for ph in p["phases"]))))
        for o in p.get("standing_orders") or []:
            lb.append(Adw.ActionRow(title="Standing order", subtitle=_esc(o["text"])))
        if p.get("caches"):
            stale = fsp.stale_checks(p)
            lb.append(Adw.ActionRow(title=f"{len(p['caches'])} caches",
                                    subtitle=_esc(f"{len(stale)} not checked in a year" if stale else "all checked")))
        if p.get("kit"):
            lb.append(Adw.ActionRow(title=_esc(p["kit"]["name"]), subtitle=_esc(" → ".join(p["kit"]["order"]))))
        if p.get("disaster"):
            lb.append(Adw.ActionRow(title="Disaster mode", subtitle="Rules and distress call (Reference…)"))
        if p.get("drills"):
            lb.append(Adw.ActionRow(title=f"{len(p['drills'])} drills",
                                    subtitle=_esc(", ".join(x["every"] for x in p["drills"]))))
        for k in p.get("keys") or []:
            lb.append(Adw.ActionRow(title=_esc(f"Key: {k['call']} ({k['role']})"),
                                    subtitle=_esc(keys.fingerprint(k["pub"]))))
        if p.get("notes"):
            lb.append(Adw.ActionRow(title="Notes", subtitle=_esc(p["notes"])))
        return Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=460, child=lb)

    def _me(self):
        call = (self.w.cfg.get("mercury", {}).get("mycall") or "").upper()
        try:
            pub = keys.station_pub()
        except keys.KeyError_:
            pub = ""
        return call, pub

    def look_fsp(self, p):
        st = fsp.load_state()
        act = fsp.active(fsp.load_all(), st)
        is_act = act is not None and act["_id"] == p["_id"]
        by = f"By {p['author']}. " if p.get("author") else ""

        def done(rid):
            if rid == "active":
                self.activate_fsp(p)
            elif rid == "delete":
                self.delete_fsp(p)
            elif rid == "keys":
                self.manage_keys(p)
        resp = [("close", "Close", None), ("delete", "Delete", "destructive"), ("keys", "Keys…", None)]
        if not is_act:
            resp.append(("active", "Make active", "suggested"))
        self.w.ask(f"{p['name']} v{p['version']}", by + ("This is the active plan." if is_act else ""),
                   done, resp, default="close", extra=self._fsp_rows(p))

    # --- keys in a plan: who may sign it (master/alternate) and the stations

    def manage_keys(self, p):
        call, pub = self._me()
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        if not p["keys"]:
            lb.append(Adw.ActionRow(title="No keys yet",
                                    subtitle="Add the master's station first (on the master's computer: "
                                             "Add this station), then the others from their .pub files"))
        for k in p["keys"]:
            mine = " · this station" if pub and k["pub"] == pub else ""
            r = Adw.ActionRow(title=_esc(f"{k['call']} -- {k['role']}{mine}"),
                              subtitle=_esc(f"{keys.fingerprint(k['pub'])} · {keys.fingerprint_hex(k['pub'])}"))
            r.add_suffix(self._btn("Remove", lambda k=k: self._drop_key(p, k), "flat"))
            lb.append(r)
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=360, child=lb)

        def done(rid):
            if rid == "me":
                self._add_key(p, call, pub)
            elif rid == "file":
                self._add_key_file(p)
        resp = [("close", "Done", None), ("file", "Add from file…", None)]
        if call and pub and not any(k["pub"] == pub for k in p["keys"]):
            resp.append(("me", f"Add this station ({call})", "suggested"))
        self.w.ask(f"Keys in {p['name']}",
                   "Master and alternate keys may sign the plan. Station keys belong to the field stations "
                   "(their notices, later). Each change saves the plan as a new version.",
                   done, resp, default="close", extra=sc)

    def _add_key(self, p, call, pub, from_file=False):
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        callrow = _entry("Callsign", call)
        has_master = any(k["role"] == "master" for k in p["keys"])
        role = Adw.ComboRow(title="Role", model=Gtk.StringList.new(
            ["Master -- signs the plan", "Alternate -- signs if the master can't", "Station"]))
        role.set_selected(2 if has_master else 0)
        lb.append(callrow)
        lb.append(role)
        lb.append(Adw.ActionRow(title="Fingerprint", subtitle=_esc(keys.fingerprint(pub))))
        body = ("Compare the fingerprint words with what that station shows under Systems > Station key "
                "before adding it." if from_file else "This computer's own key.")

        def done(rid):
            if rid != "add":
                return
            try:
                c = hf_mail.normalize_callsign(callrow.get_text())
                q = fsp.set_key(p, c, keys.ROLES[role.get_selected()], pub)
            except (ValueError, keys.KeyError_) as e:
                self.w.alert("Not added", str(e))
                return
            r = keys.ROLES[role.get_selected()]
            my_call, my_pub = self._me()
            if pub != my_pub:          # you just compared its words: this computer trusts it too
                keys.trust(c, pub, r, f"added to {q['name']} v{q['version']}")
            self.w._log(f"[fsp] key added to {q['name']} v{q['version']}: {c} ({r}) -- trusted here")
            self.w.plans_changed()
            self.build()
            self.manage_keys(q)
        self.w.ask("Add a key", body, done, [("cancel", "Cancel", None), ("add", "Add", "suggested")],
                   default="add", extra=lb)

    def _add_key_file(self, p):
        dlg = Gtk.FileDialog(title="A station's public key (.pub)")
        usb = _usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))

        def done(d, res):
            try:
                gf = d.open_finish(res)
            except GLib.Error:
                return
            try:
                call, pub = keys.read_pub_file(Path(gf.get_path()).read_text()[:4000])
            except (OSError, UnicodeDecodeError, keys.KeyError_) as e:
                self.w.alert("Not a key", f"That file isn't a station key: {e}")
                return
            self._add_key(p, call, pub, from_file=True)
        dlg.open(self.win, None, done)

    def _drop_key(self, p, k):
        def go():
            q = fsp.drop_key(p, k["call"])
            if keys.trusted().get(k["call"], {}).get("pub") == k["pub"]:
                keys.forget(k["call"])
            self.w._log(f"[fsp] key removed from {q['name']} v{q['version']}: {k['call']}")
            self.w.plans_changed()
            self.build()
            self.manage_keys(q)
        self.w.confirm(f"Remove {k['call']}'s key?", "Other stations stop trusting it once they Use this "
                                                     "version of the plan. Do this for a lost computer.",
                       go, yes="Remove", destructive=True)

    def activate_fsp(self, p):
        fsp.save_state(fsp.switch_active(fsp.load_state(), p["_id"]))
        self.w._log(f"[fsp] active plan: {p['name']} v{p['version']}")
        self.w.toast(f"{p['name']} is the active plan")
        self.w.plans_changed()
        self.build()

    def delete_fsp(self, p):
        def go():
            fsp.delete(p)
            st = fsp.load_state()
            if st["active"] == p["_id"]:
                st["active"] = ""
                fsp.save_state(st)
            self.w._log(f"[fsp] deleted {p['name']}")
            self.w.plans_changed()
            self.build()
        self.w.confirm(f"Delete {p['name']}?", "The plan file is removed from this computer. Export it first to "
                                               "keep a copy.", go, yes="Delete", destructive=True)

    def import_fsp(self):
        dlg = Gtk.FileDialog(title="Import a security plan")
        f = Gtk.FileFilter()
        f.set_name("Security plan (.fsp, .json)")
        f.add_pattern("*.fsp")
        f.add_pattern("*.json")
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(f)
        dlg.set_filters(store)
        usb = _usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))

        def done(d, res):
            try:
                gf = d.open_finish(res)
            except GLib.Error:
                return
            self._read_fsp(gf.get_path())
        dlg.open(self.win, None, done)

    def _read_fsp(self, path, passphrase=None):
        try:
            p, env = fsp.read_file(path, passphrase)
        except fsp.NeedPassphrase:
            self._ask_passphrase(path)
            return
        except (OSError, ValueError, TypeError, keys.KeyError_) as e:
            self.w.alert("Not imported", f"{e}".capitalize())
            if passphrase is not None and "passphrase" in str(e):
                self._ask_passphrase(path)
            return
        self._offer_fsp(p, env, path)

    def _ask_passphrase(self, path):
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        pw = Adw.PasswordEntryRow(title="Passphrase")
        lb.append(pw)
        self.w.ask("Locked plan file", f"{Path(path).name} is locked with a passphrase.",
                   lambda rid: rid == "open" and self._read_fsp(path, pw.get_text()),
                   [("cancel", "Cancel", None), ("open", "Unlock", "suggested")], default="open", extra=lb)

    def _offer_fsp(self, p, env, src):
        mine = fsp.load_all()
        how, old = fsp.compare(p, mine)
        what = {"new": "New to this computer.",
                "same": "You already have this exact plan.",
                "newer": f"Newer than yours (v{old and old['version']}): Use replaces it.",
                "older": f"OLDER than yours (v{old and old['version']}): Use replaces yours with this one."}[how]
        call, pub = self._me()
        v = fsp.verdict(p, env, call, pub)
        st = fsp.load_state()
        act = fsp.active(mine, st)

        def done(rid):
            if rid == "check":
                self._check_key(p, env, src, v)
                return
            if rid != "use":
                return
            saved = fsp.use(p)
            if act is None or (old and act["_id"] == old["_id"]) or len(mine) == 0:
                fsp.save_state(fsp.switch_active(fsp.load_state(), saved["_id"]))
            note = ""
            if v["state"] in ("verified", "mine"):
                added = keys.trust_from_plan(saved, v["call"])
                if added:
                    note = f"; keys trusted: {', '.join(added)}"
            self.w._log(f"[fsp] imported {saved['name']} v{saved['version']} from {src} "
                        f"({v['state']}{' ' + v['call'] if v['call'] else ''}){note}")
            self.w.toast(f"{saved['name']} v{saved['version']} saved")
            self.w.plans_changed()
            self.build()

        if v["state"] in ("unknown", "changed"):
            resp = [("later", "Cancel", None), ("check", "Check the key…", "suggested")]
            default = "check"
        elif v["state"] in ("verified", "mine"):
            resp = [("later", "Cancel", None), ("use", "Use", "suggested")]
            default = "later" if how in ("same", "older") else "use"
        else:                                   # unsigned, or signed by a station key
            resp = [("later", "Cancel", None), ("use", "Use anyway", "destructive")]
            default = "later"
        self.w.ask(f"{p['name']} v{p['version']}", f"{v['text']}.\n\nFrom {src}. {what}", done, resp,
                   default=default, extra=self._fsp_rows(p))

    def _check_key(self, p, env, src, v):
        """First time (or a changed key): compare the words by eye."""
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        words = Adw.ActionRow(title=_esc(keys.fingerprint(v["key"])), subtitle=_esc(keys.fingerprint_hex(v["key"])))
        lb.append(words)
        role = v["role"] if v["role"] in keys.ROLES else "station"
        warn = "Its key has CHANGED since you last trusted it. Only say yes if they told you they made a new " \
               "key. " if v["state"] == "changed" else ""

        def done(rid):
            if rid != "yes":
                return
            keys.trust(v["call"], v["key"], role, f"fingerprint checked {datetime.now():%Y-%m-%d}")
            self.w._log(f"[keys] trusted {v['call']} ({role}) -- {keys.fingerprint(v['key'])}")
            self._offer_fsp(p, env, src)
        self.w.ask(f"Is this {v['call']}'s key?",
                   f"{warn}On {v['call']}, open Systems > Station key. The same six words? Then it's really "
                   f"theirs, and this station trusts it as {role} from now on.", done,
                   [("no", "Not the same", None), ("yes", "Same words -- trust it", "suggested")],
                   default="no", extra=lb)

    def export_fsp(self, p):
        call, pub = self._me()
        role = keys.role_in_plan(p, call, pub) if pub else None
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        sign = Adw.SwitchRow(title=f"Sign as {call or 'this station'}",
                             subtitle=(f"{role} in this plan" if role else
                                       "Not in this plan's keys: others will see an unverified signature"),
                             active=bool(call))
        sign.set_sensitive(bool(call))
        pw1 = Adw.PasswordEntryRow(title="Passphrase (8+ characters)")
        pw2 = Adw.PasswordEntryRow(title="Passphrase again")
        for r in (sign, pw1, pw2):
            lb.append(r)

        def go(rid):
            if rid != "next":
                return
            a, b = pw1.get_text(), pw2.get_text()
            if a != b:
                self.w.alert("Not exported", "The two passphrases aren't the same.")
                return
            if a and len(a) < 8:
                self.w.alert("Not exported", "Use a passphrase of at least 8 characters.")
                return
            if not a:
                self.w.confirm("Export without a passphrase?", "Anyone who gets the drive can read the plan: "
                                                               "places, people, phone numbers.",
                               lambda: self._export_to(p, call if sign.get_active() else None, None),
                               yes="Export anyway", destructive=True)
                return
            self._export_to(p, call if sign.get_active() else None, a)
        self.w.ask(f"Export {p['name']} v{p['version']}",
                   "For a USB drive. Signed, other stations know it's from you and unchanged; the passphrase "
                   "keeps a lost drive unreadable. Neither goes on the air.", go,
                   [("cancel", "Cancel", None), ("next", "Choose where…", "suggested")], default="next", extra=lb)

    def _export_to(self, p, call, passphrase):
        ext = "fsp" if (call or passphrase) else "json"
        dlg = Gtk.FileDialog(title="Export security plan", initial_name=f"{fsp._slug(p['name'])}-v{p['version']}.{ext}")
        usb = _usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))

        def done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            try:
                fsp.export(p, gf.get_path(), call=call, passphrase=passphrase)
            except (OSError, keys.KeyError_) as e:
                self.w.alert("Not exported", str(e))
                return
            how = ", ".join(x for x in ("signed" if call else "", "locked" if passphrase else "") if x) or "plain"
            self.w._log(f"[fsp] exported {p['name']} v{p['version']} ({how}) to {gf.get_path()}")
            self.w.toast(f"Exported ({how})" + ("" if passphrase else " -- keep the drive safe"))
        dlg.save(self.win, None, done)

    def new_fsp(self):
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        name = _entry("Name", "Family Security Plan")
        keys = list(fsp.PRESET_ORDER[:-1])
        preset = Adw.ComboRow(title="Level names", model=Gtk.StringList.new(
            [f"{fsp.PRESETS[k]['label']}: " + " / ".join(lv["name"] for lv in fsp.PRESETS[k]["levels"]) for k in keys]))
        lb.append(name)
        lb.append(preset)

        def done(rid):
            if rid != "make":
                return
            try:
                p = fsp.template(keys[preset.get_selected()], name=name.get_text(),
                                 author=self.w.cfg.get("mercury", {}).get("mycall", ""))
                if any(x["name"].lower() == p["name"].lower() for x in fsp.load_all()):
                    self.w.alert("Already there", f"There's a plan called {p['name']} already.")
                    return
                p = fsp.save(p)
            except ValueError as e:
                self.w.alert("Not made", str(e).capitalize())
                return
            if fsp.active(fsp.load_all(), fsp.load_state()) is None:
                fsp.save_state(fsp.switch_active(fsp.load_state(), p["_id"]))
            self.w._log(f"[fsp] new plan {p['name']} at {p['_file']}")
            self.w.alert("Plan made", f"Saved as {p['_file']}. Fill in what each level means, rally points and "
                                      "contacts in a text editor (Folder opens it) -- or later in HBlinkX -- then "
                                      "reopen this window. Custom level names: set scale preset to \"custom\" "
                                      "and give each level a name and colour.")
            self.w.plans_changed()
            self.build()
        self.w.ask("New security plan", "Starts from a template. Level names can be changed later.", done,
                   [("cancel", "Cancel", None), ("make", "Make it", "suggested")], default="make", extra=lb)

    def open_fsp_folder(self):
        fsp._private_dir(fsp.DIR)
        try:
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(str(fsp.DIR)).get_uri(), None)
        except GLib.Error as e:
            self.w.alert("Can't open the folder", f"{fsp.DIR}: {e.message}")

    # ------------------------------------------------------------ import / export

    def import_plan(self):
        dlg = Gtk.FileDialog(title="Import a comm plan")
        f = Gtk.FileFilter()
        f.set_name("Comm plan (.json)")
        f.add_pattern("*.json")
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(f)
        dlg.set_filters(store)

        def done(d, res):
            try:
                gf = d.open_finish(res)
            except GLib.Error:
                return
            try:
                p = cp.import_file(gf.get_path())
            except (OSError, ValueError, TypeError) as e:
                self.w.alert("Not imported", f"That file isn't a comm plan OffGrid can read: {e}")
                return
            self.w._log(f"[plans] imported {p['name']} from {gf.get_path()}")
            self.w.toast(f"{p['name']} imported -- switch it on to use it")
            self.build()
        dlg.open(self.win, None, done)

    def export_plan(self, p):
        dlg = Gtk.FileDialog(title="Export comm plan", initial_name=cp._slug(p["name"]) + ".json")

        def done(d, res):
            try:
                gf = d.save_finish(res)
            except GLib.Error:
                return
            try:
                cp.export(p, gf.get_path())
            except OSError as e:
                self.w.alert("Not exported", str(e))
                return
            self.w.toast(f"Exported to {gf.get_path()}")
        dlg.save(self.win, None, done)

    # ------------------------------------------------------------ sharing

    def _received_group(self, got, plans):
        g = Adw.PreferencesGroup(
            title="Received",
            description="Shared with you. Nothing here is used until you look at it and choose Use.")
        for it in got:
            when = datetime.fromtimestamp(it.get("time") or 0).strftime("%b %d %H:%M")
            src = f"from {it['from']}" if it.get("from") else "imported"
            if it["kind"] == "plan":
                how, mine = ps.compare(it["data"], plans)
                note = {"new": "new to you", "same": "same as yours",
                        "older": f"older than yours (v{mine and mine.get('version', 1)})",
                        "newer": f"newer than yours (v{mine and mine.get('version', 1)})"}[how]
                title = ps.plan_summary(it["data"])
            else:
                note, title = f"would replace your {len(self.steps)} steps", ps.pace_summary(it["data"])
            r = Adw.ActionRow(title=GLib.markup_escape_text(title),
                              subtitle=GLib.markup_escape_text(f"{src} · {when} · {note}"))
            b = Gtk.Button(label="Look", valign=Gtk.Align.CENTER)
            b.add_css_class("suggested-action")
            b.connect("clicked", lambda _b, it=it: self.look(it))
            r.add_suffix(b)
            g.add(r)
        return g

    def look(self, it):
        """What's in it, then Use / Ignore / Later."""
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        d = it["data"]
        if it["kind"] == "plan":
            how, mine = ps.compare(d, cp.load_all())
            for k in ("author", "license", "source", "notes"):
                if d.get(k):
                    lb.append(Adw.ActionRow(title=k.capitalize(), subtitle=GLib.markup_escape_text(d[k])))
            for n in d.get("nets") or []:
                freq = f"{n['freq_mhz']:.3f} MHz " if n.get("freq_mhz") else ""
                lb.append(Adw.ActionRow(title=GLib.markup_escape_text(n["name"]),
                                        subtitle=GLib.markup_escape_text(
                                            f"{freq}{n.get('mode', '')} · {cp.format_windows(n.get('windows')) or 'no set times'} UTC")))
            if d.get("templates"):
                lb.append(Adw.ActionRow(title=f"{len(d['templates'])} message templates",
                                        subtitle=GLib.markup_escape_text(", ".join(t["name"] for t in d["templates"]))))
            what = {"new": "Use adds it, switched off.",
                    "same": "You already have this exact plan.",
                    "older": f"Yours is newer (v{mine and mine.get('version', 1)}). Use replaces yours with this older one.",
                    "newer": f"Use replaces yours (v{mine and mine.get('version', 1)}) and keeps it on or off as it is."}[how]
            heading = ps.plan_summary(d)
        else:
            for s in d.get("steps") or []:
                lb.append(Adw.ActionRow(title=GLib.markup_escape_text(f"{cp.PACE_NAMES[s['level']]}: {s['title']}"),
                                        subtitle=GLib.markup_escape_text(s["note"])))
            what = (f"Use replaces your PACE list ({len(self.steps)} steps)." if self.steps
                    else "Use makes this your PACE list.")
            heading = ps.pace_summary(d)
        src = f"From {it['from']}. " if it.get("from") else ""
        sc = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=420, child=lb)

        def done(rid):
            if rid == "use":
                self._use(it)
            elif rid == "ignore":
                ps.mark(it["id"], "ignored")
                self.w._log(f"[plans] ignored {heading}")
                self.build()
        self.w.ask(heading, src + what, done,
                   [("later", "Later", None), ("ignore", "Ignore", "destructive"), ("use", "Use", "suggested")],
                   default="later", extra=sc)

    def _use(self, it):
        if it["kind"] == "plan":
            p = ps.use_plan(it["data"])
            self.w.toast(f"{p['name']} saved" + ("" if p.get("enabled") else " -- switch it on to use it"))
        else:
            self.steps = it["data"]["steps"]
            cp.save_pace(self.steps)
            self.w.toast("PACE list replaced")
        ps.mark(it["id"], "used")
        self.w._log(f"[plans] used {it['kind']} from {it.get('from') or 'a file'}")
        self.w.plans_changed()
        self.build()

    def share(self, kind, data):
        """Over HF to stations (relayed by home), or a file."""
        name = data["name"] if kind == "plan" else "your PACE list"
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        checks = []
        for call, _label, _to in self.w.mail_dests[1:]:
            names = self.w.cfg["mercury"].get("station_names") or {}
            r = Adw.SwitchRow(title=call, subtitle=GLib.markup_escape_text(names.get(call, "")))
            lb.append(r)
            checks.append((call, r))
        other = Adw.EntryRow(title=f"Other stations (callsigns, e.g. {callhint.ex(self.w.cfg, 4)} N6DEMO)")
        lb.append(other)
        direct = Adw.SwitchRow(title="Call them directly",
                               subtitle="Instead of via home. They have to be listening on this frequency.")
        lb.append(direct)
        size = len(ps.share_body(kind, data, self.w.cfg["mercury"].get("mycall", "")).encode())
        body = (f"Over HF: pick the stations; home relays it unless you call them directly (about {max(1, round(size / 1024))} KB each, "
                "plain text anyone can read). It goes out the next time mail runs. Pick your stations "
                "or type any callsigns."
                + (" Or save a file." if kind == "plan" else ""))
        responses = [("cancel", "Close", None)]
        if kind == "plan":
            responses.append(("file", "File…", None))
        responses.append(("hf", "Send over HF", "suggested"))

        def done(rid):
            if rid == "hf":
                to = [c for c, r in checks if r.get_active()]
                mine = self.w.cfg["mercury"].get("mycall", "").upper()
                for typed in other.get_text().replace(",", " ").upper().split():
                    try:
                        call = hf_mail.normalize_callsign(typed)
                    except ValueError:
                        self.w.alert("Not a callsign", f"'{typed}' doesn't look like a callsign.")
                        return
                    if call != mine and call not in to:
                        to.append(call)
                if not to:
                    self.w.toast("Pick at least one station")
                    return
                self.w.share_over_hf(kind, data, to, direct=direct.get_active())
            elif rid == "file":
                self.export_plan(data)
        self.w.ask(f"Share {name}", body, done, responses, default="hf", extra=lb)

    # ------------------------------------------------------------ PACE

    def _pace_group(self):
        self.steps = cp.load_pace()
        g = Adw.PreferencesGroup(
            title="PACE",
            description="How to reach people, in order: Primary, Alternate, Contingency, Emergency. Shown on the "
                        "Radios page with a button for each step that has an action.")
        hdr = Gtk.Box(spacing=6)
        if not self.steps:
            hdr.append(self._btn("Start from an example", self._pace_example))
        hdr.append(self._btn("Add a step", lambda: self._pace_edit(None)))
        if self.steps:
            hdr.append(self._btn("Share…", lambda: self.share("pace", self.steps)))
        g.set_header_suffix(hdr)
        for i, s in enumerate(self.steps):
            r = Adw.ActionRow(title=f"{cp.PACE_NAMES[s['level']]}: {s['title'] or '(no title)'}",
                              subtitle=s["note"])
            for icon, tip, cb in (("go-up-symbolic", "Move up", lambda i=i: self._pace_move(i, -1)),
                                  ("go-down-symbolic", "Move down", lambda i=i: self._pace_move(i, 1)),
                                  ("document-edit-symbolic", "Edit", lambda i=i: self._pace_edit(i)),
                                  ("user-trash-symbolic", "Remove", lambda i=i: self._pace_remove(i))):
                b = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER)
                b.add_css_class("flat")
                b.connect("clicked", lambda _b, cb=cb: cb())
                r.add_suffix(b)
            g.add(r)
        return g

    def _pace_save(self):
        cp.save_pace(self.steps)
        self.w.plans_changed()
        self.build()

    def _pace_example(self):
        self.steps = [cp.clean_step(s) for s in cp.example_pace(self.w._home())]
        self._pace_save()

    def _pace_move(self, i, d):
        j = i + d
        if 0 <= j < len(self.steps):
            self.steps[i], self.steps[j] = self.steps[j], self.steps[i]
            self._pace_save()

    def _pace_remove(self, i):
        self.steps.pop(i)
        self._pace_save()

    def _pace_edit(self, i):
        s = self.steps[i] if i is not None else cp.clean_step({})
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        lvl = Adw.ComboRow(title="Level", model=Gtk.StringList.new([cp.PACE_NAMES[x] for x in cp.PACE_LEVELS]))
        lvl.set_selected(cp.PACE_LEVELS.index(s["level"]))
        title = _entry("What (e.g. HF mail to home)", s["title"])
        note = _entry("Note (when, how)", s["note"])
        acts = [k for k, _l in cp.ACTIONS]
        act = Adw.ComboRow(title="Button", model=Gtk.StringList.new([lbl for _k, lbl in cp.ACTIONS]))
        act.set_selected(acts.index(s["action"]["type"]))
        target = _entry("For the button: a callsign or contact, 'js8call 7.107', or a plan name",
                        s["action"]["target"])
        for r in (lvl, title, note, act, target):
            lb.append(r)

        def done(rid):
            if rid != "save":
                return
            new = cp.clean_step({"level": cp.PACE_LEVELS[lvl.get_selected()], "title": title.get_text(),
                                 "note": note.get_text(),
                                 "action": {"type": acts[act.get_selected()], "target": target.get_text()}})
            if i is None:
                self.steps.append(new)
            else:
                self.steps[i] = new
            self._pace_save()
        self.w.ask("PACE step", "", done, [("cancel", "Cancel", None), ("save", "Save", "suggested")],
                   default="save", extra=lb)


class PlanEditor:
    """Edit one plan: details, nets (one row each, times as 'thu 01:00-03:00'), templates."""

    def __init__(self, parent, plan):
        self.parent, self.w = parent, parent.w
        self.plan = dict(plan) if plan else {"name": "", "nets": [], "templates": [], "enabled": False,
                                             "remind_min": 15}
        self.win = Adw.Window(transient_for=parent.win, modal=True, title=self.plan["name"] or "New plan",
                              default_width=640, default_height=820)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda _b: self.save())
        hb.pack_end(save)
        if plan:
            rm = Gtk.Button(label="Delete")
            rm.add_css_class("destructive-action")
            rm.connect("clicked", lambda _b: self.delete())
            hb.pack_start(rm)
        tv.add_top_bar(hb)
        self.scroller = Gtk.ScrolledWindow(vexpand=True)
        tv.set_content(self.scroller)
        self.win.set_content(tv)
        self.nets = [dict(n) for n in self.plan.get("nets") or []]
        self.tpls = [dict(t) for t in self.plan.get("templates") or []]
        self.build()
        self.win.present()

    def build(self):
        page = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Plan")
        self.f_name = _entry("Name", self.plan.get("name"))
        self.f_author = _entry("Author", self.plan.get("author"))
        self.f_license = _entry("License (e.g. CC BY-NC-SA 4.0)", self.plan.get("license"))
        self.f_source = _entry("Source (where it came from)", self.plan.get("source"))
        self.f_notes = _entry("Notes", self.plan.get("notes"))
        self.f_remind = Adw.SpinRow.new_with_range(0, 240, 5)
        self.f_remind.set_title("Remind me this many minutes before a net (0 = no)")
        self.f_remind.set_value(int(self.plan.get("remind_min", 15) or 0))
        self.f_tail = Adw.SpinRow.new_with_range(0, 60, 1)
        self.f_tail.set_title("Monitor the last minutes of each window")
        self.f_tail.set_value(int(self.plan.get("monitor_tail_min", 0) or 0))
        for r in (self.f_name, self.f_author, self.f_license, self.f_source, self.f_notes, self.f_remind, self.f_tail):
            g.add(r)
        page.add(g)

        g = Adw.PreferencesGroup(title="Nets", description="Times in UTC (Pacific is UTC-8): 'thu 01:00-03:00, "
                                                           "sat 18:00-19:00', '12:00-12:30' for every day, or "
                                                           "'always'.")
        g.set_header_suffix(self._btn("Add a net", self.add_net))
        self.net_rows = []
        for n in self.nets:
            rpt = " ".join(x for x in (n.get("tx_offset") if "tx_offset" in n else cp.offset_text(n),
                                       n.get("tone_tx", "")) if x)
            ex = Adw.ExpanderRow(title=n.get("name") or "(new net)",
                                 subtitle=f"{n.get('freq_mhz') or ''} {rpt + ' ' if rpt else ''}{n.get('mode', '')} · "
                                          f"{cp.format_windows(n.get('windows'))}".strip(" ·"))
            f = {"name": _entry("Name", n.get("name")),
                 "freq": _entry("Dial frequency (MHz)", "" if n.get("freq_mhz") is None else str(n["freq_mhz"])),
                 "mode": Adw.ComboRow(title="Mode", model=Gtk.StringList.new(cp.MODES)),
                 "windows": _entry("Windows (UTC)", cp.format_windows(n.get("windows"))),
                 "groups": _entry("Groups (e.g. @REGIONAL @FLASH)", " ".join(n.get("groups") or [])),
                 "notes": _entry("Notes", n.get("notes")),
                 "min_level": Adw.ComboRow(title="When", subtitle="Nets for a higher level only count once "
                                                                   "the security plan's level is up",
                                           model=Gtk.StringList.new(NET_LEVELS))}
            f["min_level"].set_selected(int(n.get("min_level") or 1) - 1)
            mode = n.get("mode") or "JS8"
            f["mode"].set_selected(cp.MODES.index(mode) if mode in cp.MODES else len(cp.MODES) - 1)
            # 2 m / 70 cm: what a radio needs for a repeater net (the UV-PRO's channels, net TUNE)
            f["tx"] = _entry("Repeater: offset (+0.6, -5) or TX MHz -- blank = simplex",
                             n["tx_offset"] if "tx_offset" in n else cp.offset_text(n))
            f["tone_tx"] = _entry("Tone to the repeater (100.0 or D023) -- blank = none", n.get("tone_tx", ""))
            f["tone_rx"] = _entry("Tone squelch on receive -- blank = none", n.get("tone_rx", ""))
            f["narrow"] = Adw.SwitchRow(title="Narrow (12.5 kHz)", active=bool(n.get("narrow")))
            f["band"] = Adw.ComboRow(title="Service", subtitle="Not ham: receive only on the UV-PRO",
                                     model=Gtk.StringList.new(["Amateur", "Other (GMRS, marine, business)"]),
                                     selected=1 if n.get("band_side") == "other" else 0)
            radio_rows = ("tx", "tone_tx", "tone_rx", "narrow", "band")

            def vhf(_e=None, f=f, rows=radio_rows):
                try:
                    mhz = float(f["freq"].get_text().strip().replace(",", ".") or 0)
                except ValueError:
                    mhz = 0
                for k in rows:
                    f[k].set_visible(30 <= mhz <= 1000)
            f["freq"].connect("changed", vhf)
            for k in ("name", "freq", "mode") + radio_rows + ("windows", "groups", "notes", "min_level"):
                ex.add_row(f[k])
            vhf()
            rm = self._btn("Remove this net", lambda n=n: self.remove_net(n), "destructive-action")
            rm.set_margin_top(6)
            rm.set_margin_bottom(6)
            rm.set_halign(Gtk.Align.START)
            ex.add_row(rm)
            g.add(ex)
            self.net_rows.append(f)
        page.add(g)

        g = Adw.PreferencesGroup(title="Templates",
                                 description="Show up in the compose bar. {call} {time} {date} {grid} {latlon} "
                                             "{battery} are filled in when you pick one.")
        g.set_header_suffix(self._btn("Add a template", self.add_tpl))
        self.tpl_rows = []
        for t in self.tpls:
            n, x = _entry("Template name", t.get("name")), _entry("Text", t.get("text"))
            g.add(n)
            g.add(x)
            self.tpl_rows.append((n, x))
        page.add(g)
        self.scroller.set_child(page)

    def _btn(self, label, cb, css=None):
        b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
        if css:
            b.add_css_class(css)
        b.connect("clicked", lambda _b: cb())
        return b

    def _collect(self):
        p = dict(self.plan)
        p.update(name=self.f_name.get_text(), author=self.f_author.get_text(), license=self.f_license.get_text(),
                 source=self.f_source.get_text(), notes=self.f_notes.get_text(),
                 remind_min=int(self.f_remind.get_value()), monitor_tail_min=int(self.f_tail.get_value()))
        nets = []
        for f in self.net_rows:
            net = {"name": f["name"].get_text(), "freq_mhz": f["freq"].get_text().strip() or None,
                   "mode": cp.MODES[f["mode"].get_selected()], "windows": f["windows"].get_text(),
                   "groups": f["groups"].get_text(), "notes": f["notes"].get_text(),
                   "min_level": f["min_level"].get_selected() + 1,
                   "band_side": "other" if f["band"].get_selected() == 1 else "amateur"}
            if f["tx"].get_visible():                     # only a VHF/UHF net keeps its repeater details
                net.update(tx_offset=f["tx"].get_text().strip(), tone_tx=f["tone_tx"].get_text().strip(),
                           tone_rx=f["tone_rx"].get_text().strip(), narrow=f["narrow"].get_active())
            nets.append(net)
        p["nets"] = nets
        p["templates"] = [{"name": n.get_text(), "text": x.get_text()} for n, x in self.tpl_rows]
        return p

    def _keep(self):
        """Keep what's typed while rows are added/removed (no validation yet)."""
        p = self._collect()
        self.plan.update({k: v for k, v in p.items() if k not in ("nets", "templates")})
        self.nets, self.tpls = p["nets"], p["templates"]
        for n in self.nets:
            if isinstance(n.get("windows"), str):
                try:
                    n["windows"] = cp.parse_windows(n["windows"])
                except ValueError:
                    n["windows"] = []

    def add_net(self):
        self._keep()
        self.nets.append({"name": "", "mode": "JS8", "windows": []})
        self.build()

    def remove_net(self, n):
        self._keep()
        self.nets = [x for x in self.nets if x.get("name") != n.get("name")] if n.get("name") else self.nets[:-1]
        self.build()

    def add_tpl(self):
        self._keep()
        self.tpls.append({"name": "", "text": ""})
        self.build()

    def save(self):
        p = self._collect()
        if p.get("_file"):
            p["version"] = int(p.get("version", 1) or 1) + 1      # so a station you share it with sees it's newer
        try:
            p = cp.save(p)
        except ValueError as e:
            self.w.alert("Not saved", str(e).capitalize())
            return
        self.w._log(f"[plans] saved {p['name']}")
        self.win.close()
        self.parent.build()
        self.w.plans_changed()

    def delete(self):
        def go():
            cp.delete(self.plan)
            self.win.close()
            self.parent.build()
            self.w.plans_changed()
        self.w.confirm(f"Delete {self.plan.get('name')}?", "The plan file is removed. Export it first to keep a copy.",
                       go, yes="Delete", destructive=True)
