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


# Which versions connect to each other (Mercury's release notes). Each group
# connects only within itself; 1.9.25 broke from 1.9.20-1.9.24 (RELEASE-1.9.25.md),
# 1.9.27 connects only to 1.9.27 (RELEASE-1.9.27.md), and 1.9.28 refuses 1.9.21-1.9.27 both ways (its
# README; 1.9.28 has no RELEASE notes). 1.9.28 wraps the connect minor to 0, which 1.9.20 also used: Mercury
# can't tell those two apart, so never pair them -- this table keeps 1.9.28 in a group of its own.
GROUPS = [((1, 9, 28), (1, 9, 29)),       # 1.9.29's release notes: group 1 is 1.9.28 and 1.9.29
          ((1, 9, 27), (1, 9, 27)),
          ((1, 9, 25), (1, 9, 26)),
          ((1, 9, 20), (1, 9, 24)),
          ((1, 9, 19), (1, 9, 19)),
          ((1, 9, 18), (1, 9, 18)),
          ((0, 0, 0), (1, 9, 17))]
COMPAT_FROM = (1, 9, 20)        # kept for older callers


def _parse(v):
    return tuple(int(x) for x in v.split(".")) if v and PLAIN_RE.fullmatch(v) else None


def _group(t):
    try:                                   # the newest table an update check has read, if any
        import mercury_update
        learned = mercury_update.learned_groups()
    except Exception:
        learned = None
    if learned:
        g = mercury_update.group_of(t, learned)
        if g is not None:
            return ("learned", g)
    for i, (lo, hi) in enumerate(GROUPS):
        if lo <= t <= hi:
            return i
    return None                  # newer than anything known: can't say


def compatible(a, b):
    """True (they connect), False (they don't), None (can't say: a version
    newer than this table knows)."""
    ta, tb = _parse(a), _parse(b)
    if not ta or not tb:
        return None
    if ta == tb:
        return True
    ga, gb = _group(ta), _group(tb)
    if ga is None or gb is None:
        return None
    return ga == gb


_CLASH = re.compile(r"from Mercury (\d+\.\d+\.\d+) or older.*the versions do not connect"
                    r"|from a station of protocol minor \d+ \(Mercury (\d+\.\d+\.\d+) or older"   # 1.9.27, 1.9.28
                    r"|(answered on a protocol minor this build does not connect to)"                 # 1.9.27
                    r"|from another protocol version", re.I)


_MINORS = re.compile(r"protocol minor (\d+) \(Mercury [\d.]+ or older; this build is minor (\d+)(, wrapped)?\)")


def version_clash(line):
    """A line from Mercury's own log saying a station called (or answered) on
    a version that doesn't connect to this one -- the on-air proof, no
    internet needed. Returns a short message, or None."""
    m = _CLASH.search(line or "")
    if not m:
        return None
    # 1.9.27 hearing 1.9.28: 1.9.28 wrapped its protocol minor round to 0, and 1.9.27 (minor 3, no "wrapped")
    # reads that as older and logs "Mercury 1.9.26 or older" -- the newer station is the caller, not this one
    mm = _MINORS.search(line or "")
    if mm and int(mm.group(1)) == 0 and int(mm.group(2)) == 3 and not mm.group(3):
        return ("A station called with a NEWER Mercury (1.9.28 or later) -- it doesn't connect to this "
                "version. Update this station to match.")
    old = m.group(1) or m.group(2)
    if old:
        return (f"A station called with Mercury {old} or older -- it doesn't connect to this "
                f"version. Update it.")
    if m.group(3):
        return ("The station you called answered on a Mercury version that doesn't connect to this "
                "one. One of you needs to update.")
    return "A station called with a much older Mercury -- they don't connect. Update it."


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
        if _parse(home) > _parse(mine):
            fix = f"update to {home} or newer before you go"
        else:                     # this station went ahead of home: home has to follow, or this one go back
            fix = f"{home_name} needs {mine} too (or put this station back on {home})"
        return "orange", f"{here} · {home_name} runs {home} -- these don't connect: {fix}", True
    return "orange", (f"{here} · {home_name} runs {home} -- update before you go: "
                      f"these versions may not connect"), True


# ------------------------------------------------------------ encryption (1.9.27)

# Mercury 1.9.27 can encrypt sessions ([crypto] mode = off | optional |
# required, off by default). OffGrid's own switch for it is mercury_crypto;
# these read what a mercury.ini says.
def ini_files(workdir, home=None, extra_args=()):
    """Where Mercury reads its settings, in its own order: -C <file>, else
    mercury.ini in the working directory, else ~/.config/mercury, else /etc."""
    args = list(extra_args or ())
    if "-C" in args and args.index("-C") + 1 < len(args):
        return [os.path.expanduser(args[args.index("-C") + 1])]
    home = home or os.path.expanduser("~")
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return [os.path.join(os.path.expanduser(str(workdir)), "mercury.ini"),
            os.path.join(xdg, "mercury", "mercury.ini"), "/etc/mercury/mercury.ini"]


def crypto_mode(paths):
    """(mode, path): [crypto] mode from the first settings file that exists
    ("off" if it doesn't say), or ("off", None) when there's none."""
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        sec, mode = None, "off"
        for line in lines:
            t = line.split(";")[0].split("#")[0].strip()
            if t.startswith("[") and t.endswith("]"):
                sec = t[1:-1].strip().lower()
            elif sec == "crypto" and "=" in t:
                k, _, v = t.partition("=")
                if k.strip().lower() == "mode":
                    mode = v.strip().lower() or "off"
        return mode, p
    return "off", None
