"""
Is the radio's sound card actually passing transmit audio? A USB sound card's
playback level at 0% (or muted) keys the radio over CAT but sends nothing on
the air -- PTT looks normal and the other end just never answers. The desktop
(WirePlumber) can turn it down at any time: volume keys, a slider, a restored
level. This reads the level, says what it means, and sets it.

Also: a computer in power-saver mode, and Mercury's "capture stalled" warnings
(it lost its audio input for a moment).

    st = state("plughw:CARD=Device,DEV=0")    # {"card", "control", "percent", "muted"} or {"card", "error"}
    colour, short, detail = verdict(st, power_profile(), stalled=False)
    set_level("Device", "Speaker", 70)
"""

import os
import re
import shutil
import subprocess

DEFAULT_LEVEL = 70            # % -- a safe start; the radio's ALC says the rest
LOW = 20                      # below this: amber
DEAD = 5                      # at or below this (or muted): red -- nothing goes out
STALL_WINDOW_S = 120          # a "capture stalled" keeps the light amber this long

# playback controls, best first (CM108-type USB cards say "Speaker", the
# FT-991A's and IC-7300's codecs "PCM")
PREFERRED = ("Speaker", "PCM", "Master", "Headphone", "Line Out", "Line", "Front")
NOT_PLAYBACK = ("mic", "capture", "auto gain", "agc", "input", "boost")

STALL_RE = re.compile(r"capture stalled|capture.*reopen", re.I)


def card_of(device):
    """'plughw:CARD=Device,DEV=0' -> 'Device'; 'hw:1,0' -> '1'; 'default' / '' -> None."""
    d = (device or "").strip()
    m = re.search(r"CARD=([^,]+)", d)
    if m:
        return m.group(1)
    m = re.fullmatch(r"(?:plug)?hw:(\d+)(?:,\d+)?", d)
    return m.group(1) if m else None


def parse_amixer(text):
    """amixer -c CARD output -> [{name, pvolume, percent, on}] (percent: the
    lowest channel's, on: False if any playback channel is switched off)."""
    out, cur = [], None
    for line in (text or "").splitlines():
        m = re.match(r"Simple mixer control '([^']+)',\d+", line)
        if m:
            cur = {"name": m.group(1), "pvolume": False, "percent": None, "on": None}
            out.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("Capabilities:"):
            caps = s.split(":", 1)[1].split()
            cur["pvolume"] = "pvolume" in caps or "volume" in caps
            cur["cvolume"] = "cvolume" in caps or ("volume" in caps and "pvolume" not in caps)
            continue
        # capture: 'Mono: Capture 16 [100%] [23.81dB] [on]' (alone or after the Playback part)
        mc = re.search(r"Capture\s+-?\d+\s+\[(\d+)%\](.*)$", s)
        if mc and ":" in s.split("Capture")[0]:
            pct = int(mc.group(1))
            cur["cpercent"] = pct if cur.get("cpercent") is None else min(cur["cpercent"], pct)
            sw = re.search(r"\[(on|off)\]", mc.group(2))
            if sw:
                on = sw.group(1) == "on"
                cur["con"] = on if cur.get("con") is None else (cur["con"] and on)
        # 'Front Left: Playback 0 [0%] [-28.37dB] [on]'  /  'Mono: Playback 0 [0%] [0.00dB] [off] Capture ...'
        m = re.match(r"[^:]+:\s*Playback\s+-?\d+\s+\[(\d+)%\](.*?)(?:\s+Capture|$)", s)
        if m:
            pct = int(m.group(1))
            cur["percent"] = pct if cur["percent"] is None else min(cur["percent"], pct)
            sw = re.search(r"\[(on|off)\]", m.group(2))
            if sw:
                on = sw.group(1) == "on"
                cur["on"] = on if cur["on"] is None else (cur["on"] and on)
    return out


def pick(controls):
    """The control that sets the card's transmit audio, or None."""
    usable = [c for c in controls if c["pvolume"] and c["percent"] is not None
              and not any(w in c["name"].lower() for w in NOT_PLAYBACK)]
    for name in PREFERRED:
        for c in usable:
            if c["name"].lower() == name.lower():
                return c
    return usable[0] if usable else None


def pick_capture(controls):
    """The control that sets what the card hears from the radio, or None."""
    usable = [c for c in controls if c.get("cvolume") and c.get("cpercent") is not None]
    for name in ("Mic", "Capture", "Line", "Input"):
        for c in usable:
            if c["name"].lower() == name.lower():
                return c
    return usable[0] if usable else None


def card_here(card, asound="/proc/asound"):
    """Is a sound card with this name (or number) plugged in?"""
    if card is None:
        return False
    if str(card).isdigit():
        return os.path.exists(os.path.join(asound, f"card{card}"))
    return os.path.exists(os.path.join(asound, card))


def _amixer(*args, timeout=3):
    if not shutil.which("amixer"):
        raise OSError("amixer isn't installed (sudo apt install alsa-utils)")
    r = subprocess.run(["amixer", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise OSError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip()
                      else f"amixer exit {r.returncode}")
    return r.stdout


def state(device, run=None, here=None):
    """The playback (and capture) level of the sound card Mercury uses."""
    run, here = run or _amixer, here or card_here
    card = card_of(device)
    if not card:
        return {"card": None, "error": f"not a sound card OffGrid can read ({device or 'none set'})"}
    if not here(card):
        return {"card": card, "missing": True,
                "error": f"the sound card {card} isn't plugged in here"}
    try:
        controls = parse_amixer(run("-c", card))
    except (OSError, subprocess.SubprocessError) as e:
        return {"card": card, "error": f"can't read card {card}: {e}"}
    ctl, cap = pick(controls), pick_capture(controls)
    st = {"card": card}
    if cap:
        st.update(rx_control=cap["name"], rx_percent=cap["cpercent"], rx_muted=cap.get("con") is False)
    if not ctl:
        st["error"] = "this card has no playback level to read (that's fine)"
        return st
    st.update(control=ctl["name"], percent=ctl["percent"], muted=ctl["on"] is False)
    return st


def set_level(card, control, percent, run=_amixer):
    """Set and unmute. Returns the new state's percent (read back)."""
    pct = max(0, min(100, int(round(percent))))
    run("-c", str(card), "sset", control, f"{pct}%", "unmute")
    ctl = pick(parse_amixer(run("-c", str(card))))
    return ctl["percent"] if ctl else None


def set_capture(card, control, percent, run=_amixer):
    """Turn the card's input on at this level (what Mercury hears from the radio)."""
    pct = max(0, min(100, int(round(percent))))
    run("-c", str(card), "sset", control, f"{pct}%", "cap")


def power_profile(run=subprocess.run):
    """'power-saver' / 'balanced' / 'performance', or None (no power-profiles-daemon)."""
    if not shutil.which("powerprofilesctl"):
        return None
    try:
        r = run(["powerprofilesctl", "get"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    p = (r.stdout or "").strip()
    return p if r.returncode == 0 and p else None


def set_power_profile(profile="balanced", run=subprocess.run):
    """From the desktop session this needs no password. Returns an error text or ''."""
    try:
        r = run(["powerprofilesctl", "set", profile], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    return "" if r.returncode == 0 else ((r.stderr or r.stdout).strip() or f"exit {r.returncode}")


def stalled(line):
    return bool(STALL_RE.search(line or ""))


NEAR_SAVED = 3                # within this of the radio's saved level: it's the right level


def verdict(st, profile=None, stalled_recently=False, radio="the radio", saved=None, merc=None):
    """(colour, short, detail) for the light: red / orange / green / gray.
    saved: the level saved for this radio (set by its ALC) -- the right level
    depends on the card and the radio's input, so a saved level is never 'low'.
    merc: (audio_ok, audio_error, tx_peak_dbfs) from Mercury's live status, or None."""
    if st is None:
        return "gray", "TX audio", "HF is off."
    c, short, detail = _verdict(st, profile, stalled_recently, radio, saved)
    if not merc or c == "red":
        return c, short, detail
    ok, err, peak = merc
    if ok is False:                                # Mercury says the card stopped giving or taking audio
        return "red", "Audio failed", (f"Mercury: {err or 'the sound card stopped passing audio'}. The radio can "
                                       "key but nothing gets through. Check the USB cable and the card; Mercury "
                                       "keeps trying it.")
    import mercury_status
    lvl = mercury_status.tx_level(peak)
    if lvl:
        lc, note = lvl
        if lc != "green":
            c = "orange"
            short = "TX clipping" if peak >= mercury_status.CLIP_DB else (
                "TX hot" if peak > mercury_status.HOT_DB else "TX quiet")
        detail = f"{detail} {note}"
    return c, short, detail


def _verdict(st, profile, stalled_recently, radio, saved):
    if st.get("missing"):
        return "red", "No sound card", (f"{radio}: the sound card Mercury uses ({st['card']}) isn't plugged in "
                                        "here, so the radio keys but sends and hears nothing. Plug it in, or pick "
                                        f"the {radio}'s card in Radio profiles, then turn HF off and on.")
    if st.get("rx_percent") is not None and (st.get("rx_muted") or st["rx_percent"] <= DEAD):
        why = "muted" if st.get("rx_muted") else f"at {st['rx_percent']}%"
        return "red", "RX audio OFF", (f"The {radio}'s sound card ({st['card']}) input ({st['rx_control']}) is "
                                       f"{why}: Mercury can't hear the radio, so nobody gets answered.")
    if st.get("error"):
        extra = []
        if profile == "power-saver":
            extra.append("This computer is in power-saver mode: Mercury's fast modes may not keep up.")
        return ("orange" if extra else "gray"), "TX audio", " ".join([st["error"]] + extra)
    pct, card = st["percent"], st["card"]
    if st["muted"] or pct <= DEAD:
        why = "muted" if st["muted"] else f"at {pct}%"
        return "red", "TX audio OFF", (f"The {radio}'s sound card ({card}) output is {why}: the radio will key "
                                       "but send nothing on the air.")
    notes = []
    colour = "green"
    if saved is not None and abs(pct - saved) > NEAR_SAVED:
        notes.append(f"Not the {saved}% saved for this radio.")
    if pct < LOW and saved is None:
        colour = "orange"
        notes.append(f"Output is low ({pct}%). If the radio's ALC shows enough while sending data "
                     "(a KX3: about 4 bars), it's fine: Save it as this radio's level.")
    elif saved is not None and pct < saved - 10:
        colour = "orange"
        notes.append(f"Output is well below this radio's saved {saved}%: it may send very little.")
    if profile == "power-saver":
        colour = "orange"
        notes.append("This computer is in power-saver mode: Mercury's fast modes may not keep up "
                     "(switch to Balanced while on the air).")
    if stalled_recently:
        colour = "orange"
        notes.append("Mercury lost its audio input for a moment (capture stalled) -- if it keeps happening, "
                     "check the USB cable and port, and power-saver mode.")
    if not notes or notes == [f"Not the {saved}% saved for this radio."]:
        notes.insert(0, f"{card} output {pct}%" + (" (this radio's saved level)." if saved is not None and
                                                   abs(pct - saved) <= NEAR_SAVED else "."))
    return colour, f"TX audio {pct}%", " ".join(notes)
