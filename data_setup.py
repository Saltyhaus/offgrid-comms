"""
DATA setup on start: when HF goes to Mercury, Reticulum (modem73) or OTHER APPS
(WS, JS8Call), put the radio in use on its saved DATA setup first.

  - only what differs is written (radio_profile.py, the same tool as Systems'
    DATA | VOICE buttons), each setting read back; a snapshot is kept for undo
  - no DATA setup saved for that radio: a caution (and, if the radio is sitting
    in a voice mode, that too) -- HF starts anyway
  - after applying, the mode is read back: still in a voice mode = a caution
  - a switch turns it off: cfg["radio_setup"]["auto_data"] (Radio settings panel
    and Systems › Radios and TNCs)

It runs on the worker thread that starts HF, after rigctld is up and before the
app keys the radio. It never hands the radio over (no shack-mode) and never
stops anything.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

SWITCH = "Set the radio up for what you're doing"
SWITCH_NOTE = ("DATA setup when Mercury, Reticulum or WS/JS8Call start, or for a data net; "
               "VOICE setup for a voice net. Only what differs; nothing if no setup is saved.")

HERE = Path(__file__).resolve().parent
PROFILE_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "radio-profile"
PROFILE_IDS = {1035: "ft991a", 2045: "kx3", 2050: "tx500"}   # hamlib model -> radio_profile radio
VOICE = {"ft991a": {"1", "2", "4"}, "kx3": {"1", "2"}, "tx500": {"1", "2"}, "tx500mp": {"1", "2"}}   # LSB, USB (and FM on the 991)
WHY = {"mercury": "Mercury", "reticulum": "Reticulum on HF", "apps": "other apps", "voice": "a voice net"}


def enabled(cfg):
    return bool((cfg.get("radio_setup") or {}).get("auto_data", True))


def set_enabled(cfg, on):
    cfg.setdefault("radio_setup", {})["auto_data"] = bool(on)


def profile_id(cfg, radio):
    import radio_profile
    return radio_profile.profile_id((cfg.get("radios") or {}).get(radio) or {})


def has_data(pid, home=None, which="data"):
    return bool(pid) and ((Path(home) if home else PROFILE_HOME) / pid / f"{which}.json").exists()


def is_voice(pid, mode):
    """True when the radio's mode (radio_profile's read_mode) is a voice mode, not data."""
    if not mode:
        return False
    return mode.split("/")[0] in VOICE.get(pid, set())


def parse_apply(out, code):
    """radio_profile's apply output -> (changed, failed, notes). changed None = couldn't tell."""
    notes = [l.lstrip("⚠ ").strip() for l in out.splitlines() if l.startswith("⚠")]
    if "nothing to change" in out:
        return 0, [], notes
    m = re.search(r"✓ (\d+) of (\d+) written", out)
    failed = [l.lstrip("✗ ").strip() for l in out.splitlines() if l.startswith("✗")]
    if m:
        return int(m.group(1)), failed, notes
    return None, failed or [out.strip()[-300:] or f"exit {code}"], notes


def read_mode(pid, port):
    import radio_profile
    spec = dict(radio_profile.RADIOS[pid], rigctld=f"127.0.0.1:{port}")
    try:
        with radio_profile.Rigctld(spec["rigctld"], timeout=spec.get("cat_timeout", 2.0)) as cat:
            return radio_profile.read_mode(cat, spec), spec
    except (OSError, radio_profile.CatError):
        return None, spec


def mode_text(pid, mode):
    import radio_profile
    return radio_profile.mode_name(radio_profile.RADIOS[pid], mode) if mode else "?"


def run(cfg, radio, why, timeout=None, runner=None):
    """Do it. Returns a result for the UI:
       {"kind": "off"|"unsupported"|"none"|"same"|"set"|"failed", "radio", "why", "changed", "failed",
        "notes", "mode" (text, after), "voice" (still in a voice mode)}"""
    which = "voice" if why == "voice" else "data"          # a voice net gets the VOICE setup
    res = {"radio": radio, "why": why, "which": which, "changed": 0, "failed": [], "notes": [], "mode": None,
           "voice": False}
    if not enabled(cfg):
        return dict(res, kind="off")
    pid = profile_id(cfg, radio)
    if not pid:
        return dict(res, kind="unsupported")
    port = cfg["radios"][radio]["rigctld_port"]
    if timeout is None:
        import radio_profile
        timeout = radio_profile.RADIOS[pid].get("apply_timeout", 90)     # the KX3 needs longer (Dec 30)
    if not has_data(pid, which=which):
        mode, _spec = read_mode(pid, port)
        return dict(res, kind="none", mode=mode_text(pid, mode) if mode else None, voice=is_voice(pid, mode))
    cmd = [sys.executable, str(HERE / "radio_profile.py"), pid, which, "-y", "--no-handover",
           "--rigctld", f"127.0.0.1:{port}"]
    try:
        r = (runner or subprocess.run)(cmd, capture_output=True, text=True, timeout=timeout,
                                       stdin=subprocess.DEVNULL)
        out, code = (r.stdout or "") + (r.stderr or ""), r.returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        out, code = str(e), 1
    changed, failed, notes = parse_apply(out, code)
    mode, _spec = read_mode(pid, port)
    res.update(changed=changed or 0, failed=failed, notes=notes, out=out,
               mode=mode_text(pid, mode) if mode else None, voice=is_voice(pid, mode))
    if changed is None or failed:
        res["kind"] = "failed"
    else:
        res["kind"] = "set" if changed else "same"
    return res


def message(res):
    """(level, text) for the UI: level "log" (quiet), "toast" or "caution"."""
    r, k = res["radio"], res["kind"]
    if k in ("off", "unsupported"):
        return "log", None
    if res.get("which") == "voice":                       # a voice net: wrong is "still in a data mode"
        data_mode = res["mode"] and not res["voice"]
        if k == "none":
            if data_mode:       # nothing to switch it with, and the mic may not go out in DATA
                return "caution", (f"The {r} is in {res['mode']}, not voice -- save a VOICE setup, "
                                   "or switch it on the radio")
            return "log", f"No VOICE setup saved for the {r}"
        if k == "failed":
            return "caution", f"The {r}'s VOICE setup didn't all go on"
        if data_mode:
            return "caution", f"The {r} is in {res['mode']}, not voice"
        if k == "same":
            return "log", f"{r} already on its VOICE setup"
        n = res["changed"]
        return "toast", f"{r} set for VOICE · {n} change{'s' if n != 1 else ''}"
    if k == "none":
        t = f"No DATA setup saved for the {r}"
        if res["voice"]:
            t += f" -- and it's in {res['mode']}, not DATA"
        return "caution", t
    tail = f" -- still in {res['mode']}, not DATA" if res["voice"] else ""
    if k == "failed":
        return "caution", f"The {r}'s DATA setup didn't all go on ({len(res['failed']) or '?'} not set){tail}"
    if res["voice"]:
        return "caution", f"The {r} is in {res['mode']}, not DATA"
    if k == "same":
        return "log", f"{r} already on its DATA setup"
    n = res["changed"]
    return "toast", f"{r} set for DATA · {n} change{'s' if n != 1 else ''}"
