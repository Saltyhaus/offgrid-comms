"""
Mercury's live status, read from its WebSocket (the one its own UI uses):
ws://127.0.0.1:<ui_port>/websocket, a "status" message every 500 ms.

Almost read-only: the one command OffGrid sends here is set_tx_gain (Dec 28), so a
TX gain change is used at once instead of after a restart; Mercury also saves it
to its ini (docs/WEBSOCKET_API.md 3.4). Otherwise only the pongs and the close
the protocol asks for. Mercury must run with its UI on (-G, which
OffGrid has always passed); without it there's simply no status, and OffGrid
falls back to the TNC lines it always read.

What it adds over the TNC lines (docs/WEBSOCKET_API.md, WEBSOCKET_STATUS.md):
  snr / peer_snr        how we hear them, and how they say they hear us
  peer_hears_mode       the fastest mode they hear us well enough for
  arq_tx/rx_mode        the modes each way, bitrate
  radio_frequency_hz    Mercury's own (cached) read of the dial
  audio_ok/audio_error  the sound card stopped delivering or taking audio
  tx_peak_dbfs          how hot the last frame Mercury sent was
  sync, direction, bytes_transmitted/received, dest_callsign, busy
  freq_offset_hz        the far radio's dial error, from frames that decoded

No dependencies: a small RFC 6455 client on a plain socket.
"""

import base64
import configparser
import hashlib
import json
import os
import socket
import struct
import threading
import time

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
DEFAULT_PORT = 10000
STALE_S = 3.0               # no status for this long: treat as none
RETRY_S = 2.0
PEER_LOW, PEER_HIGH = -24, 38   # the ends of the report's range: "-24 or worse", "+38 or better"


# ------------------------------------------------------------ which port

def ui_port(cmd=None, ini=None):
    """-U <port> on Mercury's command line, else [main] ui_port in its mercury.ini, else 10000."""
    cmd = list(cmd or [])
    if "-U" in cmd:
        try:
            return int(cmd[cmd.index("-U") + 1])
        except (ValueError, IndexError):
            pass
    if ini and os.path.isfile(ini):
        cp = configparser.ConfigParser(inline_comment_prefixes=(";", "#"), strict=False)
        try:
            cp.read(ini)
            return cp.getint("main", "ui_port", fallback=DEFAULT_PORT)
        except (configparser.Error, ValueError):
            pass
    return DEFAULT_PORT


# ------------------------------------------------------------ the client

class StatusClient:
    """Keeps a connection to Mercury's WebSocket while running; latest() is the newest status."""

    def __init__(self, port=DEFAULT_PORT, host="127.0.0.1"):
        self.host, self.port = host, int(port)
        self._st, self._at = None, 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sock = None
        self._thread = None
        self.connected = False

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="mercury-status")
        self._thread.start()

    def stop(self):
        self._stop.set()
        s = self._sock
        if s is not None:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        with self._lock:
            self._st, self._at = None, 0.0
        self.connected = False

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def latest(self, now=None):
        """The newest status dict, or None if there's been none for STALE_S."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if self._st is None or now - self._at > STALE_S:
                return None
            return dict(self._st)

    def feed(self, msg, now=None):
        """One text message from Mercury (also how tests drive it)."""
        try:
            d = json.loads(msg)
        except ValueError:
            return
        if isinstance(d, dict) and d.get("type") == "status":
            with self._lock:
                self._st, self._at = d, time.monotonic() if now is None else now

    def set_tx_gain(self, db):
        """Mercury's live TX gain (set_tx_gain, clamped by Mercury to -20..+20 dB). True if it went
        out on a connected socket -- Mercury answers {"status":"ok"}, which isn't waited for."""
        s = self._sock
        if s is None or not self.connected:
            return False
        msg = json.dumps({"command": "set_tx_gain", "value": f"{float(db):.1f}"}).encode()
        try:
            _send(s, 0x1, msg, strict=True)
        except OSError:
            return False
        return True

    def _run(self):
        while not self._stop.is_set():
            try:
                self._session()
            except (OSError, ValueError, struct.error):
                pass
            self.connected = False
            s, self._sock = self._sock, None
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
            self._stop.wait(RETRY_S)

    def _session(self):
        s = socket.create_connection((self.host, self.port), timeout=3)
        self._sock = s
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall((f"GET /websocket HTTP/1.1\r\nHost: {self.host}:{self.port}\r\nUpgrade: websocket\r\n"
                   f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = s.recv(1024)
            if not chunk:
                raise ConnectionResetError("closed during the handshake")
            head += chunk
            if len(head) > 16384:
                raise ValueError("handshake too long")
        head, rest = head.split(b"\r\n\r\n", 1)
        lines = head.decode(errors="replace").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise ValueError(f"no upgrade: {lines[0]}")
        want = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        got = next((ln.split(":", 1)[1].strip() for ln in lines[1:] if ln.lower().startswith("sec-websocket-accept:")),
                   "")
        if got != want:
            raise ValueError("bad Sec-WebSocket-Accept")
        s.settimeout(STALE_S + 2)
        self.connected = True
        r = _Reader(s, rest)
        parts, op0 = [], None
        while not self._stop.is_set():
            fin, op, payload = r.frame()
            if op == 0x8:                                   # close: answer it and go
                _send(s, 0x8, payload[:2])
                return
            if op == 0x9:                                   # ping
                _send(s, 0xA, payload)
                continue
            if op == 0xA:
                continue
            if op in (0x1, 0x2):
                parts, op0 = [payload], op
            elif op == 0x0:
                parts.append(payload)
            if fin and op0 == 0x1:
                self.feed(b"".join(parts).decode(errors="replace"))
            if fin:
                parts, op0 = [], None                       # binary (the waterfall): not ours, dropped


class _Reader:
    def __init__(self, s, rest=b""):
        self.s, self.buf = s, rest

    def _take(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise ConnectionResetError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def frame(self):
        b1, b2 = self._take(2)
        fin, op = bool(b1 & 0x80), b1 & 0x0F
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._take(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._take(8))[0]
        if n > 8 * 1024 * 1024:
            raise ValueError("frame too large")
        mask = self._take(4) if b2 & 0x80 else None
        data = self._take(n)
        if mask:
            data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
        return fin, op, data


def _send(s, op, payload=b"", strict=False):
    """A client frame: always masked (RFC 6455). strict: let a send error through."""
    mask = os.urandom(4)
    n = len(payload)
    head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n))
    try:
        s.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))
    except OSError:
        if strict:
            raise


# ------------------------------------------------------------ what it means

def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def in_session(st):
    return bool(st) and (bool(st.get("sync")) or st.get("busy") == "arq")


def link(st):
    """The two-way meter: {"we", "they", "they_edge", "they_mode", "tx_mode", "rx_mode", "bps"}.
    we/they are dB or None; they_edge is "low"/"high" at the ends of the peer's report range."""
    if not st:
        return None
    we = num(st.get("snr"))
    they = num(st.get("peer_snr")) if st.get("peer_snr_valid") else None
    edge = None
    if they is not None:
        edge = "low" if they <= PEER_LOW else ("high" if they >= PEER_HIGH else None)
    bps = num(st.get("bitrate"))
    on = in_session(st)
    # outside a session Mercury keeps the last frame's SNR (and starts at 0.0 before any) and reports its
    # idle modes (DATAC15 / DATAC3 on a real 1.9.28 with nothing going on): not a reading of any link
    return {"we": we if on else None, "they": they, "they_edge": edge,
            "they_mode": (st.get("peer_hears_mode") or "") if on else "",
            "tx_mode": (st.get("arq_tx_mode") or "") if on else "",
            "rx_mode": (st.get("arq_rx_mode") or "") if on else "", "bps": bps if (bps and on) else None}


def db_text(v, edge=None):
    if v is None:
        return "--"
    if edge == "low":
        return f"≤{PEER_LOW:+d} dB"
    if edge == "high":
        return f"≥{PEER_HIGH:+d} dB"
    return f"{v:+.0f} dB"


def colour(db):
    """The colours OffGrid has always used for SNR."""
    if db is None:
        return "gray"
    return "green" if db >= 8 else ("orange" if db >= 0 else "red")


def one_way(lk):
    """'we hear them only' / 'they hear us only' / None -- the thing to notice at a glance."""
    if not lk:
        return None
    if lk["we"] is not None and lk["they"] is None:
        return None                     # they haven't reported yet: not a verdict
    if lk["we"] is not None and lk["they"] is not None:
        if lk["we"] >= 0 and lk["they"] < -10:
            return "they barely hear us"
        if lk["they"] >= 0 and lk["we"] < -10:
            return "we barely hear them"
    return None


def freq(st):
    """(hz, age_s) of Mercury's own read of the dial, or (None, None)."""
    hz = num((st or {}).get("radio_frequency_hz"))
    age = num((st or {}).get("radio_frequency_age_ms"))
    return (int(hz), (age / 1000.0) if age is not None else None) if hz else (None, None)


def audio(st):
    """(ok, error) -- ok None when unknown."""
    if not st or "audio_ok" not in st:
        return None, ""
    return bool(st.get("audio_ok")), (st.get("audio_error") or "")


def tx_peak(st):
    """dBFS of the last frame Mercury sent, or None before it has sent one."""
    v = num((st or {}).get("tx_peak_dbfs"))
    return None if v is None or v <= -119 else round(v, 1)


CLIP_DB = -0.5      # at or above: clipping on the way out (splatter, ALC)
HOT_DB = -3.0       # above: no headroom left
QUIET_DB = -30.0    # below: Mercury's own TX gain is turned way down


def tx_level(peak):
    """(colour, note) for the last transmission's peak, or None when there's nothing to say."""
    if peak is None:
        return None
    if peak >= CLIP_DB:
        return "red", (f"Mercury's last transmission peaked at {peak:+.1f} dBFS -- it's clipping, which "
                       "splatters and upsets the radio's ALC. Lower Mercury's TX gain.")
    if peak > HOT_DB:
        return "orange", f"Mercury's last transmission peaked at {peak:+.1f} dBFS: little headroom left."
    if peak < QUIET_DB:
        return "orange", (f"Mercury's last transmission peaked at only {peak:+.1f} dBFS: its TX gain is turned "
                          "way down, so very little reaches the radio.")
    return "green", f"Mercury's last transmission peaked at {peak:+.1f} dBFS (healthy)."


def foff(st, max_age_s=120):
    """The far radio's dial error in Hz from a recent decoded frame, or None."""
    v = num((st or {}).get("freq_offset_hz"))
    age = num((st or {}).get("freq_offset_age_ms"))
    if v is None or (age is not None and age / 1000.0 > max_age_s):
        return None
    return round(v)


class Progress:
    """Bytes each way since the link came up (Mercury's counters may run on across sessions)."""

    def __init__(self):
        self.base = None

    def update(self, st):
        """{"dir", "tx", "rx", "peer"} while in a session, else None."""
        if not in_session(st):
            self.base = None
            return None
        tx, rx = int(num(st.get("bytes_transmitted")) or 0), int(num(st.get("bytes_received")) or 0)
        if self.base is None or tx < self.base[0] or rx < self.base[1]:
            self.base = (tx, rx)
        return {"dir": "tx" if st.get("direction") == "tx" else "rx", "tx": tx - self.base[0],
                "rx": rx - self.base[1], "peer": st.get("dest_callsign") or ""}


def size_text(n):
    return f"{n} B" if n < 1000 else (f"{n / 1000:.1f} kB" if n < 1_000_000 else f"{n / 1e6:.2f} MB")


def progress_text(p):
    if not p:
        return ""
    bits = []
    if p["tx"]:
        bits.append(f"↑{size_text(p['tx'])}")
    if p["rx"]:
        bits.append(f"↓{size_text(p['rx'])}")
    return " ".join(bits)
