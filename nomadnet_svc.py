"""
The NomadNet propagation node (systemd --user nomadnet.service): when it runs.

It stores and forwards LXMF messages for stations that are away, so it's worth
running at a fixed station -- and it costs battery on a laptop. Two choices,
saved as cfg["nomadnet"]["start"] (Setup > Mesh):

  button   only when you press Start -- stopped when OffGrid quits
  offgrid  when OffGrid opens: starts once rnsd is up, stops when OffGrid quits

Nothing starts with the computer (Dec 20): the old "login" choice (unit enabled)
is moved to "offgrid" and the unit disabled by mesh_start.migrate().
"""

import subprocess

UNIT = "nomadnet.service"
MODES = [("button", "When I press Start"),
         ("offgrid", "When OffGrid opens")]
IDS = [m[0] for m in MODES]
# "login" (with the computer: the unit enabled) is retired (Dec 20) -- mesh_start.migrate() moves it to
# "offgrid" and disables the unit; mode() still reads it so the move can happen


def _ctl(*args, run=None, timeout=15):
    run = run or subprocess.run
    try:
        return run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(args, 1, "", str(e))


def state(run=None):
    """{"installed", "active", "enabled"}; installed False when there's no such unit here."""
    r = _ctl("show", "-p", "LoadState", "-p", "ActiveState", "-p", "UnitFileState", UNIT, run=run)
    p = dict(ln.split("=", 1) for ln in (r.stdout or "").splitlines() if "=" in ln)
    installed = bool(p) and p.get("LoadState") not in ("not-found", "", None)
    return {"installed": installed,
            "active": p.get("ActiveState") in ("active", "activating", "reloading"),
            "enabled": p.get("UnitFileState") in ("enabled", "enabled-runtime", "linked")}


def mode(cfg, st=None, run=None):
    m = ((cfg or {}).get("nomadnet") or {}).get("start")
    if m in IDS or m == "login":
        return m
    st = st or state(run)
    return "login" if st["enabled"] else "button"


def _msg(r):
    return ((r.stderr or r.stdout or "").strip().splitlines() or [""])[-1]


def start(run=None):
    r = _ctl("start", UNIT, run=run, timeout=30)
    return r.returncode == 0, ("propagation node started" if r.returncode == 0 else
                               f"didn't start: {_msg(r) or 'see journalctl --user -u nomadnet'}")


def stop(run=None):
    r = _ctl("stop", UNIT, run=run, timeout=30)
    return r.returncode == 0, ("propagation node stopped" if r.returncode == 0 else f"didn't stop: {_msg(r)}")


def set_mode(cfg, new, run=None):
    """Save the choice; the unit stays disabled (nothing at boot or login).
    Doesn't start or stop it now -- the Start/Stop button does that. (ok, message)"""
    if new not in IDS:
        return False, f"unknown choice {new!r}"
    r = _ctl("disable", UNIT, run=run)            # never at boot or login (Dec 20)
    if r.returncode != 0:
        return False, _msg(r) or "systemctl failed"
    cfg.setdefault("nomadnet", {})["start"] = new
    return True, dict(MODES)[new]


def on_app_start(cfg, rnsd_ok=True, run=None):
    """After OffGrid's rnsd is up. Returns a log line, or ''."""
    st = state(run)
    if not st["installed"]:
        return ""
    m = mode(cfg, st)
    if m == "offgrid" and not st["active"] and rnsd_ok:
        ok, msg = start(run)
        return f"[mesh] {msg} (starts with OffGrid)"
    return ""


def on_app_quit(cfg, run=None):
    """When OffGrid quits: stop it unless it's set to run with the computer."""
    st = state(run)
    if st["installed"] and st["active"] and mode(cfg, st) != "login":
        ok, msg = stop(run)
        return f"[mesh] {msg} (OffGrid quit)"
    return ""
