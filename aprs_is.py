"""
RX iGate: what this station hears on APRS goes up to an APRS-IS server --
the public network (rotate.aprs2.net, which aprs.fi shows) or your own
aprsc (home, the Zima board). Receive only: nothing from the internet is
ever transmitted on RF.

Packets are passed on as heard, with ",qAR,<your call>" added (the APRS-IS
way of saying "an RX iGate heard this"). Never passed on: packets that came
from the internet (TCPIP/TCPXX in the path), ones marked NOGATE or RFONLY,
and queries.
"""

import queue
import socket
import threading
import time

PUBLIC = ("rotate.aprs2.net", 14580)
NO_GATE = ("TCPIP", "TCPXX", "NOGATE", "RFONLY")
VERSION = "OffGridComms 1"
TOCALL = "APZOGC"


def passcode(call):
    """The APRS-IS passcode for a callsign (public algorithm, SSID ignored)."""
    c = call.split("-")[0].upper()
    h = 0x73E2
    for i in range(0, len(c), 2):
        h ^= ord(c[i]) << 8
        if i + 1 < len(c):
            h ^= ord(c[i + 1])
    return h & 0x7FFF


def tnc2(p, igate_call):
    """A heard packet as an APRS-IS line, or None if it mustn't be gated."""
    path = [x for x in p["path"] if x]
    if any(x.rstrip("*").split("-")[0] in NO_GATE for x in path):
        return None
    info = p["info"]
    if not info or info[0] == "?":
        return None
    if info[0] == "}" and any(t in info.split(":", 1)[0] for t in ("TCPIP", "TCPXX")):
        return None
    if "\r" in info or "\n" in info:
        info = info.replace("\r", " ").replace("\n", " ")
    return f"{p['src']}>{p['dst']}{''.join(',' + x for x in path)},qAR,{igate_call}:{info}"


class IGate:
    """Holds the APRS-IS connection on its own thread and sends what it's
    given; reconnects by itself. status() says how it's doing."""

    def __init__(self, call, host, port, log=print, code=None):
        self.call, self.host, self.port, self.log = call.upper(), host, int(port), log
        self.code = int(code) if str(code or "").strip().lstrip("-").isdigit() else passcode(call)
        self.q = queue.Queue(maxsize=500)
        self.alive = True
        self.state, self.gated, self.since = "connecting", 0, time.time()
        self.own_sent, self.own_last = 0, 0            # this station's own position, straight to APRS-IS
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()

    def gate(self, p):
        line = tnc2(p, self.call)
        if line:
            try:
                self.q.put_nowait(("gate", line))
            except queue.Full:
                pass
        return line

    def send_own(self, info):
        """This iGate's own packet (its position), sent straight to APRS-IS --
        nothing goes on the air. Returns the line."""
        line = f"{self.call}>{TOCALL},TCPIP*:{info}"
        try:
            self.q.put_nowait(("own", line))
        except queue.Full:
            return None
        return line

    def status(self):
        if self.state == "up":
            own = f" · own position sent {time.strftime('%H:%M', time.localtime(self.own_last))}" if self.own_last else ""
            return f"connected to {self.host}:{self.port} · {self.gated} gated{own}"
        return f"{self.state} ({self.host}:{self.port})"

    def stop(self):
        self.alive = False

    SHORT_S = 60                     # a connection cut off sooner than this backs off

    def _run(self):
        wait = 5
        up_at = None
        while self.alive:
            try:
                s = socket.create_connection((self.host, self.port), timeout=10)
            except OSError as e:
                self.state = f"can't reach the server: {e.strerror or e} -- retrying"
                self._sleep(wait)
                wait = min(wait * 2, 300)
                continue
            try:
                s.settimeout(1)
                s.sendall(f"user {self.call} pass {self.code} vers {VERSION} filter r/0/0/1\r\n"
                          .encode())
                self.state, up_at = "up", time.time()
                self.log(f"[igate] connected to {self.host}:{self.port} as {self.call}")
                last_rx = time.time()
                while self.alive:
                    try:
                        data = s.recv(4096)
                        if not data:
                            raise OSError("the server closed the connection")
                        last_rx = time.time()
                        if b"unverified" in data.lower():
                            self.state = "logged in but unverified -- packets won't be gated"
                    except socket.timeout:
                        pass
                    if time.time() - last_rx > 120:            # servers send a comment line every 20 s
                        raise OSError("nothing from the server for 2 min")
                    while True:
                        try:
                            line = self.q.get_nowait()
                        except queue.Empty:
                            break
                        kind, line = line
                        s.sendall((line + "\r\n").encode("latin-1", "replace"))
                        if kind == "own":
                            self.own_sent, self.own_last = self.own_sent + 1, time.time()
                        else:
                            self.gated += 1
            except OSError as e:
                short = up_at is None or time.time() - up_at < self.SHORT_S
                # cut off again soon after logging in -- another login with this callsign (the server keeps
                # one) or a server that won't have us: wait longer each time instead of fighting it
                wait = min(wait * 2, 300) if short else 5
                self.state = f"lost the server: {e} -- reconnecting in {wait} s"
                if short and wait >= 20:
                    self.state += f" (cut off again soon after logging in -- is {self.call} logged in elsewhere?)"
                self.log(f"[igate] {self.state}")
                up_at = None
            finally:
                try:
                    s.close()
                except OSError:
                    pass
            self._sleep(wait)

    def _sleep(self, n):
        end = time.time() + n
        while self.alive and time.time() < end:
            time.sleep(0.5)
