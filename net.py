"""
The Net: Mercury's broadcast chat, the same lines Mercury's own GUI sends, so
OffGrid and anyone on stock Mercury read each other (Dec 26).

On the wire (Mercury's broadcast port, 8100, one program at a time; separate
from the control port the connector holds):

  KISS frames  FEND cmd payload FEND, FESC escaping.
  a chat line  cmd 0x00, payload "AG7JC-3: text\\n" -- Mercury frames it for
               the air; the broadcast plane carries no callsign of its own, so
               the sender's is in the text. One line, one modem frame: on
               DATAC3 (Mercury's listen mode unless -m) 126 bytes, less
               Mercury's 3 and the "CALL: " and newline.
  received     KISS frames back; cmd 0x03 is a station message (a raw frame:
               0xE2 gateway beacon, 0xE3 station ID), anything else is chat
               text, maybe NUL-padded, in lines.
  I'm here     a gateway-beacon frame (0xE2) sent as cmd 0x03: Mercury sends
               a broadcast client's station messages on DATAC16, which every
               running Mercury hears at any listen mode (docs/TNC.md BEACONMODE,
               docs/GATEWAY-BEACON.md). Only by hand -- an automatic beacon may
               be limited to some band segments (97.203).

Everything here is in the clear and anyone can claim any callsign: a Net line
is "says it's from", never mail, never anything private.
"""
import json
import re
import socket
import struct
import threading
import time
from datetime import datetime
from pathlib import Path

DIR = Path("~/.local/share/offgrid-comms/net").expanduser()
PORT = 8100
FRAME = 126                  # DATAC3's payload bytes per frame
MERCURY_FRAMING = 3          # Mercury's header and 2-byte length
KEEP = 2000                  # lines of history kept at most, whatever the age setting
KEEP_FOR = {"day": 86400, "week": 7 * 86400, "month": 31 * 86400, "forever": None}

FEND, FESC, TFEND, TFESC = 0xC0, 0xDB, 0xDC, 0xDD
CMD_MESSAGE, CMD_MODEM_FRAME = 0x00, 0x03
BEACON, STATION_ID = 0xE2, 0xE3
SVC_CHAT = 4
SERVICES = {1: "HERMES", 2: "UUCP", 3: "NNCP", 4: "chat", 5: "Winlink RMS", 6: "Winlink P2P",
            7: "BBS", 8: "other", 9: "DTN"}
B40 = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/."

CALL_RE = re.compile(r"^[A-Z0-9/]{3,10}(-[0-9]{1,2})?$")


# ---------------------------------------------------------------------- KISS

def kiss(cmd, payload):
    out = bytearray([FEND, cmd])
    for b in payload:
        if b == FEND:
            out += bytes([FESC, TFEND])
        elif b == FESC:
            out += bytes([FESC, TFESC])
        else:
            out.append(b)
    out.append(FEND)
    return bytes(out)


class KissReader:
    """Bytes in, (cmd, payload) frames out."""

    def __init__(self):
        self.buf, self.inside, self.esc = bytearray(), False, False

    def feed(self, data):
        out = []
        for b in data:
            if b == FEND:
                if self.inside and self.buf:
                    out.append((self.buf[0], bytes(self.buf[1:])))
                self.buf, self.inside, self.esc = bytearray(), True, False
            elif not self.inside:
                continue
            elif self.esc:
                self.buf.append(FEND if b == TFEND else FESC if b == TFESC else b)
                self.esc = False
            elif b == FESC:
                self.esc = True
            else:
                self.buf.append(b)
        return out


class Lines:
    """Chat text in pieces, whole lines out (Mercury's GUI does the same)."""

    def __init__(self, limit=4096):
        self.buf, self.limit = "", limit

    def push(self, data):
        self.buf += data.rstrip(b"\x00").decode("utf-8", "replace")
        out = []
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            line = line.rstrip("\r")
            if line.strip():
                out.append(line)
        if len(self.buf) > self.limit:                  # never a newline: keep it as a line anyway
            out.append(self.buf)
            self.buf = ""
        return out


# ---------------------------------------------------------------------- chat lines

def limit(mycall, frame=FRAME):
    """Characters of text one line can carry."""
    return max(0, frame - MERCURY_FRAMING - len(mycall) - len(": ") - len("\n"))


def line_bytes(mycall, text):
    return f"{mycall}: {text}\n".encode("utf-8")


def clean_text(text):
    return " ".join(str(text or "").split())          # one line: newlines would split it on the air


def fits(mycall, text, frame=FRAME):
    return len(line_bytes(mycall, clean_text(text))) <= frame - MERCURY_FRAMING


def parse_line(line):
    """(callsign, text) from "AG7JC-3: hello"; (None, line) if it doesn't start with one."""
    call, sep, text = line.partition(": ")
    call = call.strip().upper()
    if sep and CALL_RE.match(call):
        return call, text
    return None, line


# ---------------------------------------------------------------------- station messages

def _b40_pack(call):
    v = 0
    for ch in reversed(call):
        i = B40.find(ch)
        if i <= 0:
            raise ValueError(f"{call!r} has a character a beacon can't carry")
        v = v * 40 + i
    return v


def _b40_unpack(v):
    out = ""
    while v > 0:
        i = v % 40
        if i == 0:
            return None
        out += B40[i]
        v //= 40
    return out or None


def _grid_pack(grid):
    if not grid:
        return 0
    g = grid[:4].upper()
    if not re.fullmatch(r"[A-R]{2}[0-9]{2}", g):
        return 0
    return ((((ord(g[0]) - 65) * 18 + (ord(g[1]) - 65)) * 10 + int(g[2])) * 10 + int(g[3])) + 1


def _grid_unpack(v):
    if not v or v > 18 * 18 * 100:
        return ""
    v -= 1
    d2, v = v % 10, v // 10
    d1, v = v % 10, v // 10
    f2, f1 = v % 18, v // 18
    return f"{chr(65 + f1)}{chr(65 + f2)}{d1}{d2}"


def beacon(mycall, freq_hz=0, grid="", bw=2300, service=SVC_CHAT):
    """The 14-byte "I'm here" frame (Mercury's gateway beacon, layout 2)."""
    call = mycall.upper()
    if not 0 < len(call) <= 9:
        raise ValueError("a beacon carries a callsign of up to 9 characters")
    v = _b40_pack(call)
    bwc = {500: 1, 2300: 2, 2750: 3}.get(int(bw or 0), 0)
    return (bytes([BEACON]) + v.to_bytes(6, "little") + struct.pack("<I", int(freq_hz or 0) & 0xFFFFFFFF)
            + struct.pack("<H", _grid_pack(grid)) + bytes([(bwc & 3) | ((service & 0x3F) << 2)]))


def station_message(frame):
    """A station message heard: {"kind": "beacon"|"id", "call", ...} or None."""
    if len(frame) >= 14 and frame[0] == BEACON:
        call = _b40_unpack(int.from_bytes(frame[1:7], "little"))
        if not call:
            return None
        freq = struct.unpack("<I", frame[7:11])[0]
        grid = _grid_unpack(struct.unpack("<H", frame[11:13])[0])
        bw = {1: 500, 2: 2300, 3: 2750}.get(frame[13] & 3)
        svc = frame[13] >> 2
        return {"kind": "beacon", "call": call, "freq_hz": freq or None, "grid": grid or None, "bw": bw,
                "service": SERVICES.get(svc, str(svc)) if svc else None}
    if len(frame) >= 2 and frame[0] == STATION_ID:
        call = frame[1:14].split(b"\x00", 1)[0].decode("ascii", "replace").strip()
        return {"kind": "id", "call": call} if call else None
    return None


# ---------------------------------------------------------------------- history and heard

def _load(p, default):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


class Store:
    def __init__(self, folder=None, keep="week"):
        self.dir = Path(folder or DIR)
        self.lines = _load(self.dir / "lines.json", [])
        self.heard = _load(self.dir / "heard.json", {})
        self.unread = 0
        self.keep = keep                 # KEEP_FOR: lines and stations heard older than this go

    def trim(self, now=None):
        now = now or time.time()
        age = KEEP_FOR.get(self.keep, KEEP_FOR["week"])
        if age is not None:
            self.lines = [x for x in self.lines if x.get("t", 0) > now - age]
            self.heard = {c: h for c, h in self.heard.items() if h.get("t", 0) > now - age}
        self.lines = self.lines[-KEEP:]

    def save(self):
        self.trim()
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            for name, data in (("lines.json", self.lines), ("heard.json", self.heard)):
                tmp = self.dir / (name + ".tmp")
                tmp.write_text(json.dumps(data))
                tmp.replace(self.dir / name)
        except OSError:
            pass

    def add_line(self, direction, call, text, now=None, state=None):
        it = {"t": now or time.time(), "dir": direction, "call": call, "text": text}
        if state:
            it["state"] = state
        self.lines.append(it)
        if direction == "in":
            self.unread += 1
            if call:
                self.hear(call, "net", now=it["t"])
        return it

    def hear(self, call, what, now=None, **info):
        h = self.heard.setdefault(call.upper(), {})
        h.update({k: v for k, v in info.items() if v})
        h["t"], h["what"] = now or time.time(), what
        return h

    def delete_line(self, it):
        self.lines = [x for x in self.lines if x is not it]

    def clear_lines(self):
        self.lines, self.unread = [], 0

    def forget(self, call):
        self.heard.pop(call.upper(), None)

    def clear_heard(self):
        self.heard = {}

    def export_text(self, title="The Net"):
        """The Net as plain text: one line each, time and callsign first."""
        out = [f"{title} -- saved {datetime.now().strftime('%Y-%m-%d %H:%M')}", ""]
        for it in self.lines:
            when = datetime.fromtimestamp(it.get("t", 0)).strftime("%Y-%m-%d %H:%M")
            who = it.get("call") or "?"
            mark = " (sent)" if it.get("dir") == "out" else ""
            out.append(f"{when}  {who}{mark}: {it.get('text', '')}")
        return "\n".join(out) + "\n"

    def heard_list(self):
        """[(call, info)], newest first."""
        return sorted(self.heard.items(), key=lambda kv: kv[1].get("t", 0), reverse=True)


# ---------------------------------------------------------------------- the connection

class Client:
    """Holds Mercury's broadcast port while it runs; reconnects. on_event(kind, data) is
    called from its thread: ("line", (call, text)), ("station", dict), ("state", text)."""

    def __init__(self, port=PORT, host="127.0.0.1", on_event=None, connect=socket.create_connection):
        self.port, self.host, self.on_event, self._connect = int(port), host, on_event, connect
        self.sock = None
        self.lock = threading.Lock()
        self.stop_ev = threading.Event()
        self.thread = None
        self.connected = False

    def _emit(self, kind, data):
        if self.on_event:
            try:
                self.on_event(kind, data)
            except Exception:           # noqa: BLE001 -- a bad handler mustn't end the reader
                pass

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_ev.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_ev.set()
        with self.lock:
            s, self.sock = self.sock, None
        if s:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()
        self.connected = False

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive() and not self.stop_ev.is_set())

    def _run(self):
        wait = 1.0
        while not self.stop_ev.is_set():
            try:
                s = self._connect((self.host, self.port), timeout=3)
            except OSError:
                self._emit("state", "waiting for Mercury")
                self.stop_ev.wait(wait)
                wait = min(wait * 2, 15.0)
                continue
            wait = 1.0
            s.settimeout(None)
            with self.lock:
                self.sock = s
            self.connected = True
            self._emit("state", "on")
            reader, lines = KissReader(), Lines()
            try:
                while not self.stop_ev.is_set():
                    data = s.recv(4096)
                    if not data:
                        break
                    for cmd, payload in reader.feed(data):
                        if cmd == CMD_MODEM_FRAME:
                            m = station_message(payload)
                            if m:
                                self._emit("station", m)
                            continue
                        for line in lines.push(payload):
                            self._emit("line", parse_line(line))
            except OSError:
                pass
            self.connected = False
            with self.lock:
                if self.sock is s:
                    self.sock = None
            try:
                s.close()
            except OSError:
                pass
            if not self.stop_ev.is_set():
                self._emit("state", "lost Mercury, reconnecting")
                self.stop_ev.wait(1.0)

    def _send(self, frame):
        with self.lock:
            s = self.sock
            if s is None:
                return False, "The Net isn't connected to Mercury"
            try:
                s.sendall(frame)
            except OSError as e:
                return False, f"Couldn't send: {e}"
        return True, "sent"

    def say(self, mycall, text):
        text = clean_text(text)
        if not text:
            return False, "Nothing to send"
        if not fits(mycall, text):
            return False, f"Too long for one line: {limit(mycall)} characters at most"
        return self._send(kiss(CMD_MESSAGE, line_bytes(mycall, text)))

    def here(self, mycall, freq_hz=0, grid=""):
        try:
            frame = beacon(mycall, freq_hz=freq_hz, grid=grid)
        except ValueError as e:
            return False, str(e)
        return self._send(kiss(CMD_MODEM_FRAME, frame))


def addressed(text, calls):
    """The call a Net line is addressed to, if its first word is one of `calls` (exactly:
    AG7JC is not AG7JC-3), else None. Home's replies start with the station's call
    ("AG7JC-3 copy"), and so do OffGrid's (Answer on the Net)."""
    first = (text or "").strip().split(maxsplit=1)
    if not first:
        return None
    w = first[0].strip(",:;.!?").upper()
    for c in calls:
        if c and w == c.upper():
            return c.upper()
    return None
