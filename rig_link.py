"""One open connection to each rigctld, shared by everything in OffGrid that talks to it.

rigctld up to Hamlib 4.7 tears a client down by closing its socket three times (fclose of the
read stream, of the write stream, then close). A client that connects in between can have its
socket closed under it -- Mercury's rig_open() then waits until rigctld goes away -- and with
enough coming and going the heap is corrupted and rigctld aborts ("corrupted size vs. prev_size",
SIGABRT). The Radios page used to open a connection every 2.5 s and the dial ran a whole rigctl
per step, so OffGrid was the one doing the coming and going. Now it connects once per rigctld
and keeps the connection until that rigctld goes away.

Extended protocol ("+f", "+\\set_freq 14105000"): every reply ends with "RPRT n", which is how we
know where one answer stops, without waiting out a timeout.
"""

import socket
import threading
import time

HOST = "127.0.0.1"


class RigLink:
    def __init__(self, port, connect=socket.create_connection):
        self.port = int(port)
        self._connect = connect
        self._sock = None
        self._buf = b""
        self._lock = threading.Lock()

    @property
    def connected(self):
        return self._sock is not None

    def close(self):
        with self._lock:
            self._drop()

    def _drop(self):
        s, self._sock, self._buf = self._sock, None, b""
        if s is not None:
            try:
                s.close()
            except OSError:
                pass

    def _open(self, timeout):
        self._sock = self._connect((HOST, self.port), timeout=timeout)
        self._buf = b""

    def _exchange(self, cmds, timeout):
        s = self._sock
        s.settimeout(timeout)
        s.sendall(("\n".join(cmds) + "\n").encode())
        want, got, end = len(cmds), b"", time.monotonic() + timeout
        buf = self._buf
        while buf.count(b"RPRT") < want:
            if time.monotonic() >= end:
                raise socket.timeout("rigctld didn't answer in time")
            chunk = s.recv(4096)
            if not chunk:
                raise ConnectionResetError("rigctld closed the connection")
            buf += chunk
        # keep anything after the last answer we asked for (shouldn't be any)
        cut, n = 0, 0
        while n < want:
            i = buf.index(b"RPRT", cut)
            j = buf.find(b"\n", i)
            cut = len(buf) if j < 0 else j + 1
            n += 1
        got, self._buf = buf[:cut], buf[cut:]
        return got.decode(errors="replace")

    def ask(self, cmds, timeout=3.0):
        """Send extended-protocol commands; the raw reply text, or '' if rigctld isn't there.
        A connection rigctld dropped (it restarted, the radio was replugged) is opened again once."""
        with self._lock:
            for attempt in (0, 1):
                try:
                    if self._sock is None:
                        self._open(timeout)
                    return self._exchange(cmds, timeout)
                except OSError:
                    self._drop()                  # a half-read answer can't be trusted: start clean
                    if attempt:
                        return ""
            return ""


_links = {}
_links_lock = threading.Lock()


def link(port):
    with _links_lock:
        lk = _links.get(int(port))
        if lk is None:
            lk = _links[int(port)] = RigLink(port)
        return lk


def ask(port, cmds, timeout=3.0):
    return link(port).ask(cmds, timeout)


def close(port):
    """Before stopping a rigctld: let go cleanly first, so it isn't tearing us down as it exits."""
    with _links_lock:
        lk = _links.pop(int(port), None)
    if lk:
        lk.close()


def close_all():
    with _links_lock:
        lks = list(_links.values())
        _links.clear()
    for lk in lks:
        lk.close()


def set_freq(port, hz, timeout=5.0):
    """(ok, message) -- the dial's set, through the shared connection."""
    text = ask(port, [f"+\\set_freq {int(hz)}"], timeout)
    if not text:
        return False, f"rigctld on {port} didn't answer"
    for line in text.splitlines():
        if line.startswith("RPRT"):
            return (True, "ok") if line.split()[1:2] == ["0"] else (False, f"rigctld said {line.strip()}")
    return False, "no answer"


def get_freq(port, timeout=3.0):
    """Hz, or 0."""
    text = ask(port, ["+f"], timeout)
    for line in text.splitlines():
        if line.startswith("Frequency:"):
            try:
                return int(float(line.split(":", 1)[1]))
            except ValueError:
                return 0
    return 0
