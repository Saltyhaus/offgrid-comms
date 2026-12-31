"""
Lab599 TX-500: the LAB599 CAT protocol (Lab599's "CAT Protocol command
specification" rev. 4, 2026-10-27; rev. 3 before it) for what Hamlib doesn't cover -- battery
voltage, the radio's clock, DIG gain, tune power, the receive helpers and
the 100 memory channels -- plus putting a comm plan's frequencies into
those channels.

Every command goes through the rigctld that already owns the radio, as raw
CAT (rigctld's `w`, radio_profile.Rigctld), so Mercury, WSJT-X and JS8Call
never fight OffGrid for the serial port.

Needs the radio's MENU 35 CAT PROTOCOL = LAB599 (the default); with TS2000
the radio only answers a small Kenwood subset and `identify` says so.

Checked against a simulated radio built from rev. 4; the memory-channel
layout and IS (the DIF button) are confirmed on AG7JC's TX-500 (Dec 3 2026).
"""

import datetime as dt
import json
import os
import re
import time
from pathlib import Path

import config as cp
from radio_profile import CatError, Rigctld

VERIFY = ()                                     # everything checked on the real radio
LOW_VOLTS = 11.0                               # below this the battery line says so

MODES = {"1": "LSB", "2": "USB", "3": "CW", "4": "FM", "5": "AM", "6": "DIG", "7": "CW-R"}
MODE_CODE = {v: k for k, v in MODES.items()}
FILTERS = ["1", "2", "3", "4"]                 # FL: 4 RX filters (0-3), shown 1-4
CHANNELS = range(0, 100)
HF_LOW, HF_HIGH = 500_000, 56_000_000          # the TX-500 receives 0.5-56 MHz

# on/off helpers: key -> (command, label)
TOGGLES = {
    "nr": ("NR", "Noise reduction"),
    "nb": ("NB", "Noise blanker"),
    "notch": ("NT", "Auto notch"),
    "pre": ("PA", "Preamp"),
    "att": ("RA", "Attenuator"),
    "vox": ("VX", "VOX"),
    "comp": ("PR", "Speech compressor"),
    "dif": ("IS", "DSP IF (DIF)"),
}
NOTCH_TYPES = ["Type 1", "Type 2"]             # AL 0 / 1


# ------------------------------------------------------------ plain parsing (no radio needed)

MODELS = {"500": "TX-500 DISCOVERY", "501": "TX-500PRO", "502": "TX-500PRO ALTAI", "505": "TX-500MP"}
BAND_KEYS = {"500", "501", "502"}               # BU/BD band up/down: not on the MP


# ------------------------------------------------------------ the TX-500MP (rev. 4: AC tuner, RM meter, CT/CN)

MP = "505"


def is_mp(rc):
    """A radio profile set up as a TX-500MP (Systems > Radios: Lab599 model)."""
    return (rc or {}).get("lab599") == "mp"


def model_label(rc):
    return "TX-500MP" if is_mp(rc) else "TX-500"


# the MP has no band keys over CAT: OffGrid's band buttons. name, low, high, where a band starts
# the first time (then: where you last were on it), mode. TX: 1-30 MHz through the ATU, 45-56 MHz.
BANDS = [
    ("160", 1_800_000, 2_000_000, 1_900_000, "1"),
    ("80", 3_500_000, 4_000_000, 3_850_000, "1"),
    ("60", 5_330_000, 5_406_000, 5_330_500, "2"),
    ("40", 7_000_000, 7_300_000, 7_200_000, "1"),
    ("30", 10_100_000, 10_150_000, 10_136_000, "6"),
    ("20", 14_000_000, 14_350_000, 14_250_000, "2"),
    ("17", 18_068_000, 18_168_000, 18_130_000, "2"),
    ("15", 21_000_000, 21_450_000, 21_300_000, "2"),
    ("12", 24_890_000, 24_990_000, 24_950_000, "2"),
    ("10", 28_000_000, 29_700_000, 28_400_000, "2"),
    ("6", 50_000_000, 54_000_000, 50_125_000, "2"),
]


def band_of(hz):
    for name, lo, hi, _start, _mode in BANDS:
        if hz and lo <= hz <= hi:
            return name
    return None


def band_target(name, memory=None):
    """(hz, mode) for a band button: where you last were on it, else its start."""
    for b, lo, hi, start, mode in BANDS:
        if b == name:
            m = (memory or {}).get(name) or {}
            hz = m.get("hz")
            return (int(hz), str(m.get("mode") or mode)) if hz and lo <= int(hz) <= hi else (start, mode)
    raise KeyError(name)


SWR_DOTS = 30                                   # RM1: the SWR meter in dots, 0-30


def lab599_swr(dots):
    """Lab599's own reading of the SWR meter: a straight line, dots / 2.92 + 1, 1.0 to 9.9 (their
    TRX Remote Cord app 2.0.1, read Dec 26 with the owner's OK -- 10 dots = 4.4; AG7JC-3's MP showed
    4.6-4.7 on its screen for 10)."""
    return round(min(9.9, max(1.0, min(30, max(0, dots)) / 2.92 + 1.0)), 1)


def swr_estimate(dots, cal):
    """SWR from the meter's dots: the readings you've matched to the radio's screen (cal: {dots:
    swr}) when there are any, else Lab599's own line (lab599_swr)."""
    if dots is None:
        return None
    pts = sorted((int(d), float(v)) for d, v in (cal or {}).items())
    if not pts:
        return lab599_swr(dots)
    pts = [(0, 1.0)] + [p for p in pts if p[0] > 0]          # 0 dots is always 1.0
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        if d0 <= dots <= d1:
            return round(v0 + (v1 - v0) * (dots - d0) / (d1 - d0), 1) if d1 != d0 else v0
    d, v = pts[-1]                                          # past the last matched reading:
    return round(min(9.9, v + (dots - d) / 2.92), 1)        # Lab599's slope, and their 9.9 top


def backwards(cal, reading, value):
    """The point (reading, value) would make the curve go backwards: a higher reading with a lower
    value than one already in cal, or the reverse. -> the point it clashes with, or None."""
    for d, v in sorted((int(d), float(v)) for d, v in (cal or {}).items()):
        if d == int(reading):
            continue
        if (d < reading and v > value) or (d > reading and v < value):
            return d, v
    return None


def watts_estimate(raw, cal=None):
    """Output watts from SM0 while transmitting. With readings matched to the radio's screen
    (cal: {raw: watts}), those -- else Lab599's rev. 4 scale, 20 = 10 W."""
    if raw is None:
        return None
    pts = sorted((int(d), float(v)) for d, v in (cal or {}).items())
    if not pts:
        return round(min(24, max(0, raw)) * 0.5, 1)     # Lab599's app: 0-24, half a watt each
    pts = [(0, 0.0)] + [p for p in pts if p[0] > 0]
    for (d0, v0), (d1, v1) in zip(pts, pts[1:]):
        if d0 <= raw <= d1:
            return round(v0 + (v1 - v0) * (raw - d0) / (d1 - d0), 1) if d1 != d0 else v0
    d, v = pts[-1]
    return round(v * raw / d, 1) if d else v


CTCSS = [67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2, 110.9,
         114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 162.2, 167.9, 173.8, 179.9,
         186.2, 192.8, 203.5, 206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1]   # CN 00-41


def ident(reply):
    """'ID500' -> ('TX-500 DISCOVERY', True); 'ID505' -> ('TX-500MP', True); 'ID019' -> ('TS-2000 protocol', False)."""
    code = (reply or "")[2:5]
    return {c: (n, True) for c, n in MODELS.items()}.get(code, (
        "TS-2000 protocol -- set MENU 35 CAT PROTOCOL to LAB599" if code == "019" else f"unknown ({reply})", False))


def volts(field):
    """VL's answer as volts. Rev. 4 (and Lab599 support): five characters with the
    decimal point, space-padded -- 'VL13.1 ;' = 13.1 V; 'VL--.-- ;' = no reading.
    An all-digit field (what rev. 3 seemed to say) is still read as tenths."""
    f = (field or "").strip()
    if not f or "-" in f:
        return None
    if "." in f:
        try:
            v = float(f)
        except ValueError:
            return None
        return round(v, 1) if 0 < v < 30 else None
    try:
        n = int(f)
    except ValueError:
        return None
    for div in (10, 100, 1):
        v = n / div
        if 5 <= v <= 20:
            return round(v, 1)
    return None


def num(digits):
    try:
        return int(digits)
    except (TypeError, ValueError):
        return None


# number settings: key -> (read command, answer prefix, low, high, width, label)
# PC is a percentage of full power (Lab599's own app shows it as %)
LEVELS = {
    "power": ("PC;", "PC", 10, 100, 3, "Power (%)"),
    "dig": ("MA;", "MA", 0, 100, 3, "DIG gain"),
    "tune": ("TP;", "TP", 0, 50, 3, "Tune power (%)"),      # Lab599's app: 0-50 %, 0 = off
    "rf": ("RG;", "RG", 0, 100, 3, "RF gain (0 = full gain, Lab599's normal; raise it to calm strong signals)"),
    "agc": ("GT;", "GT", 1, 10, 3, "AGC (1 slow … 10 fast)"),     # rev. 4: three digits, 000 = off
    "sql": ("SQ;", "SQ0", 0, 100, 3, "Squelch"),                    # rev. 4: SQ0nnn, 000-100
    "nr_level": ("RL;", "RL", 1, 100, 3, "Noise reduction level"),
    "nb_level": ("NL;", "NL", 40, 100, 3, "Noise blanker level"),   # Lab599's app: 40-100
}


# AGC is the radio's per mode; in DIG it can't be changed over CAT (Dec 21, AG7JC's TX-500: GT003 sent in
# DIG reads back GT010; in USB the same command takes). The DATA setups never set it.
AGC_DIG_NOTE = ("In DIG the radio keeps its own AGC -- it can't be changed over CAT. Each mode has its own: "
                "change it in USB, LSB or CW.")

# Never read in the regular status poll: on earlier firmware `SQ;` answered SQ0000 *and reset
# the squelch to 0* (Lab599 rev. 4). Squelch is set only, never read back.
NO_POLL = {"sql"}

# Starting DATA and VOICE setups from Lab599's manual and their digital-mode level guide, loaded
# as radio-profile setups (Systems > Radio setups > ⋯). Only settings with a clear CAT format; the
# filter width, VOX level/delay and EQ stay as they are on the radio. Per-mode settings (AGC, RF)
# land in the mode the setup switches to, so the mode goes first.
STARTERS = {
    "data": {
        "mode": "6",                     # DIG: input from REM/DATA, mic off
        "state": {
            "PC": "050",                 # 50%: Mercury and ARQ send long overs -- the manual's heat warning
            "MA": "020",                 # DIG gain: Lab599's start; then TUNE and raise till the MIC meter fills
            "RG": "000",                 # full RF gain (lower it only if strong signals overload)
            "NR": "0", "NB": "0", "NT": "0",   # no DSP on the audio the modem decodes
            "PR": "0",                   # no compressor
            "VX": "0",                   # PTT by CAT, not VOX
        },
    },
    "voice": {
        "mode": "2",                     # back to voice: the band's normal sideband (LSB below 10 MHz)
        "state": {
            "PC": "100",
            "MG": "005",                 # mic gain: Lab599 default 5 (typical 3-7, 5-7 bars on the MIC meter)
            "PR": "1", "PL": "003",      # compressor on, level 3 (Lab599: start at 1-3, never above 40)
            "GT": "003",                 # AGC 3: Lab599's SSB default
            "RG": "000",
            "NR": "0", "NB": "0", "NT": "0",
            "VX": "0",                   # PTT on the mic
        },
    },
}


# the TX-500MP's own (its manual's menu defaults): mic gain runs 1-100, default 25; compressor 5.
# No RF gain: the MP's menu shows it as -50..+5 (default 0) and what CAT's RG 000 means on it isn't
# known yet -- left as the radio has it until it's read on the real radio.
STARTERS_MP = {
    "data": {
        "mode": "6",
        "state": {"PC": "050", "MA": "020", "NR": "0", "NB": "0", "NT": "0", "PR": "0", "VX": "0"},
    },
    "voice": {
        "mode": "2",
        "state": {"PC": "100", "MG": "025", "PR": "1", "PL": "005", "GT": "003", "NR": "0", "NB": "0",
                  "NT": "0", "VX": "0"},
    },
}

# DIY599's LiNK500 manuals: DIG level 90 with a LiNK500 (its audio comes in lower than a Digirig's)
LINK_DIG = "090"
LINK_IFACES = {"link500", "link500mp"}


def starters(rc=None):
    """The DATA and VOICE starting setups for this radio: the MP's or the TX-500's, and DIG gain 90
    when it's on a LiNK500."""
    import copy
    out = copy.deepcopy(STARTERS_MP if is_mp(rc) else STARTERS)
    if (rc or {}).get("interface") in LINK_IFACES:
        out["data"]["state"]["MA"] = LINK_DIG
    return out


def starter_profile(name, rc=None):
    s = starters(rc)[name]
    return {"menus": {}, "mode": s["mode"], "state": dict(s["state"]),
            "starter": "Lab599 TX-500MP manual" if is_mp(rc) else "Lab599 manual"}


def swr_text(dots, cal=None):
    """('≈1.4' or '7/30', 'good' | 'fair' | 'bad') -- or ('--', None) with no reading."""
    if dots is None:
        return "--", None
    est = swr_estimate(dots, cal)
    if est is None:
        return f"{dots}/30", ("good" if dots <= 6 else "fair" if dots <= 12 else "bad")
    return f"≈{est:.1f}", ("good" if est < 1.6 else "fair" if est < 2.5 else "bad")


def level_digits(key, v):
    _q, _p, lo, hi, width, _label = LEVELS[key]
    return f"{max(lo, min(hi, int(round(float(v))))):0{width}d}"


def summary(s):
    """One line like the radio's own: PWR 50% · AGC 10 · RF 50 · DC 12.4 V · FIL 2."""
    parts = []
    for key, label, fmt in (("power", "PWR", "{}%"), ("agc", "AGC", "{}"), ("rf", "RF", "{}"),
                            ("volts", "DC", "{:.1f} V")):
        if s.get(key) is not None:
            parts.append(f"{label} " + fmt.format(s[key]))
    if s.get("filter") is not None:
        parts.append(f"FIL {s['filter'] + 1}")
    return " · ".join(parts)


def channel_read_cmd(n):
    return f"MR00{n:02d};"


def channel_write_cmd(n, freq, mode, preatt=0):
    """MW for channel n (reference rev. 3, 49 characters + ';'):
    MW P1 P2 P3P3 P4x11 P5 P6 P7 P8P8 P9P9 P10x3 P11 P12 P13x9 P14P14 P15 P16x8
    with P1, P2, P7-P15 always 0 and P16 (8 characters) always spaces."""
    if n not in CHANNELS:
        raise ValueError(f"channel {n}: the TX-500 has 00-99")
    freq = int(freq)
    if freq and not HF_LOW <= freq <= HF_HIGH:
        raise ValueError(f"{freq / 1e6:.4f} MHz is outside the TX-500's 0.5-56 MHz")
    if str(mode) not in MODES:
        raise ValueError(f"mode {mode!r}")
    body = (f"MW00{n:02d}{freq:011d}{mode}{int(preatt)}0" + "00" + "00" + "000" + "0" + "0"
            + "0" * 9 + "00" + "0" + " " * 8)
    assert len(body) == 49, len(body)
    return body + ";"


def parse_channel(reply):
    """MR answer -> {ch, freq, mode, preatt} or None when the channel is empty."""
    m = re.match(r"MR00(\d\d)(\d{11})(\d)(\d)", reply or "")
    if not m:
        return None
    ch, freq, mode, pa = int(m.group(1)), int(m.group(2)), m.group(3), int(m.group(4))
    if not freq:
        return None
    return {"ch": ch, "freq": freq, "mode": mode, "preatt": pa}


def voice_mode(freq):
    """The band's usual sideband: LSB below 10 MHz (60 m is USB by rule), USB above."""
    if 5_250_000 <= freq <= 5_450_000:
        return "2"
    return "1" if freq < 10_000_000 else "2"


def plan_mode(mode, freq):
    """A comm plan's mode -> the TX-500 mode code."""
    m = (mode or "").strip().lower()
    if m == "voice":
        return voice_mode(freq)
    if m in ("cw",):
        return "3"
    if m in ("am",):
        return "5"
    if m in ("fm",):
        return "4"
    return "6"                                  # JS8, FT8, Winlink, Mercury, RTTY, ALE, other data: DIG


def from_plans(plans, pace=()):
    """[{freq, mode, what}] from comm plans' nets and PACE "open an app" steps,
    in plan order, without repeats; frequencies the TX-500 can't use are left
    out and listed separately. -> (channels, skipped)"""
    out, seen, skipped = [], set(), []

    def add(mhz, mode_name, what):
        try:
            f = int(round(float(str(mhz).replace(",", ".")) * 1_000_000))
        except (TypeError, ValueError):
            return
        if not HF_LOW <= f <= HF_HIGH:
            skipped.append(f"{what} ({float(mhz):.3f} MHz)")
            return
        md = plan_mode(mode_name, f)
        if (f, md) in seen:
            return
        seen.add((f, md))
        out.append({"freq": f, "mode": md, "what": what})

    for p in plans or []:
        for n in p.get("nets") or []:
            if n.get("freq_mhz") not in (None, ""):
                add(n["freq_mhz"], n.get("mode"), f"{p.get('name', 'plan')}: {n.get('name') or n.get('mode') or 'net'}")
    for s in pace or []:
        act = s.get("action") or {}
        if act.get("type") == "app":
            words = act.get("target", "").split()
            mhz = next((w for w in words[1:] if re.fullmatch(r"\d+(?:[.,]\d+)?", w)), None)   # "js8call 7.107"
            if mhz:
                app = words[0].lower()
                add(mhz, "data" if app in ("js8call", "wsjtx") else "", f"PACE {s.get('level')}: {s.get('title')}")
    return out, skipped


def assign(entries, start=0, taken=()):
    """Number entries from `start`, skipping channels in `taken`. -> [(ch, entry)]"""
    out, ch = [], start
    for e in entries:
        while ch in taken:
            ch += 1
        if ch > 99:
            break
        out.append((ch, e))
        ch += 1
    return out


# ------------------------------------------------------------ talking to the radio (through rigctld)

class TX500:
    """with TX500("127.0.0.1:4536") as r: r.status() ..."""

    def __init__(self, addr, timeout=2.0):
        self.cat = Rigctld(addr, timeout=timeout)

    def __enter__(self):
        self.cat.__enter__()
        return self

    def __exit__(self, *a):
        self.cat.__exit__(*a)

    def get(self, cmd, prefix=None):
        prefix = prefix or cmd.rstrip(";")
        return self.cat.ask(cmd, prefix)[len(prefix):]

    def _try(self, cmd, prefix=None):
        try:
            return self.get(cmd, prefix)
        except CatError:
            return None

    def identify(self):
        return ident("ID" + (self.get("ID;") or ""))

    def transmitting(self):
        return self._try("PT;") == "1"

    def _no_tx(self):
        if self.transmitting():
            raise CatError("the radio is transmitting -- try again when it's back on receive")

    def status(self):
        s = {"id": ident("ID" + (self._try("ID;") or "")), "volts": volts(self._try("VL;")),
             "clock": self._try("TM;"), "mode": MODES.get(self._try("MD;") or "", "?"),
             "freq": None, "filter": None, "tx": self._try("PT;") == "1"}
        fa = self._try("FA;")
        s["freq"] = int(fa) if fa and fa.isdigit() else None
        for key, (q, prefix, *_rest) in LEVELS.items():       # a setting the radio doesn't answer stays None
            s[key] = None if key in NO_POLL else num(self._try(q, prefix))
        if s["tx"]:                                           # measured output: SM0 0-24, 20 = full power
            sm = num(self._try("SM0;", "SM0"))
            s["out"] = round(sm * 5) if sm is not None else None
        al = self._try("AL;")
        s["notch_type"] = int(al) if al in ("0", "1") else None
        fl = self._try("FL;")
        s["filter"] = int(fl[0]) if fl and fl[:1].isdigit() else None
        for key, (cmd, _label) in TOGGLES.items():
            v = self._try(f"{cmd};")
            s[key] = (v[:2] == "01") if key == "att" and v else (v[:1] == "1" if v else None)
        return s

    def write(self, frame):
        """A command the radio only acknowledges (no answer to read back): 'BU;', 'SQ0040;'. A PT; query
        goes with it: the TX-500MP answers no set at all, and Hamlib 4.6's rigctld then waits forever
        for a reply (Dec 26)."""
        self.cat.sock.sendall(f"w {frame}PT;\n".encode())
        line = self.cat._line()
        if line.startswith("RPRT") and line.split()[-1] != "0":
            raise CatError(f"rigctld error {line.split()[-1]} for {frame}")
        if "?" in line.split(";"):
            raise CatError(f"radio rejected {frame}")
        return line

    def set_level(self, key, value):
        """A number setting from LEVELS, clamped to its range, read back (squelch: set only)."""
        _q, prefix, *_rest = LEVELS[key]
        if key in NO_POLL:
            self._no_tx()
            v = level_digits(key, value)
            self.write(f"{prefix}{v};")
            return v
        return self.set(prefix, level_digits(key, value))

    def band(self, up):
        """BU / BD: the next or previous band (not on the TX-500MP)."""
        self._no_tx()
        self.write("BU;" if up else "BD;")
        fa = self._try("FA;")
        return int(fa) if fa and fa.isdigit() else None

    def set(self, cmd, value):
        """Write one value and read it back ('MA', '020') -> '020'."""
        self._no_tx()
        enc = {"RA": lambda v: "01" if v else "00"}.get(
            cmd, lambda v: "1" if v is True else "0" if v is False else str(v))
        val = enc(value)
        if cmd == "IS":                           # rev. 4: IS P1 then 4 more characters -- sent back as read
            cur = self._try("IS;") or ""
            val += cur[1:5] if len(cur) >= 5 else "0000"
        got = self.get(f"{cmd}{val};{cmd};", cmd)
        if cmd == "IS":
            val = val[:1]
        if not got.startswith(val):
            raise CatError(f"{cmd}: wrote {val}, the radio reads back {got}")
        return got

    def set_filter(self, rx):
        cur = self._try("FL;") or "00"
        return self.set("FL", f"{int(rx)}{cur[1:2] or '0'}")

    def set_clock(self, when):
        """The radio keeps only the time of day."""
        self._no_tx()
        t = when.strftime("%H:%M:%S")
        got = self.get(f"TM{t};TM;", "TM")
        return got

    def vfo(self):
        """What the radio is on now, as a channel: {freq, mode, preatt}."""
        fa, md = self.get("FA;"), self.get("MD;")
        pre = (self._try("PA;") or "0")[:1] == "1"
        att = (self._try("RA;") or "00")[:2] == "01"
        return {"freq": int(fa), "mode": md[:1], "preatt": 2 if att else 1 if pre else 0}

    def read_channel(self, n):
        try:
            return parse_channel(self.cat.ask(channel_read_cmd(n), f"MR00{n:02d}"))
        except CatError:
            return None

    def read_channels(self, progress=None):
        out = []
        for n in CHANNELS:
            c = self.read_channel(n)
            if c:
                out.append(c)
            if progress:
                progress(n + 1, 100)
        return out

    # -------------------------------------------------- TX-500MP: tuner, meters, CTCSS

    def tuner(self):
        """AC: {'on': ATU in (not bypass), 'tuning': a tune cycle running}, or None (not an MP)."""
        a = self._try("AC;")
        if not a or len(a) < 3 or not a[1:3].isdigit():
            return None
        return {"on": a[1] == "1", "tuning": a[2] == "1"}

    def set_tuner(self, on):
        """ATU in (True) or bypass (False)."""
        self._no_tx()
        got = self.get(f"AC0{1 if on else 0}0;AC;", "AC")
        if got[1:2] != ("1" if on else "0"):
            raise CatError(f"the tuner reads back {'on' if got[1:2] == '1' else 'bypass'}")
        return got[1:2] == "1"

    def meter(self, which):
        """RM: pick a meter (0 power, 1 SWR, 2 MIC/DIG, 3 ALC) and read it, in dots (0-30)."""
        a = self._try(f"RM{which};RM;", "RM")
        return num(a[1:5]) if a and a[:1] == str(which) else None

    def meter_now(self):
        """(which meter is showing, its dots) without changing it."""
        a = self._try("RM;")
        return (a[:1], num(a[1:5])) if a and len(a) >= 5 else (None, None)

    def out_raw(self):
        """SM0 as the radio says it, while transmitting (watts_estimate turns it into watts)."""
        return num(self._try("SM0;", "SM0"))

    def out_watts(self):
        """SM0 while transmitting: 20 = 10 W (rev. 4)."""
        sm = num(self._try("SM0;", "SM0"))
        return round(sm / 2, 1) if sm is not None else None

    SLOW_S = 1.0          # two plain queries take ~0.1 s; longer means CAT was held up by a tune (Dec 26)

    def tune(self, timeout=25.0, on_sample=None, sleep=time.sleep, clock=time.monotonic):
        """Run the ATU (it transmits a carrier at TUNE power, TP): switch it in if it's in bypass,
        start a cycle, and wait for it to finish, reading SWR and power when the radio answers.
        -> {"swr": the last SWR dots read while tuning (None: none read), "watts", "samples", "secs",
            "garbled": CAT came back as garbage or not at all while it transmitted}.

        Also seen: CAT answers held up past SLOW_S (with Mercury polling the same rigctld, the replies
        queue behind its frequency reads and come back clean, just late -- 13:24, AG7JC-3).
        What a real TX-500MP does (Dec 26, LiNK500, Hamlib 4.6.5): it answers no set command, so a
        bare AC011; leaves rigctld waiting forever -- the start goes with a query, AC011;AC;. While it
        tunes, CAT comes back as a burst of garbage, then nothing for the ~5 s of the tune, and its AC
        still says 010 (not tuning). So a tune is "seen" by AC P3 = 1, PT1, or CAT going bad -- and
        done when the radio answers cleanly again, idle. No sign at all in a few seconds: it didn't tune.
        Stops the cycle (AC010) if it runs past timeout. The meter it was showing goes back."""
        self._no_tx()
        t = self.tuner()
        if t is None:
            raise CatError("the radio doesn't answer AC -- it isn't a TX-500MP, or its CAT protocol isn't LAB599")
        tp = num(self._try("TP;"))
        if tp == 0:
            raise CatError("TUNE power is 0 (off) -- set it first")
        shown, _d = self.meter_now()
        if not t["on"]:
            self.set_tuner(True)
        start = clock()
        garbled = False
        t0 = time.monotonic()
        try:
            a = self.cat.ask("AC011;AC;", "AC")[2:]
            started = len(a) >= 3 and a[2] == "1"
        except CatError:
            started, garbled = False, True               # no clean answer: it's transmitting
        if time.monotonic() - t0 > self.SLOW_S + 1.0:         # a set+query takes ~1 s on the MP by itself
            started = True
        if self.cat.flush():
            garbled = True
        seen, samples, watts, clean_idle = started or garbled, [], None, 0
        try:
            while True:
                sleep(0.4)
                if clock() - start > timeout:
                    self._stop_tune()
                    raise CatError(f"the tuner was still going after {int(timeout)} s -- stopped it")
                t0 = time.monotonic()
                st, pt = self.tuner(), self._try("PT;")
                slow = time.monotonic() - t0 > self.SLOW_S     # answers held up: the radio was busy tuning
                if self.cat.flush():
                    garbled = seen = True
                if st is None or pt is None:              # no clean answer: still transmitting
                    garbled = seen = True
                    clean_idle = 0
                    continue
                busy = st["tuning"] or pt == "1" or slow
                if busy:
                    seen, clean_idle = True, 0
                    swr = self.meter(1)
                    w = self.out_watts()
                    if w:
                        watts = w
                    if swr is not None:
                        samples.append(swr)
                        if on_sample:
                            on_sample(swr, w)
                    continue
                clean_idle += 1
                if seen and clean_idle >= 2:
                    break
                if not seen and clock() - start > 4:
                    break                                 # no sign of a tune (or one too quick to see)
        finally:
            self.cat.flush()
            if shown in ("0", "2", "3"):
                self._try(f"RM{shown};RM;", "RM")
        # the match it ended on: the best of the last few reads, not the last that wasn't 0 -- 0 IS the
        # match (Dec 27: a tune that ended at 1.0 was logged as 26 dots, read while it was still searching)
        last = min(samples[-3:]) if samples else None
        return {"swr": last, "watts": watts, "samples": samples, "secs": round(clock() - start, 1),
                "garbled": garbled, "seen": seen}

    def _stop_tune(self):
        for _ in range(3):
            if self._try("AC010;AC;", "AC") is not None:
                return

    def ctcss(self):
        """MP, FM: (on, tone Hz) or None."""
        ct, cn = self._try("CT;"), num(self._try("CN;"))
        if ct is None:
            return None
        return ct[:1] == "1", (CTCSS[cn] if cn is not None and cn < len(CTCSS) else None)

    def set_ctcss(self, on, hz=None):
        self._no_tx()
        if hz is not None:
            n = CTCSS.index(min(CTCSS, key=lambda x: abs(x - float(hz))))
            self.set("CN", f"{n:02d}")
        return self.set("CT", bool(on))

    def write_channel(self, n, freq, mode, preatt=0):
        self._no_tx()
        got = parse_channel(self.cat.ask(channel_write_cmd(n, freq, mode, preatt) + channel_read_cmd(n),
                                         f"MR00{n:02d}"))
        if not got or got["freq"] != int(freq) or got["mode"] != str(mode):
            back = f"{got['freq'] / 1e6:.4f} MHz {MODES.get(got['mode'], '?')}" if got else "an empty channel"
            raise CatError(f"channel {n:02d}: wrote {int(freq) / 1e6:.4f} MHz {MODES.get(str(mode))}, "
                           f"the radio reads back {back}")
        return got


# ------------------------------------------------------------ channels on file (in the station backup)

def channels_file(radio):
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", radio) or "radio"
    return Path(cp.CONFIG_DIR) / "tx500" / f"{safe}-channels.json"


def save_channels(radio, channels, notes=None):
    p = channels_file(radio)
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {"radio": radio, "saved": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "channels": [{"ch": c["ch"], "freq": c["freq"], "mode": c["mode"], "preatt": c.get("preatt", 0),
                         "what": (notes or {}).get(c["ch"], c.get("what", ""))} for c in channels]}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1))
    os.replace(tmp, p)
    return p


def load_channels(radio):
    try:
        return json.loads(channels_file(radio).read_text())
    except (OSError, ValueError):
        return None
