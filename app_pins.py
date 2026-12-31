"""The versions of Pat, WS, JS8Call and GridTracker that OffGrid installs.

Pinned to what the stations run (the MSI, Dec 29 2026), so every station
matches; a new pin here is how they all move forward (Update…). sha256 is the
file's fingerprint, taken from the copy the MSI runs; None = not known, and the
installer checks the version once it's in instead.

Install… downloads `url`; Install from a file… takes the same file from a USB
stick (no internet in the field) and checks it the same way.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

PINS = {
    "pat": {
        "name": "Pat", "version": "1.0.1", "kind": "deb",
        "file": "pat_1.0.1_linux_amd64.deb",
        "url": "https://github.com/la5nta/pat/releases/download/v1.0.1/pat_1.0.1_linux_amd64.deb",
        "sha256": None,                    # the MSI's .deb wasn't kept; `pat version` is checked instead
    },
    "wsjtx": {                             # WS (formerly WSJT-X Improved, DG2YCB): the package is "ws"
        "name": "WS", "version": "3.2.1", "kind": "deb", "package": "ws",
        "file": "ws_3.2.1_261010_amd64.deb",
        "url": "https://downloads.sourceforge.net/project/wsjt-x-improved/WS_v3.2.1/Linux/ws_3.2.1_261010_amd64.deb",
        "sha256": "ba71b13e3ac7559c4e806bc642fd41161d894a6db90f2dd7b7030e6b994dfd6d",
    },
    "js8call": {
        "name": "JS8Call", "version": "3.0.3", "kind": "appimage",
        "file": "JS8Call-v3.0.3-x86_64.AppImage",
        "url": "https://github.com/JS8Call-improved/JS8Call-improved/releases/download/v3.0.3/"
               "JS8Call-v3.0.3-x86_64.AppImage",
        "sha256": "3f89bd821f281c59a9384c08a3ad783ea3b9ac6abf319ce6c0d881c2ecc6e6cd",
    },
    "gridtracker": {                       # Dec 30: GridTracker's own .deb (the AppImage's address 404'd)
        "name": "GridTracker", "version": "2.261224.1", "kind": "deb", "package_glob": "gridtracker*",
        "file": "GridTracker2-2.261224.1-amd64.deb",
        "url": "https://download2.gridtracker.org/GridTracker2-2.261224.1-amd64.deb",
        "sha256": "9917b04c0b5f244c062b2f0d73635fb03a4222c0350862a29d037797d74521ba",  # taken Dec 30 on the tablet
        "replaces": "GridTracker2",        # the AppImage it takes over from (moved to ~/Applications/old)
    },
}

APPS_DIR = Path("~/Applications")
_NUM = re.compile(r"\d+(?:\.\d+)+")


def vt(v):
    """'v3.0.3' / '3.2.1' / '2.261117.7' -> (3, 0, 3); None when there's no version."""
    m = _NUM.search(v or "")
    return tuple(int(x) for x in m.group(0).split(".")) if m else None


def installed_version(key, cfg=None, run=subprocess.run):
    """The version on this computer, or None (not installed, or it couldn't tell)."""
    pin = PINS[key]
    try:
        if key == "pat":
            p = shutil.which(((cfg or {}).get("pat") or {}).get("binary") or "pat")
            if not p:
                return None
            r = run([p, "version"], capture_output=True, text=True, timeout=6)
            m = _NUM.search(r.stdout or "")
            return m.group(0) if m else None
        if pin["kind"] == "deb":
            r = run(["dpkg-query", "-W", "-f=${db:Status-Abbrev} ${Version}\n",
                     pin.get("package") or pin["package_glob"]], capture_output=True, text=True, timeout=6)
            for line in (r.stdout or "").splitlines() if r.returncode == 0 else []:
                st, _, v = line.partition(" ")
                if st.startswith("ii") and v.strip():
                    return v.strip()
            if not pin.get("replaces"):
                return None
            # not the .deb (yet): an AppImage of it, the way the MSI had it
        import other_apps
        p = other_apps.find(key, cfg)
        if not p:
            return None
        m = _NUM.search(Path(p).name)
        return m.group(0) if m else "?"
    except (OSError, subprocess.SubprocessError):
        return None


def state(key, cfg=None, run=subprocess.run):
    """('missing' | 'older' | 'current' | 'newer', installed version)."""
    have = installed_version(key, cfg, run=run)
    if not have:
        return "missing", None
    a, b = vt(have), vt(PINS[key]["version"])
    if a is None or b is None:
        return "current", have           # can't compare (a hand-built copy): leave it alone
    return ("older" if a < b else "newer" if a > b else "current"), have


def install_cmd(key, here, source=None):
    """The command that installs `key` -- from its download, or from `source` (a file)."""
    pin = PINS[key]
    src = source or pin["url"]
    sha = pin["sha256"] or "-"
    if source and Path(source).name != pin["file"]:
        sha = "-"                         # another version, from a file: installed, but not fingerprint-checked
    return ["bash", str(Path(here) / "tools" / "install-app.sh"), pin["kind"], key, src, sha, pin["file"],
            pin.get("version", ""), pin.get("replaces", "")]


def apps_dir():
    return Path(os.path.expanduser(str(APPS_DIR)))
