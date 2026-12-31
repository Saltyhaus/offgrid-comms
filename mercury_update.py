"""
Updating Mercury from OffGrid (Systems > Status and updates > Programs).

Mercury has no Linux package: it's built from its git repository and
installed to /usr/bin/mercury (`make install`). The update does the same
thing by hand, one step at a time, with the output shown:

  1. find this computer's Mercury source (mercury.source_dir, else
     ~/mercury, ~/src/mercury -- a clone of Rhizomatica/mercury), or clone
     it into ~/src/mercury
  2. build the release tag there (as you, no password)
  3. keep the running binary as /usr/bin/mercury-<old version>, install the
     new one (your password, once)
  4. check `mercury -V` says the new version

Which versions talk to each other comes from the release's own notes
(docs/RELEASE-<version>.md, "Which versions talk to each other"): since
1.9.25 a release can break from the one before it, and then one station
updating alone can't reach home. So OffGrid says which it is before it
starts, and never updates by itself. mercury.ini isn't touched.
"""

import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

import config as cp

REPO = "https://github.com/Rhizomatica/mercury"
RAW = "https://raw.githubusercontent.com/Rhizomatica/mercury/{tag}/docs/RELEASE-{ver}.md"
TAG_RE = re.compile(r"refs/tags/v(\d{1,3})\.(\d{1,3})\.(\d{1,3})$")     # releases only: no -macos15, pre
VER_RE = re.compile(r"(\d{1,3})\.(\d{1,3})\.(\d{1,3})")
GROUPS_FILE = Path(cp.CONFIG_DIR) / "mercury_groups.json"            # the newest table seen
# libsodium-dev: Mercury 1.9.27 builds its (optional, off by default) encryption with it --
# mercury_crypto's setting turns it on; without it, Mercury can't encrypt at all
# Dec 29: the rest of Mercury 1.9.29's Build-Depends (debian/control) -- a new computer has none
NEEDS = ["build-essential", "pkg-config", "libasound2-dev", "libpulse-dev", "libhamlib-dev", "libsodium-dev",
         "make", "git", "libhidapi-dev", "libgpiod-dev", "libssl-dev", "libfftw3-dev", "golang-go",
         "libgl1-mesa-dev", "xorg-dev", "libwayland-dev", "libxkbcommon-dev"]


def vt(v):
    m = VER_RE.fullmatch((v or "").strip().lstrip("v"))
    return tuple(int(x) for x in m.groups()) if m else None


def vs(t):
    return ".".join(str(x) for x in t)


# ------------------------------------------------------------ what's out

def latest(timeout=20):
    """Newest release version ("1.9.26"), or None (offline, git missing)."""
    try:
        r = subprocess.run(["git", "ls-remote", "--tags", "--refs", REPO], capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError):
        return None
    return newest_tag(r.stdout)


def newest_tag(ls_remote_text):
    best = None
    for line in (ls_remote_text or "").splitlines():
        m = TAG_RE.search(line.strip())
        if m:
            t = tuple(int(x) for x in m.groups())
            best = max(best, t) if best else t
    return vs(best) if best else None


def release_notes(ver, src=None, timeout=15):
    """docs/RELEASE-<ver>.md from the tag: the local clone if it has it, else GitHub."""
    if src:
        try:
            r = subprocess.run(["git", "-C", str(src), "show", f"v{ver}:docs/RELEASE-{ver}.md"],
                               capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
            if r.returncode == 0 and r.stdout:
                return r.stdout
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        req = urllib.request.Request(RAW.format(tag=f"v{ver}", ver=ver), headers={"User-Agent": "offgrid-comms"})
        with urllib.request.urlopen(req, timeout=timeout) as f:
            return f.read(512 * 1024).decode("utf-8", "replace")
    except Exception:
        return None


def parse_groups(md):
    """The "Which versions talk to each other" table as [[(lo, hi), ...], ...]
    (one list of ranges per group), or None if the notes have no table."""
    if not md:
        return None
    sec = re.search(r"#+\s*Which versions talk to each other(.*?)(\n#+\s|\Z)", md, re.S | re.I)
    if not sec:
        return None
    groups = []
    for line in sec.group(1).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not cells[0].isdigit():
            continue
        ranges = []
        for part in re.split(r",|\band\b(?!\s+older)", cells[1]):
            part = part.strip()
            if not part:
                continue
            m = re.fullmatch(r"([\d.]+)\s+to\s+([\d.]+)", part)
            o = re.fullmatch(r"([\d.]+)\s+and\s+older", part)
            if m and vt(m.group(1)) and vt(m.group(2)):
                ranges.append((vt(m.group(1)), vt(m.group(2))))
            elif o and vt(o.group(1)):
                ranges.append(((0, 0, 0), vt(o.group(1))))
            elif vt(part):
                ranges.append((vt(part), vt(part)))
        if ranges:
            groups.append(ranges)
    return groups or None


def group_of(v, groups):
    t = vt(v) if isinstance(v, str) else v
    if not t or not groups:
        return None
    for i, rs in enumerate(groups):
        if any(lo <= t <= hi for lo, hi in rs):
            return i
    return None


def verdict(have, new, groups):
    """"same" (they connect), "breaks" (they don't), "unknown".
    Without a table from the release's notes (1.9.28 shipped none), OffGrid's own table decides."""
    a, b = group_of(have, groups), group_of(new, groups)
    if a is None or b is None:
        import mercury_check
        c = mercury_check.compatible(have, new)
        return "unknown" if c is None else ("same" if c else "breaks")
    return "same" if a == b else "breaks"


def remember_groups(groups):
    try:
        GROUPS_FILE.parent.mkdir(parents=True, exist_ok=True)
        GROUPS_FILE.write_text(json.dumps([[[list(lo), list(hi)] for lo, hi in g] for g in groups]))
    except OSError:
        pass


def learned_groups():
    try:
        raw = json.loads(GROUPS_FILE.read_text())
        return [[(tuple(lo), tuple(hi)) for lo, hi in g] for g in raw]
    except (OSError, ValueError, TypeError):
        return None


# ------------------------------------------------------------ this computer

def binary_path(cfg):
    b = (cfg.get("mercury") or {}).get("binary") or "mercury"
    p = shutil.which(os.path.expanduser(b))
    return p or (os.path.expanduser(b) if os.path.isabs(os.path.expanduser(b)) else "/usr/bin/mercury")


def _is_mercury_clone(d):
    try:
        r = subprocess.run(["git", "-C", str(d), "remote", "-v"], capture_output=True, text=True, timeout=5,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(re.search(r"Rhizomatica/mercury(\.git)?\s", r.stdout or ""))


def find_source(cfg, home=None):
    """This computer's Mercury clone, or None."""
    home = Path(home or Path.home())
    want = (cfg.get("mercury") or {}).get("source_dir")
    cands = [Path(os.path.expanduser(want))] if want else []
    cands += [home / "mercury", home / "src" / "mercury", home / "mercury-src"]
    for d in cands:
        if (d / ".git").is_dir() and _is_mercury_clone(d):
            return d
    return None


def plan(cfg, have, new, home=None):
    """Everything the dialog needs: {src, clone_to, bin, keep_as, argvs}."""
    home = Path(home or Path.home())
    src = find_source(cfg, home)
    dest = src or home / "src" / "mercury"
    binp = binary_path(cfg)
    script = str(Path(__file__).resolve().parent / "tools" / "update-mercury.sh")
    keep = f"{binp}-{have}" if have else None
    argvs = [["bash", script, "build", str(dest), f"v{new}", REPO],
             ["pkexec", "bash", script, "install", str(dest), binp, have or ""],
             check(binp, new)]
    return {"src": src, "dest": dest, "bin": binp, "keep_as": keep, "argvs": argvs}


def check(binp, ver):
    """The last step: the installed binary says the new version."""
    return ["bash", "-c", f'"$0" -V 2>&1 | grep -m1 "Mercury Version {ver}" || '
                          f'{{ echo "!! $0 does not say {ver}"; exit 1; }}', binp]


def old_binaries(cfg):
    """[(version, path)] of kept binaries (/usr/bin/mercury-1.9.25), newest first."""
    binp = Path(binary_path(cfg))
    out = []
    try:
        for p in binp.parent.glob(binp.name + "-*"):
            t = vt(p.name[len(binp.name) + 1:])
            if t and p.is_file() and os.access(p, os.X_OK):
                out.append((t, str(p)))
    except OSError:
        pass
    return [(vs(t), p) for t, p in sorted(out, reverse=True)]
