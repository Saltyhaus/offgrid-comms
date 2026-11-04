"""
OffGrid Comms - is this machine's Mercury the same version as home's?

Mercury 1.9.20 and later all connect to each other, and to nothing older
(an older station hears the calls but never connects; 1.9.13 and 1.9.21
don't). So a portable that's out of step with home can't send mail.
Better to find out at home, before a trip.

  this machine   `mercury -V` on the binary OffGrid runs (1.9.21 and newer
                 answer it; an older build prints its usage instead)
  home           "mercury_version" in home's published status file
                 (mercury.home_status_url in config.json, e.g. the
                 hf-contact.json your home station's website serves)

No internet (the normal state in the field), no URL set, or anything
unexpected: no comparison, never an error.
"""
import json
import os
import re
import subprocess
import urllib.request

VERSION_RE = re.compile(r"Mercury Version (\d{1,3}\.\d{1,3}\.\d{1,3})")
PLAIN_RE = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")


def binary_version(path):
    """("ok", "1.9.21") / ("old", None) / ("missing", None)."""
    if not path or not os.path.isfile(os.path.expanduser(path)):
        return "missing", None
    try:
        r = subprocess.run([os.path.expanduser(path), "-V"], capture_output=True, text=True,
                           timeout=6, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return "missing", None
    m = VERSION_RE.search((r.stdout or "") + (r.stderr or ""))
    return ("ok", m.group(1)) if m else ("old", None)


def home_version(url, timeout=6):
    """Home's published Mercury version, or None (offline, not set, not published)."""
    if not url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "offgrid-comms"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            doc = json.loads(r.read(65536).decode("utf-8"))
    except Exception:
        return None
    v = doc.get("mercury_version") if isinstance(doc, dict) else None
    return v if isinstance(v, str) and PLAIN_RE.fullmatch(v) else None


COMPAT_FROM = (1, 9, 20)      # 1.9.20 and later connect to each other (Mercury 1.9.22 release notes)


def _parse(v):
    return tuple(int(x) for x in v.split(".")) if v and PLAIN_RE.fullmatch(v) else None


def compatible(a, b):
    """True (they connect), False (they don't), None (two different versions
    older than 1.9.20: often not, can't say)."""
    ta, tb = _parse(a), _parse(b)
    if not ta or not tb:
        return None
    if ta == tb:
        return True
    if (ta >= COMPAT_FROM) and (tb >= COMPAT_FROM):
        return True
    if (ta >= COMPAT_FROM) != (tb >= COMPAT_FROM):
        return False
    return None


def summarize(local, home, home_name="home"):
    """(light, subtitle, mismatch) for the Systems tab row."""
    state, mine = local
    if state == "missing":
        return "gray", "Mercury not found", False
    here = mine if state == "ok" else "older than 1.9.21 (doesn't report a version)"
    if not home:
        return ("green" if state == "ok" else "gray"), f"{here} · {home_name} unknown (offline?)", False
    if state == "ok" and mine == home:
        return "green", f"{mine} · {home_name} {home} ✓", False
    if state == "ok" and compatible(mine, home):
        return "green", f"{mine} · {home_name} {home} ✓ (they connect)", False
    if state == "ok" and compatible(mine, home) is False:
        need = home if _parse(home) > _parse(mine) else mine
        return "orange", (f"{here} · {home_name} runs {home} -- these don't connect: "
                          f"update to {need} or newer before you go"), True
    return "orange", (f"{here} · {home_name} runs {home} -- update before you go: "
                      f"these versions may not connect"), True
