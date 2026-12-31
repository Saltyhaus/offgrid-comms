"""
Check a radio before (or while) HF runs, in one place: is its CAT port here
and answering, which frequency and mode is it on, is its sound card here and
passing audio both ways, is Mercury using that card, and is the computer in
power-saver mode. Each was a silent failure on Dec 2 2026: a USB card turned
down to 0%, the 991 using the KX3's card that had left with the KX3, and a
tablet held back in power-saver.

    rows = items(cfg, "KX3", rigctld_up=False, mercury_cmd=None)
    # [{"what", "ok": True/False/None, "detail"}]   None = for your information
"""

import os
import shutil
import subprocess

import radio_devices
import tx500
import tx_audio


def _rigctl_args(rc, rigctld_up):
    if rigctld_up:
        return ["rigctl", "-m", "2", "-r", f"127.0.0.1:{rc.get('rigctld_port', 4532)}"]
    args = ["rigctl", "-m", str(rc.get("hamlib_model")), "-r", rc.get("device") or "",
            "-s", str(rc.get("baud") or 38400)]
    # the radio's own settings (-C key=value pairs, both halves) and RTS/DTR held off where it matters
    return args + radio_devices.serial_args(rc)


def read_rig(rc, rigctld_up, run=subprocess.run):
    """(freq_hz, mode) or raises OSError with why."""
    if not shutil.which("rigctl"):
        raise OSError("rigctl isn't installed (libhamlib-utils)")
    try:
        r = run(_rigctl_args(rc, rigctld_up) + ["f", "m"], capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        raise OSError("no answer in 10 s")
    lines = [l.strip() for l in (r.stdout or "").splitlines() if l.strip()]
    if r.returncode != 0 or len(lines) < 2 or not lines[0].isdigit():
        msg = (r.stderr or r.stdout or "").strip().splitlines()
        raise OSError(msg[-1] if msg else f"rigctl exit {r.returncode}")
    return int(lines[0]), lines[1]


def data_mode(mode):
    """Is this one of the radio's data modes (what Mercury wants)?"""
    m = (mode or "").upper()
    return m.startswith("PKT") or m in ("DIG", "DATA", "USB-D", "LSB-D")


def items(cfg, radio, rigctld_up=False, mercury_cmd=None, run=subprocess.run, state=None, profile=None,
          mp_read=None):
    rc = (cfg.get("radios") or {}).get(radio) or {}
    out = []
    dev = rc.get("device") or ""
    port_ok = bool(dev) and os.path.exists(dev)
    out.append({"what": "CAT port", "ok": port_ok,
                "detail": dev if port_ok else f"{dev or 'none set'} isn't here -- plug the radio in, or pick its "
                                               "port in Radio profiles"})
    if port_ok or rigctld_up:
        try:
            hz, mode = read_rig(rc, rigctld_up, run=run)
            dm = data_mode(mode)
            out.append({"what": "Radio answers", "ok": True,
                        "detail": f"{hz / 1e6:.4f} MHz · {mode}" + ("" if dm else " -- not a data mode: Mercury "
                                                                         "wants the radio in its data mode")})
        except OSError as e:
            why = str(e)
            out.append({"what": "Radio answers", "ok": False,
                        "detail": why if "isn't installed" in why else
                        f"no answer over CAT ({why}) -- is it on, the cable in, the baud rate right?"})
    device = rc.get("mercury_audio") or (cfg.get("mercury") or {}).get("audio_device") or ""
    own = bool(rc.get("mercury_audio"))
    st = state(device) if state else tx_audio.state(device)
    colour, short, detail = tx_audio.verdict(st, None, radio=radio, saved=rc.get("tx_audio_level"))
    if st and not st.get("error"):
        bits = [f"card {st['card']}", f"out {st['percent']}%" + (" muted" if st["muted"] else "")]
        if st.get("rx_percent") is not None:
            bits.append(f"in {st['rx_percent']}%" + (" muted" if st.get("rx_muted") else ""))
        detail = " · ".join(bits) + ("" if colour == "green" else f" -- {detail}")
    if not own:
        detail += f" (the station's default card: the {radio} has none of its own -- set one in Radio profiles)"
    out.append({"what": "Sound card", "ok": {"green": True, "red": False}.get(colour), "detail": detail})
    if mercury_cmd:
        using = ""
        if "-i" in mercury_cmd:
            using = mercury_cmd[mercury_cmd.index("-i") + 1]
        if using and tx_audio.card_of(using) != tx_audio.card_of(device):
            out.append({"what": "Mercury", "ok": False,
                        "detail": f"running on {using}, not this radio's card ({device}) -- turn HF off and on"})
        else:
            out.append({"what": "Mercury", "ok": True, "detail": f"running on {using or device}"})
    import mp_field
    if tx500.is_mp(rc):
        st = None
        if rigctld_up or mp_read:
            try:
                st = (mp_read or _mp_read)(rc)
            except (OSError, ValueError, CatError):
                st = None
        out += mp_field.checks(rc, st)
    prof = profile if profile is not None else tx_audio.power_profile()
    if prof:
        out.append({"what": "Power mode", "ok": None if prof != "power-saver" else False,
                    "detail": prof + (" -- Mercury's fast modes may not keep up: switch to Balanced"
                                      if prof == "power-saver" else "")})
    return out


def _mp_read(rc):
    """Battery, TUNE power and the tuner from a TX-500MP through its rigctld."""
    with tx500.TX500(f"127.0.0.1:{rc.get('rigctld_port', 4532)}", timeout=3) as r:
        st = dict(r.status() or {})
        st["atu"] = r.tuner()
    return st
