"""
Is there an OffGrid update waiting? Checked quietly in the background.

Asks git (never prompts for a password) whether the checkout's branch has
new commits upstream. Offline, or git needing a login, just means "can't
tell" -- shown on the Systems page, never a popup. Only a *new* update
(one we haven't told you about yet) gets a toast.
"""

import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _git(repo, *args, timeout=30):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="true", SSH_ASKPASS="true")
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          timeout=timeout, env=env, stdin=subprocess.DEVNULL)


def check(repo, fetch=True):
    """{'state': 'available'|'current'|'offline'|'login'|'norepo', 'count', 'head',
    'upstream', 'lines'}"""
    repo = Path(os.path.expanduser(str(repo)))
    out = {"state": "norepo", "count": 0, "head": "", "upstream": "", "lines": []}
    if not (repo / ".git").exists():
        return out
    try:
        if fetch:
            r = _git(repo, "fetch", "--quiet", "origin")
            if r.returncode != 0:
                e = (r.stderr or "").lower()
                out["state"] = ("login" if any(w in e for w in ("terminal prompts disabled", "authentication",
                                                                "could not read username", "permission denied"))
                                else "offline")
                return out
        head = _git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
        up = _git(repo, "rev-parse", "--short", "@{u}").stdout.strip()
        n = _git(repo, "rev-list", "--count", "HEAD..@{u}").stdout.strip()
        lines = _git(repo, "log", "--format=%h %cs %s", "HEAD..@{u}").stdout.strip().splitlines()
    except (OSError, subprocess.TimeoutExpired):
        out["state"] = "offline"
        return out
    out.update(head=head, upstream=up, lines=lines[:10], count=int(n) if n.isdigit() else 0)
    out["state"] = "available" if out["count"] > 0 else "current"
    return out


def describe(res):
    """(light color, text) for the Systems row."""
    s = res.get("state")
    if s == "available":
        return "orange", f"{res['count']} update(s) waiting -- tap Update"
    if s == "current":
        return "green", f"up to date ({res['head']})"
    if s == "login":
        return "gray", "can't check: git needs your Forgejo login once (see update.sh)"
    if s == "norepo":
        return "gray", "no git checkout to update from"
    return "gray", "can't check right now (offline?)"


def is_new(res, last_told):
    """Toast only for an update we haven't mentioned yet."""
    return res.get("state") == "available" and res.get("upstream") and res["upstream"] != last_told


def script(repo):
    """update.sh from the checkout (newest), else the installed copy."""
    for p in (Path(os.path.expanduser(str(repo))) / "update.sh", HERE / "update.sh"):
        if p.exists():
            return p
    return None
