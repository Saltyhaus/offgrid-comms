"""
What's plugged in, for radio profiles: serial ports (by stable name),
sound cards (by card name, not number), Hamlib's list of rigs, and a
quick CAT test. All of it is matched by NAME so a radio still works after
moving to another USB socket.
"""

import os
import re
import subprocess
from pathlib import Path

BY_ID = "/dev/serial/by-id"


def _run(cmd, timeout=6):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.SubprocessError) as e:
        return -1, str(e)


def friendly_port(path):
    """'/dev/serial/by-id/usb-Silicon_Labs_CP2102N_..._b022f2-if00-port0' -> 'Silicon Labs CP2102N … b022f2'."""
    n = os.path.basename(path)
    n = re.sub(r"^usb-", "", n)
    n = re.sub(r"-if\d+(-port\d+)?$", "", n)
    parts = n.split("_")
    if len(parts) > 1 and len(parts[-1]) > 8:
        parts[-1] = "…" + parts[-1][-6:]
    return " ".join(parts)


NOT_RADIOS = re.compile(r"gps|gnss|u-blox|ublox|sirf|garmin", re.I)


def serial_ports(by_id=BY_ID):
    """[(path, friendly name)] for every USB serial port plugged in now --
    GPS receivers left out, so nobody picks one as a radio."""
    d = Path(by_id)
    if not d.is_dir():
        return []
    return [(str(p), friendly_port(str(p))) for p in sorted(d.iterdir()) if not NOT_RADIOS.search(p.name)]


def parse_arecord(text):
    """`arecord -l` -> [("plughw:CARD=Device,DEV=0", "USB Audio Device")] (one per card/device)."""
    out = []
    for card_num, cid, cname, dev in re.findall(r"^card (\d+): (\S+) \[(.*?)\], device (\d+)", text, re.M):
        out.append((f"plughw:CARD={cid},DEV={dev}", cname.strip() or cid))
    return out


def sound_cards():
    return parse_arecord(_run(["arecord", "-l"])[1])


def parse_rig_list(text):
    """`rigctl -l` -> [(model number, "Mfg Model")]."""
    out = []
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\s+(\S.*?)\s{2,}(\S.*?)\s{2,}\S+\s{2,}\S+", line)
        if m and m.group(1) != "0":
            out.append((int(m.group(1)), f"{m.group(2).strip()} {m.group(3).strip()}"))
    return out


def rig_list():
    return parse_rig_list(_run(["rigctl", "-l"], timeout=10)[1])


def test_cat(radio, rigctld_running_port=None):
    """(ok, text): read the frequency, through the running rigctld if there
    is one for this radio, else straight from the serial port."""
    if rigctld_running_port:
        cmd = ["rigctl", "-m", "2", "-r", f"127.0.0.1:{rigctld_running_port}", "f"]
    else:
        dev = radio.get("device") or ""
        if not os.path.exists(dev):
            return False, "its serial port isn't plugged in"
        cmd = ["rigctl", "-m", str(radio.get("hamlib_model")), "-r", dev, "-s", str(radio.get("baud") or 38400)]
        cmd += serial_args(radio)
        cmd += ["f"]
    code, out = _run(cmd, timeout=8)
    m = re.search(r"^\s*(\d{6,})\s*$", out, re.M)
    if code == 0 and m:
        return True, f"{int(m.group(1)) / 1e6:.4f} MHz"
    last = (out.strip().splitlines() or ["no answer"])[-1]
    return False, last[:160]


# Rig control that's been proven on the air, by Hamlib model -- applied
# quietly when you pick that rig. No radio is ever made up: you add yours.
TUNING = {
    1035: {"baud": 38400,                       # Yaesu FT-991: its CP2105 CAT port needs hardware handshake
           "rigctld_extra_args": ["-C", "stop_bits=1,serial_handshake=Hardware"]},
    2045: {"baud": 38400},                      # Elecraft KX3
    2050: {"baud": 9600},                       # Lab599 TX-500: its CAT port is 9600 8N1 (manual, FW 1.2)
}


# Opening a serial port on Linux raises RTS and DTR; radio_iface holds them off where that matters
# (the TX-500's Digirig) and adds the radio's PTT method. Kept here for older callers.
from radio_iface import LINES_OFF  # noqa: E402,F401


def serial_args(rc):
    """The radio's rigctld/rigctl arguments for its interface: PTT method, lines at rest, serial settings."""
    import radio_iface
    return radio_iface.args(rc)


def tune(rc, model=None):
    """rc with the known tuning for its (new) model, unless it already has its own."""
    model = int(model if model is not None else rc.get("hamlib_model") or 0)
    rc["hamlib_model"] = model
    t = TUNING.get(model) or {}
    if "baud" in t and not rc.get("device"):    # not set up yet: start at the speed that works
        rc["baud"] = t["baud"]
    if t.get("rigctld_extra_args") and not rc.get("rigctld_extra_args"):
        rc["rigctld_extra_args"] = list(t["rigctld_extra_args"])
    return rc


def for_model(model, port=4532):
    return tune(new_radio(port=port), model)


def short_name(title):
    """'Yaesu FT-991' -> 'FT-991' (a radio's default name)."""
    parts = (title or "").split(None, 1)
    return parts[1] if len(parts) == 2 else (title or "HF radio")


def unset_radios(radios):
    """Names of radios that were never set up (the CHANGE_ME placeholders older
    versions shipped) -- they go."""
    return [n for n, r in (radios or {}).items() if "CHANGE_ME" in str(r.get("device") or "")]


def new_radio(model=0, port=4532):
    return {"hamlib_model": int(model), "device": "", "baud": 38400, "rigctld_port": int(port),
            "audio_device": None, "mercury_audio": None, "rigctld_extra_args": []}


def free_port(radios, start=4532):
    used = {int(r.get("rigctld_port") or 0) for r in radios.values()}
    p = start
    while p in used:
        p += 2
    return p
