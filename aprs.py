"""
APRS over the TNC in use: AX.25 UI frames in KISS, messages with acks and
retries, positions heard (plain, compressed and Mic-E), the heard list.

Everything here is plain text on a shared channel (144.390 by default):
nothing private goes in an APRS packet. Positions are only sent when you
switch them on (patch 48).

    Store            messages.json / heard.json under ~/.local/share/offgrid-comms/aprs/
    ui_frame()       our packet -> KISS bytes
    parse_frame()    KISS frame -> {src, dst, path, info, ...}
"""

import json
import math
import os
import re
import time
from pathlib import Path

TOCALL = "APZOGC"                 # APZxxx: experimental software (OffGrid Comms)
DEFAULT_PATH = "WIDE1-1,WIDE2-1"
MAX_TEXT = 67
RETRY_S = (30, 60, 120, 240)      # after the first send: 5 tries in ~7.5 min
PART_GAP_S = 5                    # after an ack, before the next message to that station
DIR = Path.home() / ".local" / "share" / "offgrid-comms" / "aprs"
CALL_RE = re.compile(r"^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$")


class Bad(ValueError):
    pass


def norm_call(c):
    c = (c or "").strip().upper()
    if not CALL_RE.match(c):
        raise Bad(f"not an APRS callsign: {c!r}")
    return c


# ------------------------------------------------------------ AX.25 / KISS

def _addr(call, last=False, command=False, repeated=False):
    base, _, ssid = call.partition("-")
    s = int(ssid or 0)
    b = bytes(ord(ch) << 1 for ch in base.ljust(6)[:6])
    flag = 0x60 | (s << 1) | (0x80 if (command or repeated) else 0) | (1 if last else 0)
    return b + bytes([flag])


def ax25_ui(src, dst, path, info):
    """One AX.25 UI frame (no KISS)."""
    digis = [p for p in (path or []) if p]
    out = _addr(dst, command=True) + _addr(src, last=not digis)
    for i, d in enumerate(digis):
        out += _addr(d.rstrip("*"), last=i == len(digis) - 1, repeated=d.endswith("*"))
    return out + b"\x03\xf0" + info.encode("latin-1", "replace")


def kiss(frame, port=0):
    body = frame.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc")
    return b"\xc0" + bytes([(port & 0x0F) << 4]) + body + b"\xc0"


def ui_frame(src, info, path=DEFAULT_PATH, dst=TOCALL):
    p = [x.strip().upper() for x in (path.split(",") if isinstance(path, str) else path or []) if x.strip()]
    return kiss(ax25_ui(norm_call(src), dst, p, info))


def _call_at(b):
    base = "".join(chr(c >> 1) for c in b[:6]).strip()
    ssid = (b[6] >> 1) & 0x0F
    return base + (f"-{ssid}" if ssid else ""), bool(b[6] & 0x80), bool(b[6] & 0x01)


def parse_frame(frame):
    """KISS data frame (port byte first) -> {src, dst, path, info} or None."""
    if not frame or frame[0] & 0x0F != 0:
        return None
    f = frame[1:]
    if len(f) < 16:
        return None
    dst, _c, _l = _call_at(f[0:7])
    src, _c, last = _call_at(f[7:14])
    path, i = [], 14
    while not last and i + 7 <= len(f):
        d, h, last = _call_at(f[i:i + 7])
        path.append(d + ("*" if h else ""))
        i += 7
    if i + 2 > len(f) or f[i] != 0x03 or f[i + 1] != 0xF0:
        return None
    info = f[i + 2:].decode("latin-1", "replace")
    if not re.match(r"^[A-Z0-9]{1,6}(-\d{1,2})?$", src):
        return None
    return {"src": src, "dst": dst, "path": path, "info": info}


# ------------------------------------------------------------ messages

def clean_text(t):
    """APRS messages can't hold | ~ { and are one line."""
    return re.sub(r"[|~{]", "", " ".join((t or "").split()))


def split_text(t):
    """Messages over 67 characters go as several, cut at spaces."""
    t = clean_text(t)
    parts = []
    while len(t) > MAX_TEXT:
        cut = t.rfind(" ", 0, MAX_TEXT)
        cut = cut if cut > 20 else MAX_TEXT
        parts.append(t[:cut].rstrip())
        t = t[cut:].lstrip()
    if t:
        parts.append(t)
    return parts


def message_info(to, text, msgid=None):
    return f":{to.ljust(9)}:{text}" + (f"{{{msgid}" if msgid else "")


def ack_info(to, msgid):
    return f":{to.ljust(9)}:ack{msgid}"


def parse_message(info):
    """':ADDRESSEE:text{id' -> {to, text, msgid, ack, rej} or None."""
    if len(info) < 11 or info[0] != ":" or info[10] != ":":
        return None
    to = info[1:10].strip().upper()
    body = info[11:]
    m = re.match(r"^(ack|rej)([A-Za-z0-9]{1,5})\s*$", body)
    if m:
        return {"to": to, "text": "", "msgid": None, m.group(1): m.group(2)}
    msgid = None
    if "{" in body:
        body, _, rest = body.rpartition("{")
        msgid = rest.split("}")[0].strip()[:5] or None
    return {"to": to, "text": body.strip(), "msgid": msgid}


# ------------------------------------------------------------ positions

def _lat(s):
    """'3242.12N' -> degrees (spaces = position ambiguity, read as 0)."""
    s = s.replace(" ", "0")
    d = int(s[0:2]) + float(s[2:7]) / 60
    return -d if s[7] in "Ss" else d


def _lon(s):
    s = s.replace(" ", "0")
    d = int(s[0:3]) + float(s[3:8]) / 60
    return -d if s[8] in "Ww" else d


def _b91(s):
    v = 0
    for ch in s:
        v = v * 91 + (ord(ch) - 33)
    return v


def mic_e(dst, info):
    """Mic-E position: latitude in the destination field, longitude in the info."""
    d = dst.split("-")[0].ljust(6)[:6]
    if len(info) < 9:
        return None
    digits = []
    for ch in d:
        if ch.isdigit():
            digits.append(ch)
        elif "A" <= ch <= "J":
            digits.append(str(ord(ch) - 65))
        elif "P" <= ch <= "Y":
            digits.append(str(ord(ch) - 80))
        elif ch in "KLZ":
            digits.append("0")
        else:
            return None
    lat = int("".join(digits[0:2])) + float("".join(digits[2:4]) + "." + "".join(digits[4:6])) / 60
    north = "P" <= d[3] <= "Z"
    off = 100 if "P" <= d[4] <= "Z" else 0
    west = "P" <= d[5] <= "Z"
    deg = ord(info[1]) - 28 + off
    if 180 <= deg <= 189:
        deg -= 80
    elif 190 <= deg <= 199:
        deg -= 190
    mins = ord(info[2]) - 28
    if mins >= 60:
        mins -= 60
    hun = ord(info[3]) - 28
    lon = deg + (mins + hun / 100) / 60
    return (lat if north else -lat, -lon if west else lon)


GRID_RE = re.compile(r"^\[([A-Ra-r]{2}[0-9]{2}(?:[A-Xa-x]{2})?)\]")


def grid_of(p):
    """The grid square of a locator beacon ('[DM12ab] ...'), or None."""
    m = GRID_RE.match(p.get("info") or "")
    return m.group(1)[:2].upper() + m.group(1)[2:4] + m.group(1)[4:].lower() if m else None


def grid_center(g):
    """(lat, lon) of the middle of a 4- or 6-character grid square."""
    g = g.upper()
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2
    lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) >= 6:
        lon += (ord(g[4]) - 65) * 5 / 60 + 2.5 / 60
        lat += (ord(g[5]) - 65) * 2.5 / 60 + 1.25 / 60
    else:
        lon, lat = lon + 1, lat + 0.5
    return lat, lon


def position(p):
    """(lat, lon) from a parsed packet, or None."""
    info, dst = p["info"], p["dst"]
    if not info:
        return None
    t = info[0]
    try:
        g = grid_of(p)
        if g:
            return grid_center(g)
        if t in "`'\x1c\x1d":
            return mic_e(dst, info)
        if t in "!=/@":
            body = info[1:] if t in "!=" else info[8:]
            if len(body) >= 19 and body[0].isdigit():
                return _lat(body[0:8]), _lon(body[9:18])
            if len(body) >= 13:                         # compressed
                return 90 - _b91(body[1:5]) / 380926, -180 + _b91(body[5:9]) / 190463
    except (ValueError, IndexError):
        return None
    return None


SYMBOLS = [("/[", "Person"), ("/>", "Car"), ("/;", "Portable (tent)"), ("/-", "House"), ("/k", "Truck"),
           ("/Y", "Boat")]


def position_info(lat, lon, symbol="/[", comment="", grid=None):
    """Our position packet. grid: send only this grid square instead of where we are --
    a normal position report of the square's middle, with APRS position ambiguity
    (the minutes' decimals left blank, so 1' boxes) and the square at the start of the
    comment. The old '[DM12kq]' locator beacon is in the spec but aprs.fi and most
    maps ignore it, so it isn't sent any more (others' are still read)."""
    comment = clean_text(comment)[:40]
    t, c = (symbol + "/[")[:2] if len(symbol or "") >= 2 else "/["
    blank = 0
    if grid:
        lat, lon = grid_center(grid)
        comment = (f"{grid} {comment}" if comment else grid)[:40]
        blank = 2
    la, lo = abs(lat), abs(lon)
    lat_s = f"{int(la):02d}{(la - int(la)) * 60:05.2f}"
    lon_s = f"{int(lo):03d}{(lo - int(lo)) * 60:05.2f}"
    if blank:
        lat_s, lon_s = lat_s[:-blank] + " " * blank, lon_s[:-blank] + " " * blank
    return f"!{lat_s}{'N' if lat >= 0 else 'S'}{t}{lon_s}{'E' if lon >= 0 else 'W'}{c}{comment}"


OBJECT_SYMBOL = {"meet": "/[", "hazard": "\\!", "water": "/w", "camp": "/;", "note": "/."}


def object_info(name, lat, lon, kind="note", comment="", now=None):
    """An APRS object (a shared map marker): ';NAME_____*DDHHMMz' + position + comment.
    Public: anything sent this way shows on aprs.fi."""
    import time as _t
    name = clean_text(name)[:9].ljust(9)
    stamp = _t.strftime("%d%H%Mz", _t.gmtime(_t.time() if now is None else now))
    t, c = OBJECT_SYMBOL.get(kind, "/.")
    la, lo = abs(lat), abs(lon)
    lat_s = f"{int(la):02d}{(la - int(la)) * 60:05.2f}{'N' if lat >= 0 else 'S'}"
    lon_s = f"{int(lo):03d}{(lo - int(lo)) * 60:05.2f}{'E' if lon >= 0 else 'W'}"
    return f";{name}*{stamp}{lat_s}{t}{lon_s}{c}{clean_text(comment)[:40]}"


def may_send_position(emcon_level, plan_level, my_status, follow_plan, by_hand):
    """(ok, why): whether a position goes out now.
    Follow the plan: automatic positions only at EMCON 1 and level / own
    status 1; one sent by hand above that asks first (ok = 'ask')."""
    if emcon_level >= 4:
        return False, "nothing goes on the air at EMCON 4"
    quiet = emcon_level > 1 or (plan_level or 1) > 1 or (my_status or 1) > 1
    if not follow_plan:
        return True, ""
    if by_hand:
        return ("ask", "above EMCON 1 or level 1 -- your position goes on a public channel") if quiet else (True, "")
    return (False, "paused by the plan (EMCON or level above 1)") if quiet else (True, "")


def distance_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def bearing(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    x = math.sin(lo2 - lo1) * math.cos(la2)
    y = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    deg = (math.degrees(math.atan2(x, y)) + 360) % 360
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) // 45) % 8]


def unwrap(p):
    """A third-party packet ('}SRC>DST,PATH:info', from an iGate) as itself."""
    if p["info"].startswith("}"):
        m = re.match(r"^\}([A-Z0-9-]{1,9})>([A-Z0-9-]{1,9})((?:,[A-Z0-9*-]+)*):(.*)$", p["info"], re.S)
        if m:
            return {"src": m.group(1), "dst": m.group(2), "path": [x for x in m.group(3).split(",") if x],
                    "info": m.group(4), "via": p["src"]}
    return p


# ------------------------------------------------------------ the store

def _load(path, default):
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


class Store:
    """Messages and heard stations, kept between runs."""

    def __init__(self, folder=None):
        self.dir = Path(folder or DIR)
        self.m = _load(self.dir / "messages.json", {})
        self.m.setdefault("items", [])
        self.m.setdefault("seq", 0)
        self.heard = _load(self.dir / "heard.json", {})

    def save(self):
        self.m["items"] = self.m["items"][-2000:]
        _save(self.dir / "messages.json", self.m)
        cut = time.time() - 7 * 86400
        self.heard = {c: h for c, h in self.heard.items() if h.get("t", 0) > cut}
        _save(self.dir / "heard.json", self.heard)

    # -- sending
    def queue(self, to, text, now=None):
        """New outgoing message(s); returns the items (one per 67-char part)."""
        to = norm_call(to)
        out = []
        parts = split_text(text)
        group = None
        for n, part in enumerate(parts, 1):
            self.m["seq"] = self.m["seq"] % 99999 + 1
            it = {"id": f"o{self.m['seq']}-{int(now or time.time())}", "dir": "out", "peer": to, "text": part,
                  "msgid": f"{self.m['seq'] % 1000:03d}", "t": now or time.time(), "state": "sending",
                  "tries": 0, "next": now or time.time()}
            if len(parts) > 1:
                group = group or it["id"]
                it.update(group=group, part=n, of=len(parts))
            self.m["items"].append(it)
            out.append(it)
        return out

    def note_position(self, peer, direction, where, now=None):
        """A 📍 line in the conversation: a position we sent from it, or one
        heard from that station. A run of positions from the same side
        updates one line instead of filling the chat."""
        now = now or time.time()
        lat, lon = where["pos"]
        bits = []
        if where.get("grid"):
            bits.append(where["grid"])
        if where.get("km") is not None:
            bits.append(f"{where['km']} km {where['dir']}")
        text = ("📍 Position sent" if direction == "out" else "📍 Position") + (" · " + " · ".join(bits) if bits else "")
        th = [it for it in self.m["items"] if it["peer"] == peer]
        if th and th[-1].get("kind") == "pos" and th[-1]["dir"] == direction:
            th[-1].update(text=text, t=now, lat=lat, lon=lon)
            return th[-1]
        it = {"id": f"p{peer}-{int(now)}-{direction}", "dir": direction, "peer": peer, "kind": "pos", "text": text,
              "lat": lat, "lon": lon, "t": now, "state": "sent" if direction == "out" else "received"}
        self.m["items"].append(it)
        return it

    def radio_ack_warning(self, call):
        """A sentence when this station is OffGrid on a radio whose own APRS
        answers for it (acks with the radio's TOCALL, e.g. APAT81 = Anytone):
        "received" may mean the radio got it, not OffGrid."""
        h = self.heard.get(call) or {}
        if h.get("radio_acks"):
            return (f"{call}'s acks come from its radio's own APRS ({h['radio_acks']}), not OffGrid -- "
                    f"\"received\" may only mean the radio got it")
        return ""

    def _later_parts(self, it):
        if not it.get("group"):
            return []
        return [x for x in self.m["items"] if x.get("group") == it["group"] and x.get("part", 0) > it.get("part", 0)]

    def due(self, now=None):
        """Outgoing messages to (re)send now. Marks each as sent once more.
        One message in flight per station: a long message's next part waits
        for the ack of the one before, so the parts and their acks don't
        talk over each other on the channel."""
        now = now or time.time()
        out, busy = [], set()
        for it in self.m["items"]:
            if it["dir"] != "out" or it["state"] not in ("sending", "digipeated"):
                continue
            if it["peer"] in busy:
                continue
            busy.add(it["peer"])
            if it["next"] > now:
                continue
            if it["tries"] > len(RETRY_S):
                it["state"] = "failed"
                for x in self._later_parts(it):           # the rest of a long message waits for this part
                    if x["state"] == "sending" and x["tries"] == 0:
                        x["state"] = "held"
                busy.discard(it["peer"])
                continue
            out.append(it)
            it["tries"] += 1
            it["next"] = now + (RETRY_S[it["tries"] - 1] if it["tries"] <= len(RETRY_S) else 60)
        return out

    def retry(self, item_id, now=None):
        """Send a failed message again; a long message's held parts follow it,
        one at a time, in order."""
        for it in self.m["items"]:
            if it["id"] == item_id and it["dir"] == "out":
                it.update(state="sending", tries=0, next=now or time.time())
                for x in self._later_parts(it):
                    if x["state"] == "held":
                        x.update(state="sending", tries=0, next=now or time.time())
                return it
        return None

    def delete(self, item_id):
        """Remove one message (an unsent one stops going out). Returns what
        was removed, for undo."""
        gone = [(i, it) for i, it in enumerate(self.m["items"]) if it["id"] == item_id]
        for _i, it in gone:
            self.m["items"].remove(it)
        return gone

    def delete_conversation(self, peer):
        gone = [(i, it) for i, it in enumerate(self.m["items"]) if it["peer"] == peer]
        self.m["items"] = [it for it in self.m["items"] if it["peer"] != peer]
        return gone

    def undelete(self, gone):
        for i, it in sorted(gone, key=lambda x: x[0]):
            self.m["items"].insert(min(i, len(self.m["items"])), it)

    # -- receiving
    def heard_packet(self, p, my_call, here=None, now=None):
        """Note one received packet. Returns an event:
        ("message", item, ack_to_send_or_None) | ("ack", item) | ("digi", item) | None."""
        now = now or time.time()
        p = unwrap(p)
        src = p["src"]
        me = (my_call or "").upper()
        if src == me:                                   # our own: a digipeater's copy, or the TNC echoing what it sent
            msg = parse_message(p["info"])
            if msg and any(x.endswith("*") for x in p["path"]):      # really repeated by a digipeater
                for it in self.m["items"]:
                    if it["dir"] == "out" and it["state"] == "sending" and it["msgid"] == msg.get("msgid") \
                            and it["peer"] == msg["to"]:
                        it["state"] = "digipeated"
                        return ("digi", it)
            return None
        h = self.heard.setdefault(src, {"count": 0})
        h.update(t=now, count=h.get("count", 0) + 1, path=",".join(p["path"]), last=p["info"][:80])
        dst = (p.get("dst") or "").split("-")[0].upper()
        if dst == TOCALL:
            h["offgrid"] = True
        if p.get("via"):
            h["via"] = p["via"]
        pos = position(p)
        if pos and -90 <= pos[0] <= 90 and -180 <= pos[1] <= 180:
            h["pos"] = [round(pos[0], 5), round(pos[1], 5)]
            g = grid_of(p)
            if g:
                h["grid"] = g
            else:
                h.pop("grid", None)
            if here:
                h["km"] = round(distance_km(here, pos), 1)
                h["dir"] = bearing(here, pos)
        msg = parse_message(p["info"])
        if not msg:
            if pos and "pos" in h and any(it["peer"] == src for it in self.m["items"][-500:]):
                return ("position", self.note_position(src, "in", h, now))
            return None
        if msg["to"] != me:
            return None
        if msg.get("ack") or msg.get("rej"):
            mid = msg.get("ack") or msg.get("rej")
            # an ack made by the radio's own APRS station, not by OffGrid on that computer
            if dst != TOCALL and h.get("offgrid"):
                h["radio_acks"] = dst
            elif dst == TOCALL:
                h.pop("radio_acks", None)
            for it in reversed(self.m["items"]):
                if it["dir"] == "out" and it["peer"] == src and it["msgid"] == mid and \
                        it["state"] not in ("acked", "rejected"):
                    it["state"] = "acked" if msg.get("ack") else "rejected"
                    it["acked_at"] = now
                    for x in self.m["items"]:              # let the channel clear before the next one
                        if x["dir"] == "out" and x["peer"] == src and x["state"] == "sending" and x["tries"] == 0:
                            x["next"] = max(x["next"], now + PART_GAP_S)
                    return ("ack", it)
            return None
        ack = ack_info(src, msg["msgid"]) if msg.get("msgid") else None
        for it in reversed(self.m["items"][-300:]):      # a repeat of one we have: ack again, don't show twice
            if it["dir"] == "in" and it["peer"] == src and msg.get("msgid") and it.get("msgid") == msg["msgid"] \
                    and it["text"] == msg["text"] and now - it["t"] < 1800:
                return ("repeat", it, ack)
        it = {"id": f"i{src}-{msg.get('msgid') or int(now)}-{int(now)}", "dir": "in", "peer": src,
              "text": msg["text"], "msgid": msg.get("msgid"), "t": now, "state": "received", "unread": True}
        self.m["items"].append(it)
        return ("message", it, ack)

    # -- views
    def conversations(self):
        """[(peer, last item, unread count)], newest first."""
        last, unread = {}, {}
        for it in self.m["items"]:
            last[it["peer"]] = it
            if it.get("unread"):
                unread[it["peer"]] = unread.get(it["peer"], 0) + 1
        return sorted(((p, it, unread.get(p, 0)) for p, it in last.items()), key=lambda x: -x[1]["t"])

    def thread(self, peer):
        return [it for it in self.m["items"] if it["peer"] == peer]

    def remove_peer(self, peer, keep_unsent=True):
        """Delete a conversation. keep_unsent: messages still being sent stay (and keep
        retrying). -> the removed items, for undo (restore)."""
        gone, keep = [], []
        for it in self.m["items"]:
            unsent = it.get("dir") == "out" and it.get("state") == "sending"
            (gone if it["peer"] == peer and not (keep_unsent and unsent) else keep).append(it)
        self.m["items"] = keep
        self.save()
        return gone

    def restore(self, items):
        have = {it["id"] for it in self.m["items"] if it.get("id")}
        self.m["items"] += [it for it in items if not it.get("id") or it["id"] not in have]
        self.m["items"].sort(key=lambda it: it.get("t", 0))
        self.save()

    def unsent(self, peer):
        return [it for it in self.m["items"] if it["peer"] == peer and it.get("dir") == "out"
                and it.get("state") == "sending"]

    def mark_read(self, peer):
        for it in self.m["items"]:
            if it["peer"] == peer:
                it.pop("unread", None)

    def heard_list(self):
        return sorted(self.heard.items(), key=lambda x: -x[1].get("t", 0))


STATE_TEXT = {"sending": "⏳ sending", "digipeated": "↻ heard by a digipeater, waiting for ack",
              "acked": "✓ received", "rejected": "✗ refused", "failed": "✗ no ack -- Retry",
              "held": "⏸ waits for the part before", "sent": "",
              "received": ""}
