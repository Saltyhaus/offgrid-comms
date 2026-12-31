"""
Every station position this computer knows, in one list, for the Map page.

Sources:
  hf    a position in an HF mail header (lat:/lon:, and acc: in metres when
        the sender's GPS said how good its fix was)
  aprs  the last position heard from a station on VHF (aprs.Store.heard)
  me    this station's own GPS (gpsd, via the Systems page's reading)

One entry per callsign: the newest position wins, and 'heard' lists every
source it came from. Positions only ever come IN here; nothing in this
module sends anything, and an HF position is never handed to APRS.
"""

import math
import time
from datetime import datetime

AGES = [("1h", "1 H", 3600), ("6h", "6 H", 6 * 3600), ("24h", "24 H", 24 * 3600)]
SOURCES = [("all", "ALL"), ("hf", "HF"), ("aprs", "VHF")]
STALE_S = 3600                 # older than this: drawn faded
RINGS_KM = [0.25, 0.5, 1, 2, 5, 10, 20, 25, 50, 75, 100, 150, 200, 250, 500, 1000, 2500]
NICE_KM = [0.1, 0.25, 0.5, 1, 2, 5, 10, 25, 50, 100, 250, 500, 1000, 2500]


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def valid(lat, lon):
    return lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 \
        and not (lat == 0 and lon == 0)


def distance_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def bearing_deg(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    x = math.sin(lo2 - lo1) * math.cos(la2)
    y = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def grid(lat, lon):
    from gps_clock import maidenhead
    return maidenhead(lat, lon, 6)


def from_hf(msgs):
    """[{call, lat, lon, acc, t, src}] from HF mail (hf_mail.inbox dicts), newest per callsign."""
    out = {}
    for m in msgs:
        call = (m.get("callsign") or "").upper()
        lat, lon = _f(m.get("lat")), _f(m.get("lon"))
        if not call or not valid(lat, lon):
            continue
        t = m.get("time")
        t = t.timestamp() if isinstance(t, datetime) else _f(t) or 0
        if call in out and out[call]["t"] >= t:
            continue
        acc = _f(m.get("acc"))
        out[call] = {"call": call, "lat": lat, "lon": lon, "acc": acc, "t": t, "src": "hf"}
    return list(out.values())


def from_aprs(heard):
    """From aprs.Store.heard ({call: {pos, t, ...}})."""
    out = []
    for call, h in (heard or {}).items():
        pos = h.get("pos")
        if not pos or len(pos) != 2:
            continue
        lat, lon = _f(pos[0]), _f(pos[1])
        if not valid(lat, lon):
            continue
        out.append({"call": call.upper(), "lat": lat, "lon": lon, "acc": None, "t": _f(h.get("t")) or 0,
                    "src": "aprs"})
    return out


def me_from_gps(call, g, now=None):
    """This station, from the Systems page's gpsd reading, or None without a fix."""
    g = g or {}
    if g.get("fix", 2) < 2:
        return None
    lat, lon = _f(g.get("lat")), _f(g.get("lon"))
    if not valid(lat, lon):
        return None
    return {"call": (call or "ME").upper(), "lat": lat, "lon": lon, "acc": _f(g.get("acc")),
            "t": now or time.time(), "src": "me"}


def merge(*lists):
    """One entry per callsign: the newest position, with 'heard' = every source seen."""
    by = {}
    for lst in lists:
        for p in lst or []:
            cur = by.get(p["call"])
            if cur is None:
                by[p["call"]] = dict(p, heard=[p["src"]])
                continue
            srcs = cur["heard"] + ([p["src"]] if p["src"] not in cur["heard"] else [])
            if p["src"] == "me" or (cur["src"] != "me" and p["t"] > cur["t"]):
                by[p["call"]] = dict(p, heard=srcs)
            else:
                cur["heard"] = srcs
    return list(by.values())


def measure(stations, here):
    """Adds km, brg (degrees) and grid to each; from 'here' (lat, lon) when there is one."""
    for s in stations:
        s["grid"] = grid(s["lat"], s["lon"])
        if here and s["src"] != "me":
            s["km"] = distance_km(here, (s["lat"], s["lon"]))
            s["brg"] = bearing_deg(here, (s["lat"], s["lon"]))
        else:
            s["km"] = s["brg"] = None
    return stations


def shown(stations, age_s, source="all", now=None):
    """The ones the Map page draws: young enough, from the chosen source (this station always)."""
    now = now or time.time()
    out = []
    for s in stations:
        if s["src"] == "me":
            out.append(s)
            continue
        if now - s["t"] > age_s:
            continue
        if source != "all" and source not in s.get("heard", [s["src"]]):
            continue
        out.append(s)
    me = [s for s in out if s["src"] == "me"]
    rest = sorted((s for s in out if s["src"] != "me"), key=lambda s: -s["t"])
    return me + rest


def fit_scale(max_km):
    """The plot's edge: the next scale step that takes in the farthest station with a little room."""
    want = max(0.25, (max_km or 0) * 1.08)
    return next((r for r in RINGS_KM if r >= want), RINGS_KM[-1])


def rings_for(outer_km):
    """Up to four round-number rings inside the edge, the outer one at or near it."""
    inside = [r for r in NICE_KM if r <= outer_km * 1.001]
    if not inside:
        return [outer_km]
    picked = inside[-4:]
    if outer_km - picked[-1] > outer_km * 0.2:      # a round ring well inside: mark the edge too
        picked = picked[-3:] + [outer_km]
    return picked


def zoom(outer_km, step):
    """The next scale in (step -1) or out (+1)."""
    if outer_km not in RINGS_KM:
        outer_km = next((r for r in RINGS_KM if r >= outer_km), RINGS_KM[-1])
    i = max(0, min(len(RINGS_KM) - 1, RINGS_KM.index(outer_km) + step))
    return RINGS_KM[i]


def age_text(seconds):
    s = max(0, int(seconds))
    if s < 90:
        return "now"
    if s < 3600:
        return f"{s // 60} min"
    if s < 48 * 3600:
        return f"{s // 3600} h"
    return f"{s // 86400} d"


def dist_text(km):
    if km is None:
        return ""
    return f"{km * 1000:.0f} m" if km < 1 else f"{km:.1f} km" if km < 10 else f"{km:.0f} km"


def compass(deg):
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) // 45) % 8]


def destination(lat, lon, brg_deg, km):
    """The point km away from (lat, lon) on bearing brg_deg."""
    d = km / 6371.0
    b = math.radians(brg_deg)
    la1, lo1 = math.radians(lat), math.radians(lon)
    la2 = math.asin(math.sin(la1) * math.cos(d) + math.cos(la1) * math.sin(d) * math.cos(b))
    lo2 = lo1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(la1), math.cos(d) - math.sin(la1) * math.sin(la2))
    return math.degrees(la2), (math.degrees(lo2) + 540) % 360 - 180
