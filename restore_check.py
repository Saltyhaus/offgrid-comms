"""
What a station backup can't carry, checked on this computer: Bluetooth
pairings, serial ports and sound cards, installed programs, a TNC's system
rule (only the old rfcomm-bind way), and Reticulum still pointing at
/dev/rfcommN. Shown once after a restore (the restore leaves a note,
restored.json) and any time from Systems > Station > Check this computer.

items(cfg) -> [{title, ok, detail, fix}] with fix one of "tncs", "radios",
"programs", "reticulum" or None.
"""

import json
import os
import re
import time
from pathlib import Path

import config as cp

NOTE = Path(cp.CONFIG_DIR) / "restored.json"


def mark(root=None, call=""):
    """Left by the restore helper; read (and removed) on the next start."""
    p = Path(root or cp.CONFIG_DIR) / "restored.json"
    try:
        p.write_text(json.dumps({"at": int(time.time()), "call": call}))
    except OSError:
        pass


def take_note(path=None):
    """The restore note, once: removed as it's read."""
    p = Path(path or NOTE)
    try:
        note = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    try:
        p.unlink()
    except OSError:
        pass
    return note


def _card(alsa):
    """'plughw:CARD=CODEC,DEV=0' -> 'CODEC' (or None)."""
    m = re.search(r"CARD=([^,]+)", alsa or "")
    return m.group(1) if m else None


def items(cfg, asound="/proc/asound", device_info=None, programs_check=None):
    import tnc
    device_info = device_info or tnc.device_info
    out = []
    for name, p in tnc.profiles(cfg).items():
        if tnc.is_placeholder(p):
            continue
        k = p.get("kind")
        if k in ("rfcomm", "ble") and p.get("mac"):
            try:
                info = device_info(p["mac"])
            except Exception:
                info = {"paired": False}
            if k == "rfcomm" and not info.get("paired"):
                out.append({"title": f"TNC {name}", "ok": False, "fix": "tncs",
                            "detail": f"not paired with this computer ({p['mac']}) -- turn it on (off any other "
                                      "computer or phone), then TNCs > Set up… or Pair"})
                continue
            if tnc.needs_rule(p) and not tnc.sudoers_ok(p):
                out.append({"title": f"TNC {name}", "ok": False, "fix": "tncs",
                            "detail": "needs its system rule (TNCs > Set up…)"})
                continue
            out.append({"title": f"TNC {name}", "ok": True, "fix": None,
                        "detail": "paired" if k == "rfcomm" else "known to this computer's Bluetooth"})
        elif k == "serial":
            here = bool(p.get("path")) and os.path.exists(p["path"])
            out.append({"title": f"TNC {name}", "ok": here, "fix": None if here else "tncs",
                        "detail": p["path"] if here else f"{p.get('path') or 'no port set'} isn't here -- plug it in"})
    for name, rc in (cfg.get("radios") or {}).items():
        dev = rc.get("device") or ""
        if not dev:
            out.append({"title": name, "ok": False, "fix": "radios", "detail": "no serial port picked"})
        elif not os.path.exists(dev):
            # Dec 30: only one radio is plugged in at a time -- the others aren't something to do
            out.append({"title": name, "ok": None, "fix": "radios",
                        "detail": "not plugged in now -- fine unless it's the one you're using (then check its "
                                  "cable, or its port on this computer)"})
        else:
            card = _card(rc.get("mercury_audio"))
            if card and not os.path.exists(os.path.join(asound, card)):
                out.append({"title": name, "ok": False, "fix": "radios",
                            "detail": f"sound card {card} isn't here -- plug it in or pick it in Radio profiles"})
            else:
                out.append({"title": name, "ok": True, "fix": None, "detail": "port and sound card here"})
    if tnc.DIRECT and tnc.reticulum_rfcomm_ports():
        out.append({"title": "Reticulum", "ok": False, "fix": "reticulum",
                    "detail": "still points at " + ", ".join(sorted(set(tnc.reticulum_rfcomm_ports())))
                              + " -- TNCs > Fix"})
    try:                                           # Dec 30: serial ports need dialout -- a backup can't carry it
        import grp
        mine = {grp.getgrgid(g).gr_name for g in os.getgroups()}
        out.append({"title": "Serial ports (dialout)", "ok": "dialout" in mine, "fix": None,
                    "detail": ("this user may open radio CAT cables and TNCs" if "dialout" in mine else
                               "this user can't open radio CAT cables yet: sudo usermod -aG dialout $USER, "
                               "then log out and back in")})
    except Exception:                              # noqa: BLE001
        pass
    try:                                           # Dec 30: the station key home trusts
        import fsp, key_check, keys
        if keys.have_key():
            kc = key_check.check(cfg["mercury"].get("mycall"), keys.station_pub(create=False), fsp.load_all())
            out.append({"title": "Station key", "ok": not kc, "fix": None,
                        "detail": (f"isn't the one in {kc['plan']} -- home won't trust it. Restore the newer "
                                   "backup, or send home this key and import a new kit" if kc
                                   else "the one home's plan has (or no plan lists this station)")})
    except Exception:                              # noqa: BLE001
        pass
    try:
        import programs
        res = (programs_check or programs.check_all)(cfg)
        missing = [r["name"] for r in res if r["needed"] and not r["here"] and not r.get("optional")]
    except Exception:
        missing = []
    out.append({"title": "Programs", "ok": not missing, "fix": "programs" if missing else None,
                "detail": ("not installed: " + ", ".join(missing)) if missing else "everything needed is installed"})
    return out
