"""
Systems > Station > Back up, restore, reset -- the dialogs around
station_backup.py. Restore and reset run after OffGrid closes, then it
starts again.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

from gi.repository import Gio, GLib, Gtk

import config as cfgmod
import keys
import station_backup as sb

HERE = Path(__file__).resolve().parent
# wait (max 90 s) until process {pid} is gone -- a finished-but-unreaped one ("Z") counts as gone
WAIT = ('i=0; while s=$(cut -d")" -f2 /proc/{pid}/stat 2>/dev/null | cut -c2) && [ -n "$s" ] '
        '&& [ "$s" != Z ] && [ $i -lt 180 ]; do sleep 0.5; i=$((i+1)); done; ')


def _label(text, css=None):
    lb = Gtk.Label(label=text, wrap=True, xalign=0)
    if css:
        lb.add_css_class(css)
    return lb


def last_backup_text(cfg):
    t = cfg.get("last_backup") or 0
    if not t:
        return "Last backup: never"
    days = int((time.time() - t) // 86400)
    return "Last backup: " + ("today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago")


def _initial_folder(dlg):
    try:
        import plans_gtk
        usb = plans_gtk._usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))
    except Exception:
        pass


def _restart_with(w, stage_dir):
    """Quit, let the helper do the staged work, start OffGrid again."""
    run = HERE / "run.sh"
    start = ["bash", str(run)] if run.exists() else [sys.executable, str(HERE / "main.py")]
    helper = [sys.executable, str(HERE / "station_backup.py"), "--apply", str(stage_dir)]
    # wait until this OffGrid has really gone (it saves settings and stops the radio
    # programs on the way out -- doing the work before that would be undone), max 90 s
    script = (WAIT.format(pid=os.getpid()) + 'sleep 1; "$0" "$1" "$2" "$3"; shift 3; exec "$@"')
    subprocess.Popen(["sh", "-c", script, *helper, *start], start_new_session=True, cwd=str(HERE),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    w.quit_app()


# ------------------------------------------------------------ back up

def backup(w, then=None):
    call = (w.cfg["mercury"].get("mycall") or "").upper()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.append(_label("In it: " + ", ".join(sb.describe()) + ". Not messages. Not installed programs, Bluetooth "
                      "pairings or the TNC's system rule -- reinstall and Set up… bring those back."))
    box.append(_label("It holds this station's private key -- whoever restores it becomes " + (call or "this station")
                      + ". Keep it on a USB stick you look after. Never send it over the air or share it like "
                        "a settings file.", "warning"))
    p1 = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="Passphrase (8+ characters)")
    p2 = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="The same again")
    box.append(p1)
    box.append(p2)
    box.append(_label("Without the passphrase the backup can't be opened -- by anyone, you included.", "dim-label"))

    def go(rid):
        if rid != "save":
            return
        pw = p1.get_text()
        if len(pw) < 8 or pw != p2.get_text():
            w.alert("Passphrase", "At least 8 characters, typed the same twice.")
            return
        try:
            b = sb.build(call, pw)
        except (sb.Bad, keys.KeyError_) as e:
            w.alert("No backup made", str(e))
            return
        dlg = Gtk.FileDialog(title="Save the station backup", initial_name=sb.file_name(b))
        _initial_folder(dlg)

        def saved(d, res):
            try:
                path = d.save_finish(res).get_path()
                sb.write(b, path)
            except GLib.Error:
                return
            except OSError as e:
                w.alert("Not saved", str(e))
                return
            w.cfg["last_backup"] = int(time.time())
            cfgmod.save_config(w.cfg, changed=["last_backup"])
            w._log(f"[backup] station backup saved: {path}")
            w.toast(f"Backed up to {os.path.basename(path)}")
            if then:
                then()
        dlg.save(w.win, None, saved)
    w.ask(f"Back up {call or 'this station'}", "Everything needed to rebuild this computer as this station, locked "
          "with a passphrase.", go, [("cancel", "Cancel", None), ("save", "Save…", "suggested")],
          default="save", extra=box)


# ------------------------------------------------------------ this computer (after a restore)

def check_computer(w, after_restore=False):
    """What a backup can't carry -- pairings, ports, sound cards, programs --
    checked here, each with the place to fix it."""
    import threading
    import restore_check
    win = Gtk.Window(transient_for=w.win, modal=True, default_width=560, default_height=520,
                     title="After the restore" if after_restore else "Check this computer")
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=16, margin_bottom=16,
                  margin_start=16, margin_end=16)
    box.append(_label("Restored. A backup can't carry Bluetooth pairings, which serial port or sound card a "
                      "radio is on here, or installed programs -- this is how they stand on this computer:"
                      if after_restore else "What a backup can't carry, as it stands on this computer:"))
    lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
    lst.append(Gtk.Label(label="Checking…", margin_top=10, margin_bottom=10))
    box.append(lst)
    done = Gtk.Button(label="Done", halign=Gtk.Align.END)
    done.add_css_class("suggested-action")
    done.connect("clicked", lambda _b: win.close())
    box.append(done)
    win.set_child(Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER))
    fixes = {"tncs": ("TNCs…", w.open_tncs), "radios": ("Radio profiles…", w.open_profiles),
             "reticulum": ("TNCs…", w.open_tncs),
             "programs": ("Programs…", lambda: __import__("programs_gtk").open_window(w))}

    def show(rows):
        c = lst.get_first_child()
        while c:
            n = c.get_next_sibling()
            lst.remove(c)
            c = n
        import gi
        gi.require_version("Adw", "1")
        from gi.repository import Adw
        for it in rows:
            r = Adw.ActionRow(title=it["title"], subtitle=GLib.markup_escape_text(it["detail"]))
            r.set_subtitle_lines(0)
            if it["ok"] is None:                     # neither good nor a problem (a radio not plugged in now)
                im = Gtk.Image.new_from_icon_name("media-playback-pause-symbolic")
                im.add_css_class("dim-label")
            else:
                im = Gtk.Image.new_from_icon_name("object-select-symbolic" if it["ok"] else "dialog-warning-symbolic")
                im.add_css_class("success" if it["ok"] else "warning")
            r.add_prefix(im)
            if it["fix"] in fixes:
                label, fn = fixes[it["fix"]]
                b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, fn=fn: (win.close(), fn()))
                r.add_suffix(b)
            lst.append(r)
        bad = sum(1 for it in rows if it["ok"] is False)
        w._log(f"[backup] this computer: {bad} thing(s) to do" if bad else "[backup] this computer: all good")
        return False

    threading.Thread(target=lambda: GLib.idle_add(show, restore_check.items(w.cfg)), daemon=True).start()
    win.present()
    return win


# ------------------------------------------------------------ restore

def restore(w):
    dlg = Gtk.FileDialog(title="Restore a station backup")
    _initial_folder(dlg)

    def picked(d, res):
        try:
            path = d.open_finish(res).get_path()
            b = sb.read(path)
        except GLib.Error:
            return
        except sb.Bad as e:
            w.alert("Not a station backup", str(e))
            return
        _restore_ask(w, b)
    dlg.open(w.win, None, picked)


def _restore_ask(w, b):
    me = (w.cfg["mercury"].get("mycall") or "").upper()
    made = time.strftime("%Y-%m-%d %H:%M", time.localtime(b["made"]))
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.append(_label(f"Backup of {b['call'] or '?'} from {made}" + (f" (computer: {b['host']})" if b.get("host")
                                                                         else "") + "."))
    warn = (f"This computer becomes {b['call']}"
            + (f" (it's {me} now)" if me and me != b["call"] else "")
            + ". Don't run the old computer as the same station at the same time -- two stations with one key "
              "(and one mesh address) confuse home and the mesh.")
    box.append(_label(warn, "warning"))
    box.append(_label("What's here now isn't deleted: it's moved to a before-restore folder. OffGrid closes, "
                      "restores, and starts again.", "dim-label"))
    pw = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text="The backup's passphrase")
    box.append(pw)

    def go(rid):
        if rid != "restore":
            return
        try:
            files = sb.open_backup(b, pw.get_text())
        except keys.KeyError_ as e:
            w.alert("Not opened", str(e))
            return
        except (sb.Bad, ValueError) as e:
            w.alert("Not restored", str(e))
            return
        d = sb.stage("restore", files)
        w._log(f"[backup] restoring {b['call']} ({len(files)} files) -- restarting")
        _restart_with(w, d)
    w.ask(f"Restore {b['call'] or 'a station'}?", "", go,
          [("cancel", "Cancel", None), ("restore", "Restore and restart", "destructive")], default="cancel", extra=box)


# ------------------------------------------------------------ reset / erase

def reset(w):
    call = (w.cfg["mercury"].get("mycall") or "").upper()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.append(_label(last_backup_text(w.cfg) + ". Back up first if you might want this station again."))
    bb = Gtk.Button(label="Back up first…", halign=Gtk.Align.START)
    box.append(bb)
    r1 = Gtk.CheckButton()
    r1.set_child(_label("Reset this station -- start fresh: settings, radios, radio setups and TNCs, plans, comm plans, "
                        "messages, APRS, signal history all cleared; OffGrid opens the first-run setup. The "
                        "station key and trusted keys stay, so home still knows this station. (Everything "
                        "cleared is kept in a before-reset folder, just in case.)"))
    r2 = Gtk.CheckButton(group=r1)
    r2.set_child(_label("Erase this station -- all of that AND the station key and trusted keys, gone for good. "
                        "For retiring or handing on this computer."))
    r1.set_active(True)
    box.append(r1)
    box.append(r2)

    def go(rid):
        if rid != "go":
            return
        if r2.get_active():
            erase_ask(w, call)
        else:
            w._log("[backup] resetting the station -- restarting")
            _restart_with(w, sb.stage("reset"))
    bb.connect("clicked", lambda _b: backup(w))
    w.ask(f"Reset {call or 'this station'}?", "", go,
          [("cancel", "Cancel", None), ("go", "Next…", "destructive")], default="cancel", extra=box)
    d = w.last_dialog
    r2.connect("toggled", lambda b: d.set_response_label("go", "Erase…" if b.get_active() else "Reset and restart"))
    d.set_response_label("go", "Reset and restart")


def erase_ask(w, call):
    """The last word before erasing: its own pop-up (a box inside the reset
    dialog was easy to miss on a small screen). Erase stays greyed out until
    the callsign is typed."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    box.append(_label("The station key, trusted keys, settings, plans, comm plans, messages and radio setups -- "
                      "all deleted, nothing kept aside. Only a backup brings this station back.", "warning"))
    box.append(_label(f"Home still trusts {call or 'this station'}'s key until you remove it there (HBlinkX: "
                      "Plans > Security plan > Keys). Do that too if this computer is lost or handed on.",
                      "dim-label"))
    if not call:
        w.alert("Can't erase", "This station has no callsign set, so there's nothing to type to confirm. "
                "Use Reset instead.")
        return
    box.append(_label(f"Type {call} to erase it:", "heading"))
    entry = Gtk.Entry(placeholder_text=call, activates_default=False)
    entry.add_css_class("title-3")
    box.append(entry)

    def go(rid):
        if rid != "erase":
            return
        if entry.get_text().strip().upper() != call:            # (the button is off until it matches)
            return
        w._log(f"[backup] erasing {call} -- restarting")
        _restart_with(w, sb.stage("erase"))
    w.ask(f"Erase {call} for good?", "", go,
          [("cancel", "Cancel", None), ("erase", "Erase", "destructive")], default="cancel", extra=box)
    d = w.last_dialog
    d.set_response_enabled("erase", False)
    entry.connect("changed", lambda e: d.set_response_enabled("erase", e.get_text().strip().upper() == call))
    GLib.idle_add(lambda: (entry.grab_focus(), False)[1])

