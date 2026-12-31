"""
Back up this station, restore it, or reset it.

A backup is everything that makes this computer *this* station: its
settings (ports, sound cards, Bluetooth addresses too), the station key,
trusted keys, every security plan and its level, comm plans and PACE,
outside-mail secret, radio profiles. Not messages (by choice, Nov 2026):
conversations, notices, received shares, the APRS store and the HF spool
stay out, so a backup is small and only about identity and setup.

    offgrid-station-backup/1   (<CALL>-<date>.ogbackup)
    {"format": "offgrid-station-backup/1", "call": "AG7JC-3", "made": 1795..., "host": "Offgrid",
     "sealed": <keys.seal(...)>}            -- always locked with a passphrase

Inside the seal: {"files": {"config.json": "<base64>", "keys/station.key": ...}}
(paths relative to ~/.config/offgrid-comms).

It carries the private key: whoever restores it IS this station. USB or
disk only -- never over the air, never shared like a settings file.

Restoring and resetting happen after OffGrid has closed (so nothing it
writes on the way out undoes them): the app stages the work, quits, and
this file runs as a helper, then starts OffGrid again:

    python3 station_backup.py --apply <stage-dir>
"""

import base64
import json
import os
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path

import config as cp
import keys

FORMAT = "offgrid-station-backup/1"
EXT = ".ogbackup"
MAX_FILE = 5 * 1024 * 1024
# kept out of a backup: messages and things that are only about this run
SKIP_DIRS = {"notices", "received", "mercury", "backups"}
SKIP_PREFIX = ("before-restore-", "before-reset-")
SKIP_SUFFIX = (".lock", ".log", ".tmp", ".bak", ".pid")
SKIP_FILES = {"restored.json"}                    # a one-time note, not a setting
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "offgrid-comms"
PROFILE_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "radio-profile"
# radio_profile's own settings: <radio>.ini (its rigctld / sound card) and <radio>-labels.txt
PROFILE_CONF_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "radio-profile"
KEEP_IN_SKIPPED = {"mercury/mercury.ini"}         # Mercury's audio levels / TX gain
NO_DB = (".db", ".sqlite", ".sqlite3", "-wal", "-shm", ".mbtiles", ".lock")

# outside OffGrid's own folder: (what, folder under home, [files or folder/ to take whole])
# identity and settings only -- never the message databases
HOME_EXTRAS = [
    ("radio DATA/VOICE setups", ".local/share/radio-profile", ["/"]),
    ("radio DATA/VOICE setups", ".config/radio-profile", ["/"]),
    ("Pat's settings (Winlink password)", ".config/pat", ["config.json"]),
    ("Reticulum identity and config", ".reticulum",
     ["config", "interfaces/", "storage/transport_identity", "storage/identities/", "storage/known_destinations"]),
    ("MeshChatX identity (your mesh address)", ".local/share/meshchatx", ["identity", "identities/"]),
    # Dec 29: the other HF apps OffGrid starts -- call, grid, sound cards, CAT. Their settings only.
    ("JS8Call's settings", ".config", ["JS8Call.ini"]),
    ("WSJT-X's settings", ".config", ["WSJT-X.ini", "WS.ini"]),
]


class Bad(ValueError):
    pass


def _root(root=None):
    return Path(root or cp.CONFIG_DIR)


def files_to_keep(root=None):
    """[(relative path, Path)] of what a backup carries."""
    root = _root(root)
    out = []
    if not root.is_dir():
        return out
    for dp, dns, fns in os.walk(root):
        rel = Path(dp).relative_to(root)
        dns[:] = [d for d in dns if not (rel == Path(".") and (d in SKIP_DIRS or d.startswith(SKIP_PREFIX)))]
        for fn in fns:
            if fn.endswith(SKIP_SUFFIX) or (rel == Path(".") and fn in SKIP_FILES):
                continue
            p = Path(dp) / fn
            try:
                if p.is_symlink() or p.stat().st_size > MAX_FILE:
                    continue
            except OSError:
                continue
            out.append((str((rel / fn).as_posix()).lstrip("./") or fn, p))
    for keep in KEEP_IN_SKIPPED:
        p = root / keep
        if p.is_file() and not p.is_symlink():
            out.append((keep, p))
    return sorted(out)


def home_files(home=None, extras=None):
    """[(what, "~/<path>", Path)] outside OffGrid's folder: Pat, Reticulum,
    MeshChatX -- identity and config, never message databases."""
    home = Path(home or Path.home())
    out = []
    for what, base, items in (extras or HOME_EXTRAS):
        b = home / base
        for it in items:
            p = b / it.rstrip("/")
            cand = [x for x in p.rglob("*") if x.is_file()] if it.endswith("/") and p.is_dir() else \
                ([p] if p.is_file() else [])
            for x in cand:
                try:
                    if x.is_symlink() or x.name.endswith(NO_DB) or x.stat().st_size > MAX_FILE:
                        continue
                except OSError:
                    continue
                out.append((what, "~/" + x.relative_to(home).as_posix(), x))
    return sorted(out, key=lambda t: t[1])


def mercury_ini_elsewhere(root=None, home=None):
    """The mercury.ini Mercury really reads, when it isn't the one in OffGrid's
    working folder (which files_to_keep already carries): ~/.config/mercury,
    a -C file, or /etc. None when the working folder has one or there's none.
    Dec 29: a station whose levels lived in ~/.config/mercury lost them on restore."""
    root = _root(root)
    try:
        cfg = json.loads((root / "config.json").read_text())
    except (OSError, ValueError):
        return None
    mc = cfg.get("mercury") if isinstance(cfg, dict) else None
    mc = mc if isinstance(mc, dict) else {}
    import mercury_check
    workdir = Path(mc.get("workdir") or root / "mercury").expanduser()
    for p in mercury_check.ini_files(workdir, home=str(home) if home else None,
                                     extra_args=mc.get("extra_args")):
        p = Path(p)
        if p.is_file() and not p.is_symlink():
            return None if p == workdir / "mercury.ini" else p
    return None


def describe(root=None):
    """Plain words for what goes in: for the dialog."""
    have = {r.split("/")[0] for r, _p in files_to_keep(root)}
    words = []
    for key, text in (("config.json", "settings (ports, sound cards and Bluetooth addresses too)"),
                      ("keys", "the station key and trusted keys"),
                      ("fsp", "security plans"), ("fsp_state.json", "each plan's level"),
                      ("plans", "comm plans"), ("pace.json", "PACE"), ("outside.json", "the outside-mail secret")):
        if key in have:
            words.append(text)
    if "mercury" in have or mercury_ini_elsewhere(root):
        words.append("Mercury's audio levels and TX gain (mercury.ini)")
    words += list(dict.fromkeys(w for w, _r, _p in home_files()))
    return words


def build(call, passphrase, root=None, now=None, home=None, extras=None):
    files = {}
    for rel, p in files_to_keep(root):
        try:
            files[rel] = base64.b64encode(p.read_bytes()).decode()
        except OSError:
            continue
    other = mercury_ini_elsewhere(root, home)
    if other and "mercury/mercury.ini" not in files:     # restored into the working folder, read first
        try:
            files["mercury/mercury.ini"] = base64.b64encode(other.read_bytes()).decode()
        except OSError:
            pass
    for _w, rel, p in home_files(home, extras):
        try:
            files[rel] = base64.b64encode(p.read_bytes()).decode()
        except OSError:
            continue
    if "config.json" not in files:
        raise Bad("there are no settings to back up yet")
    inner = json.dumps({"files": files}).encode()
    return {"format": FORMAT, "call": str(call or "").upper(), "made": int(now or time.time()),
            "host": socket.gethostname()[:40], "sealed": keys.seal(inner, passphrase)}


def file_name(b):
    return f"{b['call'] or 'station'}-{time.strftime('%Y-%m-%d', time.localtime(b['made']))}{EXT}"


def write(b, path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(b, f, indent=1)


def read(path):
    try:
        b = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        raise Bad("not a station backup")
    if not isinstance(b, dict) or b.get("format") != FORMAT or not keys.is_sealed(b.get("sealed")):
        raise Bad("not an OffGrid station backup")
    return b


def open_backup(b, passphrase):
    """{relative path: bytes}. Raises keys.KeyError_ (wrong passphrase) / Bad."""
    inner = json.loads(keys.unseal(b["sealed"], passphrase))
    files = {}
    for rel, data in (inner.get("files") or {}).items():
        rp = Path(rel[2:] if rel.startswith("~/") else rel)
        if rp.is_absolute() or ".." in rp.parts or not rel or rel in ("~/", "~"):
            raise Bad(f"refusing an odd path in the backup: {rel!r}")
        files[rel] = base64.b64decode(data)
    if "config.json" not in files:
        raise Bad("the backup has no settings in it")
    return files


# ------------------------------------------------------------ staged work (runs after OffGrid closes)

def stage(action, files=None):
    """Put the work in a folder for the helper. action: restore / reset / erase."""
    d = Path(tempfile.mkdtemp(prefix="offgrid-stage-"))
    os.chmod(d, 0o700)
    (d / "action").write_text(action)
    for rel, data in (files or {}).items():
        p = d / "files" / (("~/" + rel[2:]) if rel.startswith("~/") else rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    return d


def _move_aside(root, label, now):
    """Everything in root moves to root/<label>-<time>/ (nothing is lost)."""
    aside = root / f"{label}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}"
    aside.mkdir(parents=True, exist_ok=True)
    for p in list(root.iterdir()):
        if p.name.startswith(SKIP_PREFIX):
            continue
        shutil.move(str(p), str(aside / p.name))
    return aside


def apply(stage_dir, root=None, data_dir=None, spool_dirs=(), now=None, home=None, profile_dir=None,
          profile_conf_dir=None):
    """Do the staged work. Returns a line for the log."""
    sd, root = Path(stage_dir), _root(root)
    home = Path(home or Path.home())
    now = now or time.time()
    action = (sd / "action").read_text().strip()
    root.mkdir(parents=True, exist_ok=True)
    if action == "restore":
        aside = _move_aside(root, "before-restore", now)
        src = sd / "files"
        for p in src.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(src)
            if rel.parts[0] == "~":                         # Pat / Reticulum / MeshChatX, under home
                dst = home.joinpath(*rel.parts[1:])
                if dst.exists():                            # keep what was there
                    keep = aside / "home" / Path(*rel.parts[1:])
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, keep)
                mode = 0o600
            else:
                dst = root / rel
                mode = 0o600 if rel.parts[0] == "keys" else 0o644      # keys/ and below (keys/mercury/)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            os.chmod(dst, mode)
        try:                                             # OffGrid checks what a backup can't carry, next start
            (root / "restored.json").write_text(json.dumps({"at": int(now)}))
        except OSError:
            pass
        msg = f"restored from a backup; what was here is in {aside.name}"
    elif action == "reset":
        # start fresh, keep who you are: everything moves to before-reset-<time>/ except the keys
        aside = root / f"before-reset-{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}"
        aside.mkdir(parents=True, exist_ok=True)
        for p in list(root.iterdir()):
            if p.name == "keys" or p.name.startswith(SKIP_PREFIX):
                continue
            shutil.move(str(p), str(aside / p.name))
        for d, name in ((Path(data_dir or DATA_DIR), "data"), (Path(profile_dir or PROFILE_DIR), "radio-profile"),
                        (Path(profile_conf_dir or PROFILE_CONF_DIR), "radio-profile-config")):
            if d.is_dir():
                shutil.move(str(d), str(aside / name))
        for sp in spool_dirs:                            # the HF mail folders: their messages, not the folders
            sp = Path(sp)
            if sp.is_dir() and len(sp.parts) > 3:
                keep = aside / "spool" / sp.name
                keep.mkdir(parents=True, exist_ok=True)
                for f in list(sp.iterdir()):
                    shutil.move(str(f), str(keep / f.name))
        msg = (f"station reset -- settings, plans, comm plans, messages, APRS, signal history and radio setups "
               f"moved to {aside.name}; the station key and trusted keys kept")
    elif action == "erase":
        for d in [root, Path(data_dir or DATA_DIR), Path(profile_dir or PROFILE_DIR),
                  Path(profile_conf_dir or PROFILE_CONF_DIR), *[Path(x) for x in spool_dirs]]:
            if d.is_dir() and d != Path.home() and len(d.parts) > 3:
                shutil.rmtree(d, ignore_errors=True)
        root.mkdir(parents=True, exist_ok=True)
        msg = "station erased (settings, keys, plans, messages, radio setups)"
    else:
        raise Bad(f"unknown action {action!r}")
    shutil.rmtree(sd, ignore_errors=True)
    return msg


if __name__ == "__main__" and len(sys.argv) >= 3 and sys.argv[1] == "--apply":
    sd = Path(sys.argv[2])
    spools = []
    try:
        c = json.loads((cp.CONFIG_PATH).read_text())
        spools = [c["mercury"][k] for k in ("outgoing_dir", "incoming_dir", "sent_dir") if c["mercury"].get(k)]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    line = apply(sd, spool_dirs=spools)
    try:
        with open(Path(tempfile.gettempdir()) / "offgrid-station-backup.log", "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except OSError:
        pass
    print(line)
