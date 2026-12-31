#!/usr/bin/env python3
"""
tnc_rfcomm.py MAC CHANNEL LINK [WAKE] [reset] -- connect to a Bluetooth Classic KISS TNC
(the Anytone D890UV's KISS port, a Mobilinkd TNC4, a TH-D74/D75, a UV-PRO)
straight over an RFCOMM socket, bridge it to a pseudo-terminal, and point
LINK at it -- the same way tnc_ble.py does for Bluetooth LE.

No `rfcomm bind`, so no root and no sudoers rule: an ordinary user may open
an RFCOMM connection to a paired device. Anything that opens LINK
(Reticulum's KISSInterface, OffGrid's APRS chat, TNC Test) talks KISS to the
TNC as if it were a serial port.

Started and stopped by OffGrid (tnc.py); prints "connected" once the link is
up and exits when the TNC goes away (OffGrid's reconnect takes it from there).

ctl=PATH (a Benshi radio, the UV-PRO): the radio's own command frames (GAIA, 0xFF 0x01,
between KISS frames) are taken out of the stream and offered on a private Unix socket
at PATH, and frames written there go to the radio -- between KISS frames only. So
OffGrid can read and set the radio whoever holds the KISS side: APRS or Reticulum (MESH).
"""

import errno
import os
import stat
import pty
import select
import signal
import socket
import sys
import time
import tty

WHY = {
    errno.EHOSTDOWN: "not answering -- is it on, in range, and its Bluetooth on?",
    errno.EHOSTUNREACH: "not answering -- is it on, in range, and its Bluetooth on?",
    errno.ECONNREFUSED: "refused the connection -- wrong RFCOMM channel? Or switch the radio off and on",
    errno.ETIMEDOUT: "didn't answer in time -- is it on and in range?",
    errno.EACCES: "refused: is it paired? (bluetoothctl: pair, then trust)",
    errno.EPERM: "refused: is it paired? (bluetoothctl: pair, then trust)",
    errno.EBUSY: "busy -- another program (or an old rfcomm bind) holds it: sudo rfcomm release all",
}


def _point(link, target):
    tmp = link + ".tmp"
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    os.symlink(target, tmp)
    os.replace(tmp, link)


FEND = 0xC0


def gaia_len(buf, i=0):
    """Total length of the GAIA frame at buf[i:], or None if it isn't all there yet (benshi.py)."""
    if len(buf) - i < 4:
        return None
    n = 4 + 4 + buf[i + 3] + (1 if buf[i + 2] & 1 else 0)
    return n if len(buf) - i >= n else None


class Splitter:
    """Radio -> computer: takes the radio's command frames out of the stream; every other
    byte passes through untouched. A command frame starts 0xFF 0x01 where a KISS frame
    could start (no KISS data has begun since the last FEND)."""

    def __init__(self):
        self.buf, self.content = b"", False

    def feed(self, data):
        buf, out, frames, i = self.buf + data, bytearray(), [], 0
        while i < len(buf):
            b = buf[i]
            if not self.content and b == 0xFF:
                if i + 1 >= len(buf):
                    break                                   # maybe the start of one: wait
                if buf[i + 1] == 0x01:
                    n = gaia_len(buf, i)
                    if n is None:
                        break
                    frames.append(bytes(buf[i:i + n]))
                    i += n
                    continue
            out.append(b)
            self.content = b != FEND
            i += 1
        self.buf = bytes(buf[i:])
        return bytes(out), frames


class Gate:
    """Computer -> radio: knows whether a KISS frame is half sent, so a command frame
    never lands in the middle of one."""

    def __init__(self):
        self.content = False

    def feed(self, data):
        for b in data:
            self.content = b != FEND

    def between(self):
        return not self.content


class TxHold:
    """Computer -> radio while OffGrid has the UV-PRO on a net: whole KISS frames from APRS or
    Reticulum are dropped (nothing goes out on the net's frequency); a frame already on its way
    when the hold starts is finished, and dropping ends at a frame's end. Command frames still go.
    The command socket turns it on and off: 0xFF 0x02 0x01 (hold) / 0xFF 0x02 0x00 (release)."""

    def __init__(self, gate):
        self.gate, self.on, self.dropping = gate, False, False

    def feed(self, data):
        """-> the bytes to send to the radio."""
        if not (self.on or self.dropping or self.gate.content):
            self.gate.feed(data)
            return data
        out = bytearray()
        for b in data:
            if self.gate.content:                       # a frame already on its way: finish it
                out.append(b)
                self.gate.content = b != FEND
            elif self.on or self.dropping:              # held: drop whole frames
                self.dropping = b != FEND
            else:
                out.append(b)
                self.gate.content = b != FEND
        return bytes(out)


HOLD = 0x02


def _listen(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    old = os.umask(0o077)                                   # only this user may talk to the radio
    try:
        ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        ls.bind(path)
    finally:
        os.umask(old)
    ls.listen(4)
    ls.setblocking(False)
    return ls


def _put(master, data):
    """Received KISS to the pseudo-terminal. Full (no program has it open to read): dropped."""
    try:
        os.write(master, data)
    except BlockingIOError:
        pass


def bridge(sock, link, stop=None, ctl=None):
    """Copy bytes both ways between the connected socket and a new
    pseudo-terminal that LINK points at, until either side closes. Returns
    why it ended. ctl: path of the command socket (see the top)."""
    master, slave = pty.openpty()
    tty.setraw(master)
    tty.setraw(slave)
    # keep the slave open ourselves: when a program closes LINK and opens it
    # again, the master would otherwise read EIO and end the bridge
    _point(link, os.ttyname(slave))
    ls = _listen(ctl) if ctl else None
    clients, cbuf, queue = [], {}, []
    split, gate = Splitter(), Gate()
    hold = TxHold(gate)
    print("connected", flush=True)
    sock.setblocking(False)
    os.set_blocking(master, False)      # nobody reading the KISS side (a net, VHF off): drop, never stall
    try:
        while not (stop and stop()):
            r, _w, _x = select.select([sock, master] + ([ls] if ls else []) + clients, [], [], 0.5)
            if sock in r:
                try:
                    data = sock.recv(4096)
                except BlockingIOError:
                    data = None
                except OSError as e:
                    return f"link lost: {e.strerror or e}"
                if data == b"":
                    return "the TNC closed the link"
                if data:
                    if ls is None:
                        _put(master, data)
                    else:
                        out, frames = split.feed(data)
                        if out:
                            _put(master, out)
                        for f in frames:
                            for c in list(clients):
                                try:
                                    c.sendall(f)
                                except OSError:
                                    clients.remove(c)
                                    cbuf.pop(c, None)
                                    c.close()
            if master in r:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    data = b""
                if data:
                    data = hold.feed(data)
                    if data:
                        sock.sendall(data)
            if ls is not None and ls in r:
                try:
                    c, _a = ls.accept()
                    c.setblocking(False)
                    clients.append(c)
                    cbuf[c] = b""
                except OSError:
                    pass
            for c in [c for c in clients if c in r]:
                try:
                    got = c.recv(4096)
                except BlockingIOError:
                    continue
                except OSError:
                    got = b""
                if not got:
                    clients.remove(c)
                    cbuf.pop(c, None)
                    c.close()
                    continue
                b = cbuf[c] + got
                while b:
                    if b[0] != 0xFF:                        # not a command frame: drop a byte, resync
                        b = b[1:]
                        continue
                    if len(b) >= 2 and b[1] == HOLD:        # OffGrid: hold / release the KISS side (a net)
                        if len(b) < 3:
                            break
                        hold.on = b[2] == 1
                        print("tx held" if hold.on else "tx released", flush=True)
                        b = b[3:]
                        continue
                    n = gaia_len(b)
                    if n is None:
                        break
                    queue.append(b[:n])
                    b = b[n:]
                cbuf[c] = b
            while queue and gate.between():
                sock.sendall(queue.pop(0))
        return "stopped"
    finally:
        for c in clients:
            c.close()
        if ls is not None:
            ls.close()
            try:
                if stat.S_ISSOCK(os.lstat(ctl).st_mode):
                    os.unlink(ctl)
            except OSError:
                pass
        try:
            if os.path.islink(link) and os.readlink(link) == os.ttyname(slave):
                os.unlink(link)
        except OSError:
            pass
        for fd in (master, slave):
            try:
                os.close(fd)
            except OSError:
                pass


def _open(mac, channel, timeout):
    s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    s.settimeout(timeout)
    try:
        s.connect((mac, int(channel)))
    except OSError:
        s.close()
        raise
    s.settimeout(None)
    return s


WAKE_TIMEOUT_S = 6


def _woken(mac, channel, timeout, wake, opener, pause):
    try:
        return opener(mac, channel, timeout)
    except OSError as e:
        if e.errno != errno.ECONNREFUSED or not wake or int(wake) == int(channel):
            raise
        first = e
    try:
        opener(mac, wake, min(timeout, WAKE_TIMEOUT_S)).close()   # a stuck radio can sit on it
    except OSError:
        raise first
    time.sleep(pause)
    return opener(mac, channel, timeout)


def reset_adapter(run=None, sleep=time.sleep):
    """Switch this computer's Bluetooth off and on (bluetoothctl, no password)."""
    import subprocess
    run = run or subprocess.run
    for argv, wait in ((["bluetoothctl", "power", "off"], 2), (["bluetoothctl", "power", "on"], 5)):
        try:
            run(argv, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
        sleep(wait)


def connect(mac, channel, timeout=20, wake=1, opener=None, pause=1.0, reset=None):
    """Connect to CHANNEL. If the radio refuses it, open and close channel WAKE
    first and try once more: the BTECH UV-PRO turns its KISS port (channel 4)
    down until something has connected to its channel 1 since it powered up
    (Dec 15: straight to 4 refused; 1, close, then 4 worked). wake=0 never does.

    Once a connection to the UV-PRO has closed, it refuses every channel until
    this computer's Bluetooth is switched off and on (a disconnect isn't enough;
    Dec 15) -- and Bluetooth TNCs in general have always needed that now and
    then. reset() does it, then the whole try runs once more."""
    opener = opener or _open
    try:
        return _woken(mac, channel, timeout, wake, opener, pause)
    except OSError as e:
        if e.errno != errno.ECONNREFUSED or reset is None:
            raise
    print("refused -- switching Bluetooth off and on", flush=True)
    reset()
    return _woken(mac, channel, timeout, wake, opener, pause)


def main():
    if len(sys.argv) < 4:
        print("usage: tnc_rfcomm.py MAC CHANNEL LINK [WAKE] [reset] [ctl=PATH]", flush=True)
        return 2
    mac, channel, link = sys.argv[1].upper(), sys.argv[2], sys.argv[3]
    extra = sys.argv[4:]
    wake = next((int(a) for a in extra if a.isdigit()), 1)
    reset = reset_adapter if "reset" in extra else None
    ctl = next((a[4:] for a in extra if a.startswith("ctl=")), None)
    stopping, up = [], []

    def on_stop(*_a):
        if not up:                       # still connecting or resetting: go now, don't hold the radio
            raise SystemExit(0)
        stopping.append(1)
    for sg in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sg, on_stop)
    try:
        sock = connect(mac, channel, wake=wake, reset=reset)
    except OSError as e:
        print(f"{mac} channel {channel}: {WHY.get(e.errno, e.strerror or str(e))}", flush=True)
        return 1
    up.append(1)
    try:
        why = bridge(sock, link, stop=lambda: bool(stopping), ctl=ctl)
    finally:
        sock.close()
    print(why, flush=True)
    return 0 if why == "stopped" else 3


if __name__ == "__main__":
    sys.exit(main())
