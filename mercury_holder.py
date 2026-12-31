"""
Who is using Mercury, and is that what OffGrid expects?

Mercury 1.9.24+ serves one program at a time on its TNC ports. OffGrid
starts the two programs that should ever hold it: mercury-connector (mail)
and Pat (the Pat switch). Anything else holding it -- a pat@ service someone
enabled, a stray HF Contact, a hung client -- quietly locks mail out, so the
Systems page shows it as a warning light, by name.

Linux only, and only programs run by this user (their sockets are in /proc).
"""

import os
import re

_TABLES = ("net/tcp", "net/tcp6")


def _client_inodes(port, proc):
    """Socket inodes of ESTABLISHED connections whose far end is `port`."""
    inodes = set()
    for table in _TABLES:
        try:
            with open(os.path.join(proc, table)) as f:
                rows = f.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            p = row.split()
            if len(p) < 10 or p[3] != "01":
                continue
            try:
                if int(p[2].rsplit(":", 1)[1], 16) == port and p[9] != "0":
                    inodes.add(p[9])
            except (IndexError, ValueError):
                continue
    return inodes


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


def name_of(pid, proc="/proc"):
    comm = _read(os.path.join(proc, str(pid), "comm")).decode("utf-8", "replace").strip()
    args = [a.decode("utf-8", "replace") for a in _read(os.path.join(proc, str(pid), "cmdline")).split(b"\0") if a]
    line = " ".join(args).lower()
    if "mercury-connector" in line or comm.startswith("mercury-connect"):
        return "mercury-connector"
    if "hf-contact" in line or "hf_contact" in line:
        return "HF Contact"
    if comm == "pat" or (args and os.path.basename(args[0]) == "pat"):
        return "Pat"
    return comm or (os.path.basename(args[0]) if args else f"pid {pid}")


def unit_of(pid, proc="/proc"):
    """The systemd service a pid runs in (e.g. pat@ham.service), or ''.
    Desktop apps live in app-*.scope / session scopes: those return ''."""
    for line in _read(os.path.join(proc, str(pid), "cgroup")).decode("utf-8", "replace").splitlines():
        m = re.search(r"/([^/]+\.service)$", line)
        if m and not m.group(1).startswith(("app-", "user@", "session-")):
            return m.group(1)
    return ""


def holders(port, proc="/proc"):
    """[(pid, name, unit)] of this user's programs connected to `port`."""
    want = {f"socket:[{i}]" for i in _client_inodes(port, proc)}
    if not want:
        return []
    found = set()
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return []
    for pid in pids:
        fd_dir = os.path.join(proc, pid, "fd")
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                if os.readlink(os.path.join(fd_dir, fd)) in want:
                    found.add(int(pid))
                    break
            except OSError:
                continue
    return [(pid, name_of(pid, proc), unit_of(pid, proc)) for pid in sorted(found)]


def describe(h):
    pid, name, unit = h
    return f"{name} (pid {pid}{', ' + unit if unit else ''})"


def assess(mercury_running, holders_, ours, mail_paused, connector_running, connector_alone_s=0, grace_s=45):
    """(color, text, foreign) for the Systems light.

    ours: {pid: label} of what OffGrid started (connector, Pat).
    connector_alone_s: how long the connector has been running without
    holding Mercury. foreign: the holders OffGrid didn't start."""
    if not mercury_running:
        return "gray", "Mercury not running", []
    foreign = [h for h in holders_ if h[0] not in ours]
    mine = [ours[h[0]] for h in holders_ if h[0] in ours]
    if foreign:
        who = ", ".join(describe(h) for h in foreign)
        if mail_paused and not connector_running:
            return "orange", f"lent to {who}", foreign          # Pause mail: that's the point
        hint = ""
        unit = next((h[2] for h in foreign if h[2]), "")
        if unit:
            hint = f" -- if you don't need it: sudo systemctl disable --now {unit}"
        return "red", f"{who} has Mercury, not OffGrid -- mail is locked out{hint}", foreign
    if mine:
        return "green", " + ".join(mine), []
    if connector_running and connector_alone_s >= grace_s:
        return "red", "mercury-connector isn't connected to Mercury", []
    if mail_paused:
        return "gray", "free (mail paused)", []
    return "gray", "free", []
