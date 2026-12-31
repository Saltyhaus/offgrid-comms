"""
Set drive: Mercury's TUNE tone (docs/TNC.md, "TUNE"; in 1.9.28 and newer).

Mercury keys the radio and holds a steady 1000 Hz tone at an absolute level
at the sound card (dBFS), *not* through tx_gain_db, so it is a fixed reference
to set that gain against: raise the tone until the radio's ALC just starts to
move, and Mercury's data should peak about there.

  TUNE -15   key, tone at -15 dBFS (again: new level, timer restarts)
  TUNE OFF   stop and unkey
  refused (WRONG) with a link up or a burst in flight

The tone stops by itself after 60 s, but a dropped control socket does NOT
stop it, so stop() always sends TUNE OFF, on a new connection if it must.

The control port takes one program at a time and mercury-connector holds it:
the window pauses mail while the tone runs and resumes it after (Dec 26).
"""
import socket
import time

LIMIT_S = 60             # Mercury's own safety stop
LEVEL_MIN, LEVEL_MAX = -40, 0
DEFAULT_LEVEL = -15
GAIN_MIN, GAIN_MAX = -20.0, 0.0      # Mercury takes -20..+20; above 0 the modem clips, and the slider stops at 0


def clamp_level(v):
    try:
        v = int(round(float(v)))
    except (TypeError, ValueError):
        return DEFAULT_LEVEL
    return min(max(v, LEVEL_MIN), LEVEL_MAX)


def suggest_gain(gain_now, alc_level, last_peak):
    """The tx_gain_db that puts Mercury's data peaks at the tone level where the
    ALC started to move. gain_now None = Mercury's default, 0 dB. None if there is
    no measured data peak yet (Mercury hasn't sent a frame since it started)."""
    if last_peak is None or alc_level is None:
        return None
    try:
        g = (0.0 if gain_now is None else float(gain_now)) + float(alc_level) - float(last_peak)
    except (TypeError, ValueError):
        return None
    g = min(max(g, GAIN_MIN), GAIN_MAX)
    return round(g * 2) / 2


class Tuner:
    """One control connection to Mercury for the tone. Not thread-safe: use it
    from one thread at a time."""

    def __init__(self, port, host="127.0.0.1", connect=socket.create_connection, timeout=4.0):
        self.port, self.host, self._connect, self.timeout = int(port), host, connect, timeout
        self.sock = None
        self.level = None
        self.started = None        # time.monotonic() of the last TUNE <level>

    # -- the wire ----------------------------------------------------------------

    def _open(self):
        s = self._connect((self.host, self.port), timeout=self.timeout)
        s.settimeout(self.timeout)
        return s

    @staticmethod
    def _answer(s, want=("OK", "WRONG")):
        """Read lines until OK or WRONG; Mercury's other lines (PTT ON, IAMALIVE,
        BUFFER ...) may come first."""
        buf = b""
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            chunk = s.recv(256)
            if not chunk:
                raise OSError("Mercury closed the connection")
            buf += chunk
            while b"\r" in buf or b"\n" in buf:
                cut = min(i for i in (buf.find(b"\r"), buf.find(b"\n")) if i >= 0)
                line, buf = buf[:cut].decode("ascii", "replace").strip(), buf[cut + 1:]
                if line in want:
                    return line
        raise OSError("no answer from Mercury")

    def _send(self, s, text):
        s.sendall(text.encode("ascii") + b"\r")
        return self._answer(s)

    # -- what the window calls ------------------------------------------------------

    def start(self, level):
        """Key and hold the tone at level dBFS, or change the level. (ok, message)."""
        level = clamp_level(level)
        try:
            if self.sock is None:
                self.sock = self._open()
            got = self._send(self.sock, f"TUNE {level}")
        except OSError as e:
            self._drop()
            return False, f"Couldn't reach Mercury's control port: {e}"
        if got != "OK":
            return False, ("Mercury refused the tone: a link is up or it's transmitting. "
                           "Wait for it to finish, then try again.")
        self.level, self.started = level, time.monotonic()
        return True, f"Tone at {level} dBFS"

    def relevel(self, level, pause=0.3):
        """A new level with the tone on. Mercury 1.9.29 refuses a re-issued TUNE while its own
        tone is keyed (it counts the tone as "transmitting"; fix sent upstream Dec 28), so on a
        refusal: TUNE OFF, a moment, then the tone again at the new level. (ok, message)."""
        ok, msg = self.start(level)
        if ok or self.started is None:
            return ok, msg
        self.stop()
        time.sleep(pause)
        ok, msg = self.start(level)
        return ok, (msg + " (re-keyed)") if ok else msg

    def left_s(self, now=None):
        if self.started is None:
            return 0
        now = time.monotonic() if now is None else now
        return max(0, int(round(LIMIT_S - (now - self.started))))

    def stop(self):
        """TUNE OFF, always: on this connection, or a new one if it broke. (ok, message)."""
        was = self.started is not None
        self.started = None
        for attempt in (0, 1):
            try:
                if self.sock is None:
                    self.sock = self._open()
                self._send(self.sock, "TUNE OFF")
                self._drop()
                return True, "Tone off" if was else "Not transmitting"
            except OSError:
                self._drop()
        return False, ("Couldn't tell Mercury to stop the tone -- it stops by itself within "
                       f"{LIMIT_S} s. Check the radio isn't still transmitting.")

    def _drop(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
