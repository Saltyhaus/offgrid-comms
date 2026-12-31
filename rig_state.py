"""
The Console theme's rig display: what a radio can do (from Hamlib), what it's
doing now (from our rigctld), and what the screen should show.

Every item on the screen is one of three things:
    lit     the radio has it and it's on            (PRE 1, NR, AGC SLOW)
    dim     the radio has it and it's off           (RIT on a KX3 when not in use)
    hidden  the radio can't do it at all            (left off the screen)
so an IC-705, a TX-500 or a 991 each get a screen that fits them, with no
per-radio code. What a radio can do comes from `rigctl -m <model> -u`
(Hamlib's capability dump -- needs no radio connected).

    caps  = parse_caps(dump_text)          # or None if Hamlib couldn't say
    cmds  = query(caps)                     # what to ask rigctld
    st    = state(cmds, parse_reply(reply))
    scr   = screen(caps, st, radio="KX3")
"""

import re

# Hamlib's AGC level values
AGC = {0: "OFF", 1: "SUPERFAST", 2: "FAST", 3: "SLOW", 4: "USER", 5: "MED", 6: "AUTO",
       7: "LONG", 8: "ON", 9: "NONE"}

# (key, how to read it, caps group it needs, screen label)
FUNCS = [("nb", "NB", "NB"), ("nr", "NR", "NR"), ("notch", "ANF", "NOTCH")]
LEVELS = [("att", "ATT", "ATT"), ("preamp", "PREAMP", "PRE"), ("agc", "AGC", "AGC")]
BASIC = {"get_funcs": {"NB", "NR", "ANF"}, "get_levels": {"ATT", "PREAMP", "AGC", "STRENGTH"}}


def _names(rest):
    """'ATT(0..0/0) PREAMP(0..0/0) AGC' or 'ATT PREAMP AGC' -> {'ATT', 'PREAMP', 'AGC'}"""
    return {m.group(1).upper() for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)(?:\([^)]*\))?", rest)}


def parse_caps(text):
    """Hamlib `rigctl -m N -u` output -> {...}; None when there's nothing usable."""
    if not text or "Get level" not in text and "Get functions" not in text:
        return None
    caps = {"get_funcs": set(), "set_funcs": set(), "get_levels": set(), "set_levels": set(),
            "modes": [], "rit": False, "xit": False, "split": False, "model": "",
            "tx_ranges": [], "rx_ranges": []}
    section = None                               # inside a 'TX ranges…' / 'RX ranges…' block
    for line in text.splitlines():
        head = line.strip().lower()
        if head.startswith(("tx ranges", "rx ranges")):
            section = "tx_ranges" if head.startswith("tx") else "rx_ranges"
        elif line[:1] not in (" ", "\t") and line.strip() and not re.match(r"^\s*\d", line):
            section = None
        if section:
            m = re.search(r"(\d+)\s*Hz\s*-\s*(\d+)\s*Hz", line)
            if m:
                rng = (int(m.group(1)), int(m.group(2)))
                if rng[1] > rng[0] and rng not in caps[section]:
                    caps[section].append(rng)
            continue
        if ":" not in line:
            continue
        key, _, rest = line.partition(":")
        key, rest = key.strip().lower(), rest.strip()
        if key == "get functions":
            caps["get_funcs"] = _names(rest)
        elif key == "set functions":
            caps["set_funcs"] = _names(rest)
        elif key == "get level":
            caps["get_levels"] = _names(rest)
        elif key == "set level":
            caps["set_levels"] = _names(rest)
        elif key == "mode list":
            caps["modes"] = rest.split()
        elif key == "model name":
            caps["model"] = rest
        elif key == "max rit":
            caps["rit"] = bool(re.search(r"[1-9]", rest))
        elif key == "max xit":
            caps["xit"] = bool(re.search(r"[1-9]", rest))
        elif key in ("can set split vfo", "can set split freq", "can get split vfo") and rest.upper().startswith("Y"):
            caps["split"] = True
        elif key in ("preamp", "attenuator"):
            steps = [int(x) for x in re.findall(r"\d+", rest) if int(x) > 0]
            caps["preamp_db" if key == "preamp" else "att_db"] = steps[0] if steps else None
    return caps


TOGGLES = {"nb": "NB", "nr": "NR", "notch": "ANF"}      # functions, on/off
STEPS = {"preamp": ("PREAMP", "preamp_db"), "att": ("ATT", "att_db")}   # levels, in dB


def covers(caps, hz, tx=True):
    """Can this radio transmit (tx) / receive on hz? None when Hamlib didn't list its ranges."""
    if not caps:
        return None
    ranges = caps.get("tx_ranges" if tx else "rx_ranges") or []
    if not ranges:
        return None
    return any(lo <= hz <= hi for lo, hi in ranges)


def set_command(key, on, caps=None):
    """The rigctld command that turns one of the screen's items on or off (None: not settable)."""
    if key in TOGGLES:
        return f"+U {TOGGLES[key]} {1 if on else 0}"
    if key in STEPS:
        name, step = STEPS[key]
        return f"+L {name} {((caps or {}).get(step) or 10) if on else 0}"
    return None


def query(caps):
    """rigctld extended-protocol commands to send (one line each), only for what the radio has."""
    c = caps or BASIC
    cmds = ["+f", "+m", "+t"]
    gl, gf = c.get("get_levels") or set(), c.get("get_funcs") or set()
    if "STRENGTH" in gl:
        cmds.append("+l STRENGTH")
    for _k, name, _lbl in FUNCS:
        if name in gf:
            cmds.append(f"+u {name}")
    for _k, name, _lbl in LEVELS:
        if name in gl:
            cmds.append(f"+l {name}")
    if caps and caps.get("rit"):
        cmds.append("+j")
    if caps and caps.get("xit"):
        cmds.append("+z")
    if caps and caps.get("split"):
        cmds.append("+s")
    return cmds


def parse_reply(text):
    """rigctld extended replies -> one list of values per command, in order; None for an error.
    Each reply is 'header:' / 'Name: value' lines / 'RPRT n'."""
    out, vals = [], []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("RPRT"):
            try:
                ok = int(line.split()[1]) == 0
            except (IndexError, ValueError):
                ok = False
            out.append(vals if ok else None)
            vals = []
            continue
        if line.endswith(":") or re.match(r"^(get|set)_\w+:", line):
            continue                                   # 'get_freq:' / 'get_level: STRENGTH'
        vals.append(line.rsplit(": ", 1)[-1].strip() if ": " in line else line)
    return out


def _num(v, cast=float):
    try:
        return cast(float(v))
    except (TypeError, ValueError):
        return None


def state(cmds, replies):
    """Match replies to the commands sent -> {'freq', 'mode', 'passband', 'ptt', 'strength',
    'nb', 'nr', 'notch', 'att', 'preamp', 'agc', 'rit', 'xit', 'split'} (missing = unknown)."""
    st = {}
    for cmd, vals in zip(cmds, replies):
        if not vals:
            continue
        parts = cmd[1:].split()
        c = parts[0]
        if c == "f":
            st["freq"] = _num(vals[0], int)
        elif c == "m":
            st["mode"] = vals[0].upper()
            if len(vals) > 1:
                st["passband"] = _num(vals[1], int)
        elif c == "t":
            st["ptt"] = _num(vals[0], int) not in (None, 0)
        elif c == "l":
            name = parts[1]
            v = _num(vals[0])
            key = {"STRENGTH": "strength", "ATT": "att", "PREAMP": "preamp", "AGC": "agc"}.get(name)
            if key:
                st[key] = v
        elif c == "u":
            key = {"NB": "nb", "NR": "nr", "ANF": "notch"}.get(parts[1])
            if key:
                st[key] = _num(vals[0], int) not in (None, 0)
        elif c == "j":
            st["rit"] = _num(vals[0], int)
        elif c == "z":
            st["xit"] = _num(vals[0], int)
        elif c == "s":
            st["split"] = _num(vals[0], int) not in (None, 0)
    return st


def s_meter(db, segments=15):
    """Hamlib STRENGTH (dB over S9; S9 = 0, S0 = -54) -> ('S8', lit segments).
    9 segments S1..S9, then 6 for +10..+60."""
    if db is None:
        return "S -", 0
    if db <= 0:
        s = max(0, min(9, round((db + 54) / 6)))
        return f"S{s}", s
    over = min(60, int(round(db / 10.0)) * 10)
    lit = 9 + min(segments - 9, max(1, (int(db) + 9) // 10))
    return ("S9" if over == 0 else f"S9+{over}"), lit


def data_mode(mode):
    m = (mode or "").upper()
    return m.startswith("PKT") or m in ("DIG", "DATA", "USB-D", "LSB-D")


def _has(caps, group, name):
    return caps is None or name in (caps.get(group) or set())


def from_tx500(s):
    """The TX-500 side panel's reading (tx500.status, straight over its serial port while HF is
    off) in the rig display's terms."""
    s = s or {}
    st = {k: s[k] for k in ("freq", "mode") if s.get(k) not in (None, "?")}
    if s.get("tx") is not None:
        st["ptt"] = bool(s["tx"])
    for src, dst in (("nb", "nb"), ("nr", "nr"), ("notch", "notch"), ("pre", "preamp"), ("att", "att")):
        if s.get(src) is not None:
            st[dst] = bool(s[src])
    if s.get("agc") is not None:
        st["agc"], st["agc_text"] = 8, str(int(s["agc"]))       # Lab599's AGC is a 1-10 speed
    return st


def screen(caps, st, radio="", setup=None, polled=True):
    """What to draw. Items: {'key', 'label', 'look'} where look is
    lit-amber | lit-cyan | lit-green | dim. Missing items are hidden (not listed)."""
    st = st or {}
    tags = []
    for key, name, label in [("att", "ATT", "ATT"), ("preamp", "PREAMP", "PRE")]:
        if not _has(caps, "get_levels", name):
            continue
        v = st.get(key)
        valued = v and not isinstance(v, bool)          # PRE 1 on a KX3; a plain on/off just lights
        tags.append({"key": key, "label": f"{label} {int(v)}" if valued else label,
                     "look": "lit-amber" if v else "dim"})
    for key, name, label in FUNCS:
        if not _has(caps, "get_funcs", name):
            continue
        tags.append({"key": key, "label": label, "look": "lit-amber" if st.get(key) else "dim"})
    if _has(caps, "get_levels", "AGC"):
        a = st.get("agc")
        word = st.get("agc_text") or (AGC.get(int(a)) if a is not None else None)
        on = word not in (None, "OFF", "NONE")
        tags.append({"key": "agc", "label": f"AGC {word}" if word else "AGC", "look": "lit-cyan" if on else "dim"})

    offsets = []
    for key, label in (("rit", "RIT"), ("xit", "XIT")):
        if caps is not None and not caps.get(key):
            continue
        hz = st.get(key)
        offsets.append({"key": key, "label": label, "look": "lit-cyan" if hz else "dim",
                        "value": f"{(hz or 0) / 1000:+.2f} kHz"})
    if caps is None or caps.get("split"):
        offsets.append({"key": "split", "label": "SPLIT", "look": "lit-amber" if st.get("split") else "dim",
                        "value": ""})

    mode = st.get("mode") or ""
    pb = st.get("passband")
    s_label, s_lit = s_meter(st.get("strength"))
    if setup:
        setup_tag = {"label": setup.upper(), "look": "lit-green" if setup.lower() == "data" else "lit-cyan"}
    elif mode:
        setup_tag = {"label": "DATA" if data_mode(mode) else "VOICE",
                     "look": "lit-green" if data_mode(mode) else "lit-cyan"}
    else:
        setup_tag = None
    return {"radio": radio, "mode": mode or "--", "bw": f"BW{pb / 1000:.1f}K" if pb else "",
            "setup": setup_tag, "freq": st.get("freq"), "ptt": bool(st.get("ptt")),
            "s_label": s_label, "s_lit": s_lit if polled else 0,
            "has_smeter": _has(caps, "get_levels", "STRENGTH"),
            "tags": tags, "offsets": offsets, "polled": polled}
