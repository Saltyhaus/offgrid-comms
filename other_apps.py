"""
Lending the HF radio to other apps: WS (WSJT-X Improved, renamed "WS -
Digital Mode Suite" in 3.2; plain WSJT-X works too), JS8Call (and
GridTracker next to them).

OffGrid stops Mercury, the connector and modem73 (they hold the sound
card) but keeps rigctld running, so the other apps share the radio
through it -- set each one's Radio to "Hamlib NET rigctl" with the network
server 127.0.0.1:<the radio's rigctld port>. OffGrid still knows the
frequency that way and nobody fights over the serial port.

This module only finds, starts and watches the programs and reads their
settings; the window does the asking.
"""

import configparser
import os
import shutil
import subprocess
from pathlib import Path

APPS = {
    "wsjtx": {"name": "WS (WSJT-X)", "bins": ["ws", "wsjtx"], "procs": ["ws", "wsjtx", "jt9"],
              "ini": ["~/.config/WS.ini", "~/.config/WSJT-X.ini"], "radio_app": True},
    "js8call": {"name": "JS8Call", "bins": ["js8call"], "procs": ["js8call", "js8"],
                "ini": "~/.config/JS8Call.ini", "radio_app": True},
    "gridtracker": {"name": "GridTracker", "bins": ["gridtracker2", "GridTracker2", "gridtracker", "GridTracker"],
                    "procs": ["gridtracker2", "GridTracker2", "gridtracker", "GridTracker"],
                    "ini": None, "radio_app": False},
}
RADIO_APPS = [k for k, a in APPS.items() if a["radio_app"]]
NET_RIG = "Hamlib NET rigctl"


def ini_path(key):
    """The app's settings file: the first of its names that exists, else the
    first name (where it will be). None for apps without one."""
    names = APPS[key]["ini"]
    if not names:
        return None
    names = [names] if isinstance(names, str) else names
    for n in names:
        if Path(os.path.expanduser(n)).exists():
            return n
    return names[0]


def find(key, cfg=None):
    """Path of the program, or None. other_apps.<key> in config.json wins
    (an AppImage in ~/Applications, say)."""
    own = ((cfg or {}).get("other_apps") or {}).get(key)
    if own:
        p = os.path.expanduser(own)
        return p if (os.path.isfile(p) and os.access(p, os.X_OK)) else shutil.which(own)
    for b in APPS[key]["bins"]:
        p = shutil.which(b)
        if p:
            return p
    for d in ("~/Applications", "~/.local/bin", "/opt"):
        d = Path(os.path.expanduser(d))
        if d.is_dir():
            for f in sorted(d.glob("*")):
                n = f.name.lower()
                if any(n.startswith(b.lower()) for b in APPS[key]["bins"]) and os.access(f, os.X_OK) \
                        and f.is_file():
                    return str(f)
    return None


def running(proc_root="/proc"):
    """{app key: [pids]} for the apps running now."""
    out = {}
    try:
        pids = [p for p in os.listdir(proc_root) if p.isdigit()]
    except OSError:
        return out
    for pid in pids:
        try:
            comm = Path(proc_root, pid, "comm").read_text().strip()
        except OSError:
            continue
        for key, a in APPS.items():
            if comm in a["procs"] or comm.lower() in (p.lower() for p in a["procs"]):
                out.setdefault(key, []).append(int(pid))
    return out


def radio_holder(run=None):
    """Name of the radio app running (WSJT-X / JS8Call), or None."""
    r = running() if run is None else run
    for key in RADIO_APPS:
        if key in r:
            return APPS[key]["name"]
    return None


def launch(path, log=None):
    try:
        subprocess.Popen([path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError as e:
        if log:
            log(f"[apps] couldn't start {path}: {e}")
        return False


def cat_problem(key, rig_port, ini_path=None):
    """None if WSJT-X / JS8Call is set to share the radio through rigctld on
    rig_port; otherwise a sentence saying what to set."""
    a = APPS[key]
    want = f"127.0.0.1:{rig_port}"
    how = (f"In {a['name']}: File > Settings > Radio, set Rig to \"{NET_RIG}\" and "
           f"Network Server to {want}, PTT method CAT.")
    path = Path(os.path.expanduser(ini_path or globals()["ini_path"](key)))
    if not path.exists():
        return f"{a['name']} hasn't been set up yet. {how}"
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(path, encoding="utf-8")
    except (configparser.Error, OSError, UnicodeError):
        return None                       # can't tell -- don't nag
    sec = cp["Configuration"] if cp.has_section("Configuration") else None
    if sec is None:
        return None
    rig = sec.get("Rig", "").strip().strip('"')
    port = sec.get("CATNetworkPort", "").strip().strip('"')
    if rig != NET_RIG:
        return f"{a['name']} talks to the radio on its own ({rig or 'no rig set'}), which clashes with OffGrid. {how}"
    if port and port.replace("localhost", "127.0.0.1") != want:
        return f"{a['name']} points at {port}, but this radio's rig control is on {want}. {how}"
    return None
