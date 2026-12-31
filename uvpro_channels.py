"""
UV-PRO channel groups: read, edit, import, export, write -- with a backup before
every write and a read-back after it.

What the radio does (Dec 17 probes, firmware 150, all three passed on the real radio):
  * 6 groups ("regions" in the protocol) of 30 channels. The radio's screen counts
    from 1 (groups 01-06, channels 1-30); the protocol from 0. OffGrid shows 1-based.
  * It only reads or writes the channels of the group it's on: SET_REGION switches,
    and the status shows the group. Each group keeps its own selected channel (or VFO),
    so switching back puts you where you were.
  * A channel record is 25 bytes (byte 0 = slot); WRITE_RF_CH takes it whole and reads
    back the same -- except the radio keeps the "sign" bit (0x04 of byte 13) set
    whatever it's sent, so that bit belongs to the radio: OffGrid keeps what's there and
    doesn't count it in the read-back.
  * An empty slot reads as the slot number, zeros, and 0x14 in byte 13.
  * Group and channel names are 10 bytes at most.

The UV-PRO transmits on 136-174 and 400-520 MHz (checked into a dummy load, Dec 23). It is
type-accepted for none of the services there but ham (144-148, 420-450): a channel that transmits
outside the ham bands is allowed -- for emergencies, under 97.403 / 97.405 -- and the editor warns
before keeping one and again before writing it. Airband (108-136) is receive only.

Nothing here touches the radio while OffGrid has it as a TNC: the editor connects
on its own, with VHF OFF.
"""

import csv
import io
import json
import re
import socket
import struct
import time
from pathlib import Path

import benshi

GET_DEV_INFO, SET_REGION, WRITE_REGION_NAME, READ_REGION_NAME = 4, 60, 59, 73
NAME_LEN = 10
REC_LEN = 25
SIGN_BYTE, SIGN_MASK = 13, 0x04            # the radio's own bit (see above)

HAM_TX = ((144_000_000, 148_000_000), (420_000_000, 450_000_000))
TX_RANGES = ((136_000_000, 174_000_000), (400_000_000, 520_000_000))   # what the radio keys on
LICENCE_WARNING = (
    "Outside the ham bands (144-148, 420-450 MHz) your amateur licence doesn't cover transmitting, "
    "and the UV-PRO isn't certified for marine, GMRS, FRS, MURS or business radio. Transmit there only "
    "in an emergency: 47 CFR 97.403 allows any means at hand for the immediate safety of life when "
    "normal communication isn't available, and 97.405 for a station in distress.")
# Airband (108-136, AM) is receive only on the UV-PRO (its spec; Dec 23). The 136-174 / 400-520
# ranges were checked on the real radio Dec 17; airband channels are checked by the read-back
# after a write like any other.
AIR = (108_000_000, 136_000_000)
RX_RANGES = (AIR, (136_000_000, 174_000_000), (400_000_000, 520_000_000))
RANGE_TEXT = "108-174 / 400-520"


def is_air(hz):
    return AIR[0] <= hz < AIR[1]

from tones import CTCSS, DCS, parse_tone, tone_text  # noqa: E402,F401  (kept here for older callers)

HEADER = ["title", "tx_freq", "rx_freq", "tx_sub_audio(CTCSS=freq/DCS=number)",
          "rx_sub_audio(CTCSS=freq/DCS=number)", "tx_power(H/M/L)", "bandwidth(12500/25000)",
          "scan(0=OFF/1=ON)", "talk around(0=OFF/1=ON)", "pre_de_emph_bypass(0=OFF/1=ON)",
          "sign(0=OFF/1=ON)", "tx_dis(0=OFF/1=ON)", "bclo(0=OFF/1=ON)", "mute(0=OFF/1=ON)",
          "rx_modulation(0=FM/1=AM)", "tx_modulation(0=FM/1=AM)"]

# what a channel is, for the editor and the read-back (sign is the radio's)
FIELDS = ("name", "rx_hz", "tx_hz", "tx_tone", "rx_tone", "power", "wide", "scan", "talk_around",
          "emph_bypass", "rx_only", "mute", "am")

_g, _p = benshi._get, benshi._put


class Refused(Exception):
    pass


# ------------------------------------------------------------------ records

def empty_record(slot):
    b = bytearray(REC_LEN)
    b[0] = slot
    b[13] = 0x14
    return bytes(b)


def is_empty(rec):
    return not _g(rec, 42, 30)


def decode(rec):
    """25-byte record -> channel dict (None for an empty slot)."""
    if is_empty(rec):
        return None
    name = rec[15:25].split(b"\0")[0]
    try:
        name = name.decode("utf-8").strip()
    except UnicodeDecodeError:
        name = name.decode("gbk", "replace").strip()
    return {"name": name, "rx_hz": _g(rec, 42, 30), "tx_hz": _g(rec, 10, 30),
            "tx_tone": _g(rec, 72, 16), "rx_tone": _g(rec, 88, 16),
            "power": "H" if _g(rec, 105, 1) else "M" if _g(rec, 110, 1) else "L",
            "wide": bool(_g(rec, 107, 1)), "scan": bool(_g(rec, 104, 1)), "talk_around": bool(_g(rec, 106, 1)),
            "emph_bypass": bool(_g(rec, 108, 1)), "rx_only": bool(_g(rec, 111, 1)), "mute": bool(_g(rec, 115, 1)),
            "am": _g(rec, 40, 2) == 1}


def encode(ch, slot, base=None):
    """Channel dict -> record for SLOT, starting from BASE (what the slot holds now) so the
    bits OffGrid doesn't edit (fixed_*, sign, padding) stay as the radio had them."""
    if ch is None:
        return empty_record(slot)
    b = bytes(base) if base and len(base) == REC_LEN and not is_empty(base) else empty_record(slot)
    b = bytes([slot]) + b[1:]
    am = 1 if ch.get("am") else 0
    for start, n, v in ((8, 2, am), (10, 30, ch["tx_hz"]), (40, 2, am), (42, 30, ch["rx_hz"]),
                        (72, 16, ch.get("tx_tone") or 0), (88, 16, ch.get("rx_tone") or 0),
                        (104, 1, ch.get("scan")), (105, 1, ch.get("power") == "H"),
                        (106, 1, ch.get("talk_around")), (107, 1, ch.get("wide")),
                        (108, 1, ch.get("emph_bypass")), (110, 1, ch.get("power") == "M"),
                        (111, 1, ch.get("rx_only")), (115, 1, ch.get("mute"))):
        b = _p(b, start, n, int(bool(v)) if n == 1 else int(v))
    b = bytearray(b)
    b[15:25] = ch.get("name", "").encode("utf-8")[:NAME_LEN].ljust(NAME_LEN, b"\0")
    return bytes(b)


def same(a, b):
    """Two records hold the same channel (the radio's sign bit doesn't count)."""
    da, db = decode(a), decode(b)
    if da is None or db is None:
        return da is None and db is None
    return all(da[k] == db[k] for k in FIELDS)


# ------------------------------------------------------------------ text

def clean_name(text):
    """What the radio can hold: ASCII, 10 letters, no spaces at the ends."""
    return str(text).strip().encode("ascii", "replace").decode()[:NAME_LEN].strip()


def parse_hz(text):
    t = str(text).strip()
    if not t:
        return 0
    v = float(t)
    return int(round(v * 1e6)) if v < 10_000 else int(round(v))


def can_tx(hz):
    """Inside the ham bands: transmitting there is routine."""
    return any(lo <= hz <= hi for lo, hi in HAM_TX)


def radio_can_tx(hz):
    return any(lo <= hz <= hi for lo, hi in TX_RANGES)


def off_ham_tx(ch):
    """A channel that transmits outside the ham bands (emergency use only)."""
    return bool(ch) and not ch.get("rx_only") and not can_tx(ch.get("tx_hz") or ch.get("rx_hz") or 0)


def check(ch):
    """-> (channel fixed up, [notes]). Raises ValueError when it can't be a channel."""
    ch = dict(ch)
    notes = []
    if not ch.get("rx_hz"):
        raise ValueError("no receive frequency")
    if not any(lo <= ch["rx_hz"] <= hi for lo, hi in RX_RANGES):
        raise ValueError(f"{ch['rx_hz'] / 1e6:.4f} MHz is outside {RANGE_TEXT}")
    if is_air(ch["rx_hz"]):
        # airband: AM, listen only, no tones
        if not (ch.get("am") and ch.get("rx_only")):
            notes.append("airband: AM, receive only")
        ch.update(am=True, rx_only=True, tx_hz=ch["rx_hz"], tx_tone=0, rx_tone=0)
    if not ch.get("tx_hz"):
        ch["tx_hz"] = ch["rx_hz"]
    if not any(lo <= ch["tx_hz"] <= hi for lo, hi in RX_RANGES):
        raise ValueError(f"TX {ch['tx_hz'] / 1e6:.4f} MHz is outside {RANGE_TEXT}")
    if not ch.get("rx_only") and not radio_can_tx(ch["tx_hz"]):
        ch["rx_only"] = True
        notes.append("RX only (the radio can't transmit there)")
    elif not ch.get("rx_only") and not can_tx(ch["tx_hz"]):
        notes.append("transmits outside the ham bands: emergency use only")
    raw = (ch.get("name") or "").strip()
    name = clean_name(raw)
    if name != raw:
        notes.append(f"name cut to '{name}'")
    ch["name"] = name
    ch.setdefault("power", "L")
    ch["rx_only"] = bool(ch.get("rx_only"))
    if ch["power"] not in ("L", "M", "H"):
        raise ValueError(f"power '{ch['power']}' (L, M or H)")
    return ch, notes


def describe(ch):
    if ch is None:
        return "empty"
    parts = [f"{ch['rx_hz'] / 1e6:.4f}"]
    if ch["tx_hz"] != ch["rx_hz"]:
        off = (ch["tx_hz"] - ch["rx_hz"]) / 1e6
        parts[0] += f" ({'+' if off > 0 else ''}{off:.3f})"
    if ch.get("tx_tone") or ch.get("rx_tone"):
        parts.append(f"tone {tone_text(ch.get('tx_tone')) or '-'}/{tone_text(ch.get('rx_tone')) or '-'}")
    parts.append("RX only" if ch.get("rx_only") else ch.get("power", "L") + (" ⚠ non-ham TX" if off_ham_tx(ch) else ""))
    parts.append("wide" if ch.get("wide") else "narrow")
    if ch.get("am"):
        parts.append("AM")
    if ch.get("scan"):
        parts.append("scan")
    return " · ".join(parts)


# ------------------------------------------------------------------ CSV (the radio's own layout)

def _col(header, *keys):
    for i, h in enumerate(header):
        h = h.strip().lower()
        if any(h.startswith(k) for k in keys):
            return i
    return None


def from_csv(text):
    """-> (channels, problems). problems: [(row number, what)]; rows with problems are left out."""
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    if not rows:
        return [], [(0, "the file is empty")]
    head = rows[0]
    c = {k: _col(head, *keys) for k, keys in {
        "name": ("title", "name"), "tx": ("tx_freq",), "rx": ("rx_freq",), "txt": ("tx_sub",),
        "rxt": ("rx_sub",), "pwr": ("tx_power",), "bw": ("bandwidth",), "scan": ("scan",),
        "ta": ("talk",), "emph": ("pre_de",), "txdis": ("tx_dis",), "mute": ("mute",), "rxmod": ("rx_mod",)}.items()}
    if c["rx"] is None:
        return [], [(1, "no rx_freq column -- is this the radio's CSV?")]

    def cell(row, k, default=""):
        i = c[k]
        return row[i].strip() if i is not None and i < len(row) else default

    def flag(row, k):
        return cell(row, k, "0") in ("1", "on", "ON", "yes", "true")

    out, problems = [], []
    for n, row in enumerate(rows[1:], 2):
        if not any(x.strip() for x in row):
            continue
        try:
            ch = {"name": cell(row, "name"), "rx_hz": parse_hz(cell(row, "rx")), "tx_hz": parse_hz(cell(row, "tx")),
                  "tx_tone": parse_tone(cell(row, "txt")), "rx_tone": parse_tone(cell(row, "rxt")),
                  "power": (cell(row, "pwr", "L") or "L").upper()[:1],
                  "wide": cell(row, "bw", "25000") not in ("12500", "12.5", "N", "narrow"),
                  "scan": flag(row, "scan"), "talk_around": flag(row, "ta"), "emph_bypass": flag(row, "emph"),
                  "rx_only": flag(row, "txdis"), "mute": flag(row, "mute"), "am": cell(row, "rxmod", "0") == "1"}
            ch, notes = check(ch)
            out.append(ch)
            for x in notes:
                problems.append((n, f"{ch['name'] or 'row'}: {x}"))
        except ValueError as e:
            problems.append((n, f"left out: {e}"))
    return out, problems


def to_csv(channels):
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    w.writerow(HEADER)
    for ch in channels:
        if ch is None:
            continue
        t = lambda v: "0" if not v else (str(v) if v < 6700 else f"{v / 100:.1f}")  # noqa: E731
        w.writerow([ch["name"], ch["tx_hz"], ch["rx_hz"], t(ch.get("tx_tone")), t(ch.get("rx_tone")),
                    ch.get("power", "L"), 25000 if ch.get("wide") else 12500, int(bool(ch.get("scan"))),
                    int(bool(ch.get("talk_around"))), int(bool(ch.get("emph_bypass"))), 0,
                    int(bool(ch.get("rx_only"))), 0, int(bool(ch.get("mute"))), int(bool(ch.get("am"))),
                    int(bool(ch.get("am")))])
    return f.getvalue()


def split(channels, per):
    """A list longer than a group -> groups of PER, in order."""
    return [channels[i:i + per] for i in range(0, len(channels), per)] or [[]]


# ------------------------------------------------------------------ tags (APRS / MESH channel)
# OffGrid's, not the radio's (it has nowhere to keep one): config.json vhf.uvpro_tags =
# {"aprs": {"group", "slot", "name", "rx_hz"}, "mesh": {...}}, 0-based group and slot.
# TUNE puts the radio on the tagged memory; rx_hz catches a channel that moved.

TAGS = ("APRS", "MESH")


def tags(cfg):
    return (cfg.get("vhf") or {}).get("uvpro_tags") or {}


def tag_of(cfg, what):
    t = tags(cfg).get(str(what).lower())
    return t if t and "group" in t and "slot" in t and t.get("rx_hz") else None


def tag_at(cfg, group, slot):
    """Which tag (APRS / MESH) points at GROUP/SLOT, or None."""
    for what in TAGS:
        t = tag_of(cfg, what)
        if t and t["group"] == group and t["slot"] == slot:
            return what
    return None


def set_tag(cfg, what, group, slot, ch):
    """Tag GROUP/SLOT as WHAT (or what=None: clear whatever tag is there). -> changed?"""
    t = cfg.setdefault("vhf", {}).setdefault("uvpro_tags", {})
    before = json.dumps(t, sort_keys=True)
    for k in list(t):
        if t[k].get("group") == group and t[k].get("slot") == slot and (what is None or k != what.lower()):
            del t[k]
    if what:
        t[what.lower()] = {"group": group, "slot": slot, "name": (ch or {}).get("name", ""),
                           "rx_hz": (ch or {}).get("rx_hz", 0)}
    return json.dumps(t, sort_keys=True) != before


def follow_tags(cfg, group, channels):
    """After GROUP was written (CHANNELS: what's in each slot now): a tag whose slot no longer
    holds its channel follows it to the slot that does (same frequency and name), else it's
    dropped. -> [notes]"""
    notes = []
    t = (cfg.get("vhf") or {}).get("uvpro_tags") or {}
    for k in list(t):
        tg = t[k]
        if tg.get("group") != group:
            continue
        here = channels[tg["slot"]] if tg["slot"] < len(channels) else None
        if here and here["rx_hz"] == tg.get("rx_hz"):
            tg["name"] = here["name"]
            continue
        moved = next((i for i, c in enumerate(channels) if c and c["rx_hz"] == tg.get("rx_hz")
                      and c["name"] == tg.get("name")), None)
        if moved is not None:
            tg["slot"] = moved
            notes.append(f"{k.upper()} channel moved to {group + 1:02d}-{moved + 1}; the tag followed it")
        else:
            del t[k]
            notes.append(f"the {k.upper()} channel ({group + 1:02d}-{tg['slot'] + 1}) isn't there any more -- "
                         f"tag it again")
    return notes


# ------------------------------------------------------------------ groups made from a plan
# config.json vhf.uvpro_plans = {plan name: {"group", "sig", "nets": {net name: [slot, rx_hz]}}}:
# which group a plan was written to, what it looked like then (comm_plans.uv_sig), and where each
# net is -- so net TUNE picks the memory and the editor can say a group is behind its plan.

def plan_links(cfg):
    return (cfg.get("vhf") or {}).get("uvpro_plans") or {}


def plan_slot(cfg, plan, net, ch=None):
    """(group, slot) of a plan's net on the radio, when the plan was written to a group and that
    slot still holds the net's frequency -- else None (TUNE uses the VFO)."""
    link = plan_links(cfg).get(plan)
    if not link:
        return None
    at = (link.get("nets") or {}).get(net)
    if not at:
        return None
    slot, rx = at
    if ch is not None and rx != ch["rx_hz"]:
        return None
    return int(link["group"]), int(slot)


def set_plan_link(cfg, plan, group, sig, nets):
    """nets: {net name: [slot, rx_hz]}. One group per plan: any other plan on that group is dropped."""
    links = cfg.setdefault("vhf", {}).setdefault("uvpro_plans", {})
    for k in [k for k, v in links.items() if v.get("group") == group and k != plan]:
        del links[k]
    links[plan] = {"group": group, "sig": sig, "nets": nets, "written": int(time.time())}


def check_plan_links(cfg, group, channels):
    """GROUP was written by hand (not from its plan): drop a plan link whose nets aren't where it
    says any more. -> the plan names dropped."""
    gone = []
    links = (cfg.get("vhf") or {}).get("uvpro_plans") or {}
    for k in list(links):
        v = links[k]
        if v.get("group") != group:
            continue
        for slot, rx in (v.get("nets") or {}).values():
            here = channels[slot] if slot < len(channels) else None
            if not here or here["rx_hz"] != rx:
                del links[k]
                gone.append(k)
                break
    return gone


# ------------------------------------------------------------------ channel lists

# Built-in lists, and lists saved from a group. A list fills a group in the editor like an import
# (look it over, then Write to radio). FRS, GMRS and WX are receive only: outside the ham
# bands the UV-PRO doesn't transmit (check() marks them).
FRS_GMRS_MHZ = ([462.5625 + 0.025 * i for i in range(7)]          # 1-7   (FRS + GMRS, shared)
                + [467.5625 + 0.025 * i for i in range(7)]         # 8-14  (FRS only, narrow)
                + [462.5500 + 0.025 * i for i in range(8)])        # 15-22 (FRS + GMRS, shared)
NOAA_WX_MHZ = (162.550, 162.400, 162.475, 162.425, 162.450, 162.500, 162.525)


def _listen(name, mhz, wide):
    ch, _notes = check({"name": name, "rx_hz": int(round(mhz * 1e6)), "tx_hz": 0, "tx_tone": 0, "rx_tone": 0,
                        "power": "L", "wide": wide, "scan": True, "talk_around": False, "emph_bypass": False,
                        "rx_only": True, "mute": False, "am": False})
    return ch


def _frs():
    # FRS is 12.5 kHz on all 22 channels since 2017.
    return [_listen(f"FRS {n}", f, False) for n, f in enumerate(FRS_GMRS_MHZ, 1)]


def _gmrs():
    # GMRS on 1-7 and 15-22 is 20 kHz (wide); 8-14 are 12.5 kHz. A wide filter still hears a
    # narrow signal; a narrow one clips a wide one.
    return [_listen(f"GMRS {n}", f, not 8 <= n <= 14) for n, f in enumerate(FRS_GMRS_MHZ, 1)]


def _noaa():
    return [_listen(f"WX {n}", f, True) for n, f in enumerate(NOAA_WX_MHZ, 1)]


# Marine VHF (simplex: the ship side transmits and receives on the same frequency). 25 kHz FM.
MARINE = (("16", 156.800), ("9", 156.450), ("13", 156.650), ("22A", 157.100), ("6", 156.300),
          ("12", 156.600), ("14", 156.700), ("66A", 156.325), ("68", 156.425), ("69", 156.475),
          ("71", 156.575), ("72", 156.625), ("77", 156.875), ("80A", 157.025))


def _marine():
    return [_listen(f"MAR {ch}", f, True) for ch, f in MARINE]


# Airband everywhere in the US (AM).
AIR_NATIONAL = (("GUARD", 121.500), ("SAR", 123.100), ("AIR-AIR", 122.750), ("AIR-AIR 2", 123.450),
                ("MULTICOM", 122.900), ("HELO", 123.025), ("FSS", 122.200))


def _air(pairs):
    return [_listen(n, f, True) for n, f in pairs]


MURS = ((151.820, False), (151.880, False), (151.940, False), (154.570, True), (154.600, True))


def _murs():
    return [_listen(f"MURS {n}", f, wide) for n, (f, wide) in enumerate(MURS, 1)]


def _space():
    return [_listen("ISS VOICE", 145.800, False), _listen("ISS APRS", 145.825, False)]


# San Diego (FAA chart supplement, Nov 26 2026 cycle -- check before relying on it: airport
# frequencies change), and the bay's own marine channels.
AIR_SAN_DIEGO = (("SAN TWR", 118.300), ("SAN GND", 123.900), ("SAN CLR", 125.900), ("SAN ATIS", 134.800),
                 ("SOCAL W", 119.600), ("SOCAL E", 124.350), ("SOCAL DEP", 125.150),
                 ("MYF TWR", 119.200), ("MYF TWR 2", 125.700), ("MYF GND", 118.225), ("MYF ATIS", 126.900),
                 ("SEE TWR", 120.700), ("SEE GND", 121.700), ("SEE ATIS", 125.450),
                 ("SDM TWR", 128.250), ("SDM GND", 124.400), ("SDM ATIS", 132.350),
                 ("CRQ TWR", 118.600), ("CRQ GND", 121.800), ("CRQ ATIS", 120.150),
                 ("SD RADIO", 122.200), ("GUARD", 121.500))
MARINE_SAN_DIEGO = (("16", 156.800), ("22A", 157.100), ("12", 156.600), ("13", 156.650))   # USCG / Navy port ops


def _san_diego():
    return _air(AIR_SAN_DIEGO) + [_listen(f"MAR {ch}", f, True) for ch, f in MARINE_SAN_DIEGO]


def _talk(name, mhz, wide, tone=0):
    ch, _notes = check({"name": name, "rx_hz": int(round(mhz * 1e6)), "tx_hz": 0, "tx_tone": tone, "rx_tone": 0,
                        "power": "H", "wide": wide, "scan": True, "talk_around": False, "emph_bypass": False,
                        "rx_only": False, "mute": False, "am": False})
    return ch


def _emergency():
    """The one built-in list that transmits off the ham bands -- for 97.403 / 97.405 use only.
    The ham calling frequencies first: those are routine to use."""
    return [_talk("2M CALL", 146.520, True), _talk("70CM CALL", 446.000, True),
            _talk("MAR 16", 156.800, True), _talk("MAR 22A", 157.100, True),
            _talk("GMRS 20", 462.675, True), _talk("FRS 3", 462.6125, False),
            _talk("MURS 1", 151.820, False),
            _listen("WX 1", 162.550, True), _listen("WX 2", 162.400, True),
            _listen("GUARD", 121.500, True)]


# name: (channels, what it is, the group name it gives -- 10 letters)
STOCK = {"Emergency": (_emergency, "2 m / 70 cm calling, marine 16 / 22A, GMRS 20, FRS 3, MURS 1 -- these "
                       "transmit (outside the ham bands: emergencies only) -- plus weather and air guard "
                       "to listen", "EMERGENCY"),
         "FRS": (_frs, "FRS channels 1-22, narrow, receive only", "FRS"),
         "GMRS": (_gmrs, "GMRS channels 1-22 (repeater outputs are 15-22), receive only", "GMRS"),
         "WX": (_noaa, "NOAA weather radio WX 1-7, receive only", "WX"),
         "Marine": (_marine, "Marine VHF: 16, 9, 13, 22A and the common working channels, receive only",
                    "MARINE"),
         "Air": (lambda: _air(AIR_NATIONAL),
                 "Airband (AM): guard 121.5, SAR, air-to-air, MULTICOM, helicopters, FSS, receive only", "AIR"),
         "MURS": (_murs, "MURS 1-5, receive only", "MURS"),
         "Space": (_space, "ISS voice downlink and ISS APRS, receive only", "SPACE"),
         "San Diego": (_san_diego, "San Diego airports (SAN, MYF, SEE, SDM, CRQ), SoCal approach, guard, "
                       "and the bay's marine 16 / 22A / 12 / 13, receive only", "SAN DIEGO")}


def list_group_name(name):
    return STOCK[name][2] if name in STOCK else clean_name(name)


def lists_dir():
    import config as cfgmod
    return cfgmod.CONFIG_DIR / "uvpro-lists"


def _list_path(name, folder=None):
    stem = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "list"
    return Path(folder or lists_dir()) / f"{stem}.json"


def stock_name(name):
    """The built-in list NAME means (any case, or its group name: 'SAN DIEGO'), else None."""
    n = str(name).strip().lower()
    for k, (_fn, _what, group) in STOCK.items():
        if n in (k.lower(), group.lower()):
            return k
    return None


def channel_lists(folder=None):
    """[(name, what, channels, kind)] -- kind 'built-in', 'edited' (a built-in list saved over with
    the station's own edits) or 'saved'. The built-in lists first, in order, then the saved ones."""
    saved, edited = [], {}
    for p in sorted(Path(folder or lists_dir()).glob("*.json")):
        try:
            name, chans = load_list(p)
        except (OSError, ValueError, KeyError):
            continue
        if stock_name(name):
            edited[stock_name(name)] = chans
        else:
            saved.append((name, f"{len(chans)} channels, saved", chans, "saved"))
    out = []
    for name, (fn, what, _g) in STOCK.items():
        if name in edited:
            out.append((name, f"{len(edited[name])} channels -- your edits of the built-in list "
                              "(Delete list brings the original back)", edited[name], "edited"))
        else:
            out.append((name, what, fn(), "built-in"))
    return out + sorted(saved, key=lambda x: x[0].lower())


def save_list(name, channels, folder=None):
    """Save a group's channels (empties dropped) under NAME; a list of that name is replaced.
    A built-in list's name saves the station's own edits of it, which then stand in for it."""
    name = str(name).strip()
    if not name:
        raise ValueError("a list needs a name")
    name = stock_name(name) or name
    chans = [{k: c[k] for k in FIELDS} for c in channels if c]
    if not chans:
        raise ValueError("the group is empty")
    path = _list_path(name, folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"name": name, "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "channels": chans}, indent=1))
    return path


def load_list(path):
    """-> (name, [channels]) with each channel checked; ones that aren't channels are dropped."""
    d = json.loads(Path(path).read_text())
    chans = []
    for c in d["channels"]:
        try:
            chans.append(check(c)[0])
        except (ValueError, KeyError, TypeError):
            continue
    return d.get("name") or Path(path).stem, chans


def delete_list(name, folder=None):
    """Delete a saved list. For a built-in list this drops the station's edits (the original comes
    back); a built-in list with no edits can't be deleted."""
    path = _list_path(stock_name(name) or name, folder)
    if stock_name(name) and not path.exists():
        raise ValueError(f"'{name}' is a built-in list with no edits to drop")
    path.unlink(missing_ok=True)


# ------------------------------------------------------------------ backups

def backup_dir():
    import config as cfgmod
    return cfgmod.CONFIG_DIR / "uvpro-backups"


def save_backup(folder, group, name, records):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"group-{group + 1:02d}" + (f"-{re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-')}" if name else "")
    (folder / f"{stem}.json").write_text(json.dumps(
        {"group": group, "group_name": name, "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
         "records": [r.hex() for r in records]}, indent=1))
    (folder / f"{stem}.csv").write_text(to_csv([decode(r) for r in records]))
    return folder / f"{stem}.json"


def load_backup(path):
    """-> (group, name, channels as dicts/None per slot)."""
    d = json.loads(Path(path).read_text())
    recs = [bytes.fromhex(h) for h in d["records"]]
    return d.get("group"), d.get("group_name") or "", [decode(r) for r in recs]


# ------------------------------------------------------------------ the radio

class Link:
    """One command at a time over the radio's KISS channel (no KISS traffic: VHF is OFF)."""

    def __init__(self, sock, timeout=3.0):
        self.s, self.buf, self.timeout = sock, b"", timeout
        self.s.settimeout(0.3)

    def _frames(self):
        while True:
            i = self.buf.find(b"\xff\x01")
            if i < 0:
                self.buf = b""
                return
            n = benshi.gaia_len(self.buf, i)
            if not n or i + n > len(self.buf):
                self.buf = self.buf[i:]
                return
            frame, self.buf = self.buf[i:i + n], self.buf[i + n:]
            try:
                yield benshi.parse(frame)
            except (struct.error, IndexError, ValueError):
                continue

    def ask(self, cmd, body=b"", match=None):
        self.s.sendall(benshi.gaia(benshi.message(cmd, body)))
        end = time.time() + self.timeout
        while time.time() < end:
            try:
                got = self.s.recv(4096)
                if not got:
                    raise OSError("the radio closed the link")
                self.buf += got
            except socket.timeout:
                pass
            for _group, c, reply, data in self._frames():
                if c == cmd and reply and (match is None or match(data)):
                    return data
        raise TimeoutError("the radio didn't answer")

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


class SharedLink:
    """The editor over the link VHF already has (APRS / MESH on, their sending held): the same
    ask() as Link, through the running benshi.UvPro. close() leaves the link up -- it's VHF's."""

    def __init__(self, up, tries=3):
        self.up, self.tries = up, tries

    def ask(self, cmd, body=b"", match=None):
        for _ in range(self.tries):
            data = self.up.ask(cmd, body)
            if match is None or match(data):
                return data
        raise TimeoutError("the radio didn't answer")

    def close(self):
        pass


class Session:
    """The editor's time with the radio: knows the groups, reads them, writes them, and
    puts the radio back on the group it started on when done."""

    def __init__(self, link, log=lambda m: None):
        self.link, self.log = link, log
        self.groups = self.per = 0
        self.start = self.now = None
        self.names = {}

    def open(self):
        info = self.link.ask(GET_DEV_INFO, b"\x03")
        if not info or info[0] != 0 or len(info) < 10:
            raise Refused("the radio didn't say how many channel groups it has")
        d = info[1:]
        self.groups, self.per = _g(d, 54, 6), _g(d, 64, 8)
        if not (1 <= self.groups <= 32 and 1 <= self.per <= 64):
            raise Refused(f"the radio says {self.groups} groups of {self.per} -- not what OffGrid knows")
        self.start = self.now = self.group_now()
        for i in range(self.groups):
            self.names[i] = self.read_name(i)
        return self

    def group_now(self):
        st = self.link.ask(benshi.GET_HT_STATUS)
        if not st or st[0] != 0 or len(st) < 4:
            raise Refused("the radio didn't send its status")
        return _g(st[1:], 20, 6)

    def read_name(self, i):
        nb = self.link.ask(READ_REGION_NAME, bytes([i]), match=lambda d: len(d) > 1 and d[1] == i)
        if not nb or nb[0] != 0:
            return ""
        raw = nb[2:2 + NAME_LEN].split(b"\0")[0]
        try:
            return raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            return raw.decode("gbk", "replace").strip()

    def switch(self, grp):
        if grp == self.now:
            return
        ans = self.link.ask(SET_REGION, bytes([grp]))
        if not ans or ans[0] != 0:
            raise Refused(f"the radio wouldn't go to group {grp + 1:02d}")
        end = time.time() + 5
        while time.time() < end:
            if self.group_now() == grp:
                self.now = grp
                return
            time.sleep(0.3)
        raise Refused(f"the radio didn't show group {grp + 1:02d}")

    def read_slot(self, i):
        rec = self.link.ask(benshi.READ_RF_CH, bytes([i]), match=lambda d: len(d) > 1 and d[1] == i)
        if not rec or rec[0] != 0 or len(rec) < 1 + REC_LEN:
            raise Refused(f"the radio didn't send channel {i + 1}")
        return bytes(rec[1:1 + REC_LEN])

    def read_group(self, grp):
        self.switch(grp)
        return [self.read_slot(i) for i in range(self.per)]

    def write_group(self, grp, wanted, name=None, folder=None, progress=lambda done, total: None):
        """WANTED: a channel dict or None (empty) for each slot -- or fewer, the rest empty.
        Backs the group up first, writes only the slots that change, reads each back.
        -> {"written": n, "same": n, "backup": path, "problems": [...]}"""
        wanted = list(wanted)[:self.per] + [None] * max(0, self.per - len(wanted))
        before = self.read_group(grp)
        folder = folder or (backup_dir() / time.strftime("%Y-%m-%d_%H%M%S"))
        path = save_backup(folder, grp, self.names.get(grp, ""), before)
        self.log(f"[uvpro] group {grp + 1:02d} backed up: {path}")
        todo = [(i, encode(w, i, before[i])) for i, w in enumerate(wanted) if not same(before[i], encode(w, i, before[i]))]
        problems, written = [], 0
        for k, (i, rec) in enumerate(todo):
            progress(k, len(todo))
            ans = self.link.ask(benshi.WRITE_RF_CH, rec)
            if not ans or ans[0] != 0:
                problems.append(f"channel {i + 1}: the radio didn't take it")
                continue
            back = self.read_slot(i)
            if not same(back, rec):
                problems.append(f"channel {i + 1}: reads back different")
                continue
            written += 1
        progress(len(todo), len(todo))
        if name is not None and name != self.names.get(grp, ""):
            try:
                self.rename(grp, name)
            except Refused as e:
                problems.append(str(e))
        return {"written": written, "same": self.per - len(todo), "backup": str(path), "problems": problems}

    def rename(self, grp, name):
        raw = clean_name(name).encode()
        ans = self.link.ask(WRITE_REGION_NAME, bytes([grp]) + raw.ljust(NAME_LEN, b"\0"))
        if not ans or ans[0] != 0:
            raise Refused(f"group {grp + 1:02d}: the radio didn't take the name")
        got = self.read_name(grp)
        if got != raw.decode():
            raise Refused(f"group {grp + 1:02d}: the name reads back as '{got}'")
        self.names[grp] = got

    def finish(self):
        """Back to the group the radio was on when the editor connected."""
        try:
            if self.start is not None and self.now != self.start:
                self.switch(self.start)
        finally:
            self.link.close()
