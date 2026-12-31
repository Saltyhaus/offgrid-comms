"""
The programs OffGrid works with (not apt packages -- deps.py has those):
what each is for, which feature needs it, whether it's here (and which
version), and how to get it. Two can be installed from the window:
mercury-connector (built from source) and Reticulum + MeshChatX (into
~/reticulum-venv). The rest get their download link.

A program whose feature is off isn't needed and isn't nagged about.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import features
import mercury_check
import other_apps

HERE = Path(__file__).resolve().parent


def _ver(cmd, pat=r"(\d+\.\d+(?:\.\d+)*)", timeout=6):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(pat, (r.stdout or "") + (r.stderr or ""))
    return m.group(1) if m else None


def _mercury(cfg):
    mc = cfg["mercury"]
    path = shutil.which(mc.get("binary") or "mercury") or os.path.expanduser(mc.get("binary") or "")
    st, v = mercury_check.binary_version(path)
    if st == "missing":
        return False, ""
    if st == "old":
        return True, f"{path} -- an old version (HF mail needs 1.9.20 or newer)"
    return True, f"{v} · {path}"


def _connector(cfg):
    p = os.path.expanduser(cfg["mercury"].get("connector_binary") or "")
    if not (p and os.path.isfile(p) and os.access(p, os.X_OK)):
        return False, ""
    d = Path(p).parent
    rev = _ver(["git", "-C", str(d), "log", "-1", "--format=%h %cs"], pat=r"(\w+ [\d-]+)")
    branch = _ver(["git", "-C", str(d), "rev-parse", "--abbrev-ref", "HEAD"], pat=r"(\S+)")
    return True, " · ".join(x for x in (f"{branch} {rev}" if rev else "", p) if x)


def _venv(cfg, name):
    p = Path(os.path.expanduser(cfg.get("venv_bin") or "~/reticulum-venv/bin")) / name
    return p if p.is_file() and os.access(p, os.X_OK) else None


def _rnsd(cfg):
    p = _venv(cfg, "rnsd")
    if not p:
        return False, ""
    v = _ver([str(p.parent / "python"), "-c", "import RNS; print(RNS.__version__)"])
    return True, f"{v + ' · ' if v else ''}{p}"


def _meshchatx(cfg):
    p = _venv(cfg, "meshchatx")
    if not p:
        return False, ""
    v = _ver([str(p.parent / "pip"), "show", "reticulum-meshchatx"], pat=r"Version:\s*(\S+)")
    return True, f"{v + ' · ' if v else ''}{p}"


def _pat(cfg):
    p = shutil.which((cfg.get("pat") or {}).get("binary") or "pat")
    if not p:
        return False, ""
    v = _ver([p, "version"])
    return True, f"{v + ' · ' if v else ''}{p}"


def _app(key):
    def check(cfg):
        p = other_apps.find(key, cfg)
        return (True, p) if p else (False, "")
    return check


def _rigctl(cfg):
    p = shutil.which("rigctl")
    if not p:
        return False, ""
    v = _ver([p, "--version"])
    return True, f"Hamlib {v + ' · ' if v else ''}{p}"


# id, name, what it's for, feature (None = always), check, install (None = link only), how / link
PROGRAMS = [
    ("mercury", "Mercury", "the HF modem: HF mail, direct calls, home", None, _mercury, "mercury",
     "Install… builds it from https://github.com/Rhizomatica/mercury and installs it to /usr/bin "
     "(needs the build tools) -- the same version family as home"),
    ("connector", "mercury-connector", "moves HF mail in and out of Mercury", None, _connector, "connector",
     "Install… builds it from source into ~/mercury-connector (needs git and the build tools)"),
    ("rigctl", "Rig control (Hamlib)", "Test CAT, the frequency, PTT", None, _rigctl, "apt:hamlib",
     "the libhamlib-utils package (Install missing packages)"),
    ("pat", "Pat", "Winlink email over this station's radio (optional)", None, _pat, "app:pat",
     "Install… downloads Pat's .deb from https://github.com/la5nta/pat/releases (or Install from a file…)"),
    ("rnsd", "Reticulum", "the mesh over the TNC, internet or HF", "mesh", _rnsd, "reticulum",
     "Install… puts Reticulum and MeshChatX in ~/reticulum-venv"),
    ("meshchatx", "MeshChatX", "chat on the mesh (opens in the browser)", "mesh", _meshchatx, "reticulum",
     "Install… puts Reticulum and MeshChatX in ~/reticulum-venv (pip: reticulum-meshchatx)"),
    ("wsjtx", "WS (WSJT-X)", "FT8 and friends, borrowing the radio", "other_apps", _app("wsjtx"), "app:wsjtx",
     "Install… downloads WS's .deb from https://sourceforge.net/projects/wsjt-x-improved (or Install from a file…)"),
    ("js8call", "JS8Call", "keyboard chat, borrowing the radio", "other_apps", _app("js8call"), "app:js8call",
     "Install… downloads the JS8Call 3 AppImage into ~/Applications (or Install from a file…)"),
    ("gridtracker", "GridTracker", "the map that goes with WS / JS8Call", "other_apps", _app("gridtracker"),
     "app:gridtracker",
     "Install… downloads GridTracker 2's .deb from https://gridtracker.org (or Install from a file…)"),
]


OPTIONAL = {"pat"}                # nice to have, never a warning


def check_all(cfg):
    """[{id, name, why, needed, here, detail, install, how}] -- needed is False
    when the feature that uses it is off."""
    out = []
    for pid, name, why, feat, check, inst, how in PROGRAMS:
        try:
            here, detail = check(cfg)
        except Exception as e:                     # a check must never break the list
            here, detail = False, f"couldn't check: {e}"
        row = {"id": pid, "name": name, "why": why, "needed": feat is None or features.on(cfg, feat),
               "feature": feat, "here": bool(here), "detail": detail, "install": inst, "how": how,
               "optional": pid in OPTIONAL}
        if inst == "apt:hamlib":                   # Dec 30: Ubuntu's Hamlib -- apt keeps rigctld and Mercury matched
            st, have, cand = apt_state(APT["hamlib"][0])
            if here and not str(shutil.which("rigctl") or "").startswith("/usr/bin/"):
                st = "current"                     # a build from source (/usr/local): OffGrid leaves it alone
                row["detail"] = (detail or "") + " · built from source -- not updated here"
            row.update(pin=cand, state=st, have=have)
        if inst and inst.startswith("app:"):       # Dec 29: pinned versions -- Install… / Update… / from a file
            import app_pins
            key = inst[4:]
            try:
                st, have = app_pins.state(key, cfg)
            except Exception:                      # noqa: BLE001 -- the list still shows
                st, have = ("current" if here else "missing"), None
            if here and st == "missing":
                st = "current"                     # found, but its version couldn't be read: leave it be
            row.update(pin=app_pins.PINS[key]["version"], state=st, have=have)
        out.append(row)
    return out


# ------------------------------------------------------------ installers

APT = {"hamlib": ["libhamlib-utils"]}       # what "apt:<name>" installs (and upgrades)


def apt_state(pkg, run=subprocess.run):
    """('missing' | 'older' | 'current', installed, candidate) from apt-cache policy."""
    try:
        txt = run(["apt-cache", "policy", pkg], capture_output=True, text=True, timeout=10).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return "current", None, None
    m_i = re.search(r"Installed:\s*(\S+)", txt)
    m_c = re.search(r"Candidate:\s*(\S+)", txt)
    have = m_i.group(1) if m_i and m_i.group(1) != "(none)" else None
    cand = m_c.group(1) if m_c and m_c.group(1) != "(none)" else None
    if not have:
        return "missing", None, cand
    if cand and cand != have:
        r = run(["dpkg", "--compare-versions", cand, "gt", have], capture_output=True, timeout=10)
        if r.returncode == 0:
            return "older", have, cand
    return "current", have, cand

def install_cmd(kind, cfg):
    """The command for Install… (run with its output shown)."""
    if kind == "connector":
        mc = cfg["mercury"]
        dest = str(Path(os.path.expanduser(mc.get("connector_binary") or "~/mercury-connector/x")).parent)
        return ["bash", str(HERE / "tools" / "install-connector.sh"), dest,
                mc.get("connector_repo") or "https://github.com/Saltyhaus/mercury-connector-fork.git",
                mc.get("connector_branch") or "multi-peer"]
    if kind.startswith("apt:"):
        return ["pkexec", "apt-get", "install", "-y", *APT[kind[4:]]]
    if kind.startswith("app:"):
        import app_pins
        return app_pins.install_cmd(kind[4:], HERE)
    if kind == "mercury":
        raise ValueError("Mercury: mercury_update.plan() gives its steps")
    if kind == "reticulum":
        venv = str(Path(os.path.expanduser(cfg.get("venv_bin") or "~/reticulum-venv/bin")).parent)
        return ["bash", str(HERE / "tools" / "install-reticulum.sh"), venv]
    raise ValueError(kind)


def install_needs(kind):
    """apt packages an installer needs first."""
    import mercury_update
    if kind.startswith("app:"):
        return ["curl"]
    if kind.startswith("apt:"):
        return []
    return {"mercury": mercury_update.NEEDS,
            "connector": ["git", "build-essential", "libhamlib-dev", "uthash-dev"],
            "reticulum": ["python3-venv", "python3-pip"]}[kind]
