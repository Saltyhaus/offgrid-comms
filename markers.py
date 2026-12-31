"""
Map markers: points you place (Meet here, Hazard, Water / fuel, Camp, Note),
and ones other stations share with you.

Kept on this computer in markers.json. A marker only goes on the air when
you SHARE it: then it's an HF mail with its own header lines, so it's never
mistaken for the sender's position (lat:/lon: stay for that):

    mark: meet
    mark-id: AG7JC-2-17332700004F1A
    mark-name: Trailhead lot
    mark-lat: 32.71000
    mark-lon: -117.16000
    mark-exp: 1733356400            (unix time; absent = keep)

    MARK Meet here: Trailhead lot 32.71000,-117.16000 -- North end by the gate. Until 14:32Z 04 Dec

A forwarded position ("where AG7JC-3 was") is the same idea:

    pos-of: AG7JC-3
    pos-lat: 32.71000
    pos-lon: -117.16000
    pos-acc: 5
    pos-t: 1733269200
    pos-via: hf

The body is plain text that reads right anywhere (home, Pat, a person).
Plain text on the air, never encrypted. Rally points from the security plan
are not markers and never go on the air from here.
"""

import json
import math
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

KINDS = [("meet", "Meet here"), ("hazard", "Hazard"), ("water", "Water / fuel"), ("camp", "Camp"), ("note", "Note")]
KIND_NAME = dict(KINDS)
EXPIRES = [("1h", "1 H", 3600), ("24h", "24 H", 24 * 3600), ("keep", "KEEP", None)]
NAME_MAX = 40
NOTE_MAX = 140


def store_path():
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "offgrid-comms" / "markers.json"


def _clean(s, n):
    return " ".join(str(s or "").split())[:n]


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _ok(lat, lon):
    return lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180


def new(kind, name, note, lat, lon, by, expires_s=24 * 3600, now=None):
    now = now or time.time()
    if kind not in KIND_NAME:
        raise ValueError(f"unknown marker kind {kind!r}")
    if not _ok(lat, lon):
        raise ValueError("a marker needs a position")
    return {"id": f"{(by or 'ME').upper()}-{int(now)}{secrets.token_hex(2).upper()}", "kind": kind,
            "name": _clean(name, NAME_MAX) or KIND_NAME[kind], "note": _clean(note, NOTE_MAX),
            "lat": round(lat, 5), "lon": round(lon, 5), "t": now,
            "exp": (now + expires_s) if expires_s else None, "by": (by or "").upper(), "from": None,
            "shared": []}


def expired(m, now=None):
    return m.get("exp") is not None and (now or time.time()) > m["exp"]


class Store:
    def __init__(self, path=None):
        self.path = Path(path) if path else store_path()
        try:
            d = json.loads(self.path.read_text())
        except (OSError, ValueError):
            d = {}
        self.items = [m for m in d.get("items", []) if isinstance(m, dict) and m.get("id")]
        self.seen = set(d.get("seen", []))              # shared ones taken in (or hidden): never again

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"items": self.items, "seen": sorted(self.seen)[-2000:]}, indent=1))
            os.replace(tmp, self.path)
        except OSError:
            pass

    def active(self, now=None):
        return [m for m in self.items if not expired(m, now) and not m.get("hidden")]

    def prune(self, now=None):
        n = len(self.items)
        self.items = [m for m in self.items if not expired(m, now)]
        return n - len(self.items)

    def get(self, mid):
        return next((m for m in self.items if m["id"] == mid), None)

    def add(self, m):
        self.items = [x for x in self.items if x["id"] != m["id"]] + [m]
        self.seen.add(m["id"])

    def remove(self, mid):
        self.items = [x for x in self.items if x["id"] != mid]
        self.seen.add(mid)

    def take_in(self, msgs, me=""):
        """Markers shared with us in HF mail (hf_mail.inbox dicts): added once each. Returns the new ones."""
        new_ones = []
        for msg in msgs:
            m = from_message(msg)
            if not m or m["id"] in self.seen or (m["by"] and m["by"] == (me or "").upper()):
                continue
            if expired(m):
                self.seen.add(m["id"])
                continue
            self.add(m)
            new_ones.append(m)
        return new_ones


# ------------------------------------------------------------ on the air

def _until(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%H:%MZ %d %b")


def headers(m):
    h = {"mark": m["kind"], "mark-id": m["id"], "mark-name": m["name"], "mark-lat": f"{m['lat']:.5f}",
         "mark-lon": f"{m['lon']:.5f}"}
    if m.get("exp"):
        h["mark-exp"] = str(int(m["exp"]))
    return h


def body(m):
    b = f"MARK {KIND_NAME[m['kind']]}: {m['name']} {m['lat']:.5f},{m['lon']:.5f}"
    if m.get("note"):
        b += f" -- {m['note']}"
    if m.get("exp"):
        b += f". Until {_until(m['exp'])}"
    return b


def from_message(msg):
    """A marker from a received HF mail dict, or None."""
    kind = (msg.get("mark") or "").strip().lower()
    if kind not in KIND_NAME:
        return None
    lat, lon = _f(msg.get("mark-lat")), _f(msg.get("mark-lon"))
    if not _ok(lat, lon):
        return None
    sender = (msg.get("callsign") or "").upper()
    mid = _clean(msg.get("mark-id"), 60) or f"{sender}-{lat:.5f}-{lon:.5f}"
    if not re.match(r"^[A-Z0-9-]{3,60}$", mid.upper()):
        return None
    t = msg.get("time")
    t = t.timestamp() if isinstance(t, datetime) else time.time()
    exp = _f(msg.get("mark-exp"))
    return {"id": mid.upper(), "kind": kind, "name": _clean(msg.get("mark-name"), NAME_MAX) or KIND_NAME[kind],
            "note": _note_from_body(msg.get("body", "")), "lat": lat, "lon": lon, "t": t, "exp": exp,
            "by": mid.upper().rsplit("-", 1)[0] if "-" in mid else sender, "from": sender, "shared": []}


def _note_from_body(b):
    m = re.search(r" -- (.*?)(?:\. Until [0-9]{2}:[0-9]{2}Z.*)?$", b or "")
    return _clean(m.group(1), NOTE_MAX) if m else ""


def forward_headers(s):
    h = {"pos-of": s["call"], "pos-lat": f"{s['lat']:.5f}", "pos-lon": f"{s['lon']:.5f}", "pos-t": str(int(s["t"])),
         "pos-via": s.get("src", "")}
    if s.get("acc"):
        h["pos-acc"] = str(int(round(s["acc"])))
    return h


def forward_body(s):
    when = datetime.fromtimestamp(s["t"], timezone.utc).strftime("%H:%MZ")
    via = {"hf": "HF", "aprs": "APRS", "me": "GPS"}.get(s.get("src"), s.get("src", ""))
    acc = f" ±{s['acc']:.0f} m" if s.get("acc") else ""
    return f"POSITION of {s['call']} at {when} (heard on {via}, not live): {s['lat']:.5f},{s['lon']:.5f}{acc}"


def forwarded_from(msg):
    """A forwarded position from a received HF mail dict, or None."""
    call = (msg.get("pos-of") or "").strip().upper()
    lat, lon = _f(msg.get("pos-lat")), _f(msg.get("pos-lon"))
    if not call or not _ok(lat, lon):
        return None
    return {"call": call, "lat": lat, "lon": lon, "acc": _f(msg.get("pos-acc")), "t": _f(msg.get("pos-t")) or 0,
            "via": (msg.get("pos-via") or "").lower(), "by": (msg.get("callsign") or "").upper()}
