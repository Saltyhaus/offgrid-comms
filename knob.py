"""
A USB tuning knob for the radio panel: a cheap USB volume knob, a Contour ShuttleXpress, or any
knob that shows up as an input device. Read straight from /dev/input (no driver, no vendor app),
and held ("grabbed") while the radio panel is open, so turning it tunes the radio instead of
changing the computer's volume. Let go the moment the panel closes.

What each kind sends, and what OffGrid makes of it:
  volume knob   KEY_VOLUMEUP / KEY_VOLUMEDOWN per click, KEY_MUTE on press   -> turn +1/-1, press
  ShuttleXpress REL_DIAL: the jog wheel's position (0-255, wraps)             -> turn by the change
                REL_WHEEL: the shuttle ring, -7..7, held                      -> shuttle (fast tuning)
                its five buttons                                              -> button
  scroll knobs  REL_WHEEL / REL_DIAL as steps                                 -> turn

Reading /dev/input/event* needs permission: a udev rule for that knob (vendor:product) with
TAG+="uaccess" gives it to whoever is logged in at the screen. install_rule() puts it in place
through pkexec (one password box).
"""

import fcntl
import os
import re
import select
import struct
import threading

EV_KEY, EV_REL = 1, 2
REL_HWHEEL, REL_DIAL, REL_WHEEL = 6, 7, 8
KEY_MUTE, KEY_VOLUMEDOWN, KEY_VOLUMEUP = 113, 114, 115
KEY_A, BTN_LEFT, REL_X = 30, 272, 0
EVIOCGRAB = 0x40044590
EVENT = struct.Struct("llHHi")                 # struct input_event on 64-bit Linux
CONTOUR = "0b33"                               # Contour Design (ShuttleXpress / ShuttlePRO)

RULE_PATH = "/etc/udev/rules.d/70-offgrid-knob.rules"     # before 73-seat-late (uaccess)


def _bits(hexwords):
    """A /proc/bus/input 'B:' bitmap ('120013' or 'ffff 0 0') -> set of bit numbers."""
    out, words = set(), hexwords.split()
    for i, w in enumerate(reversed(words)):
        v = int(w, 16)
        for b in range(64):
            if v >> b & 1:
                out.add(i * 64 + b)
    return out


def devices(text=None):
    """Input devices from /proc/bus/input/devices -> [{name, vendor, product, event, keys, rels}]."""
    if text is None:
        try:
            with open("/proc/bus/input/devices") as f:
                text = f.read()
        except OSError:
            return []
    out = []
    for block in text.strip().split("\n\n"):
        d = {"name": "", "vendor": "", "product": "", "event": "", "keys": set(), "rels": set()}
        for line in block.splitlines():
            if line.startswith("N: Name="):
                d["name"] = line[8:].strip().strip('"')
            elif line.startswith("I: "):
                m = re.search(r"Vendor=([0-9a-f]{4}) Product=([0-9a-f]{4})", line)
                if m:
                    d["vendor"], d["product"] = m.groups()
            elif line.startswith("H: Handlers="):
                m = re.search(r"\b(event\d+)\b", line)
                d["event"] = m.group(1) if m else ""
            elif line.startswith("B: KEY="):
                d["keys"] = _bits(line[7:])
            elif line.startswith("B: REL="):
                d["rels"] = _bits(line[7:])
        if d["event"]:
            out.append(d)
    return out


def kind(d):
    """'shuttle', 'volume', 'wheel' -- or None for keyboards, mice and the rest."""
    if d["vendor"] == CONTOUR and REL_DIAL in d["rels"]:
        return "shuttle"
    if KEY_A in d["keys"] or BTN_LEFT in d["keys"] or REL_X in d["rels"]:
        return None                                    # a keyboard or a mouse, not a knob
    if {KEY_VOLUMEUP, KEY_VOLUMEDOWN} <= d["keys"]:
        return "volume"
    if REL_DIAL in d["rels"] or REL_WHEEL in d["rels"]:
        return "wheel"
    return None


def knobs(text=None):
    """The knobs plugged in now: [{..., 'kind', 'id' ('vendor:product'), 'path', 'readable'}]."""
    out = []
    for d in devices(text):
        k = kind(d)
        if not k:
            continue
        path = f"/dev/input/{d['event']}"
        out.append(dict(d, kind=k, id=f"{d['vendor']}:{d['product']}", path=path,
                        readable=os.access(path, os.R_OK)))
    return out


def find(want_id, text=None):
    """The plugged-in knob with this vendor:product (or the first knob when want_id is empty)."""
    ks = knobs(text)
    for k in ks:
        if not want_id or k["id"] == want_id:
            return k
    return None


class Decoder:
    """input_event (type, code, value) -> ('turn', n) / ('press',) / ('button', code) / ('shuttle', p)."""

    def __init__(self, kind_):
        self.kind = kind_
        self.jog = None

    def feed(self, typ, code, value):
        if typ == EV_KEY:
            if code in (KEY_VOLUMEUP, KEY_VOLUMEDOWN) and value in (1, 2):   # press or auto-repeat
                return ("turn", 1 if code == KEY_VOLUMEUP else -1)
            if value == 1:
                return ("press",) if code == KEY_MUTE else ("button", code)
            return None
        if typ != EV_REL:
            return None
        if self.kind == "shuttle":
            if code == REL_DIAL:                        # the jog wheel's position, 8 bits, wraps
                last, self.jog = self.jog, value & 0xFF
                if last is None:
                    return None
                d = (self.jog - last + 128) % 256 - 128
                return ("turn", d) if d else None
            if code == REL_WHEEL:
                return ("shuttle", max(-7, min(7, value)))
            return None
        if code in (REL_DIAL, REL_WHEEL, REL_HWHEEL) and value:
            return ("turn", value)
        return None


class Reader:
    """Reads one knob on a thread and holds it (EVIOCGRAB) until stop(). on_event(ev) is called on
    that thread; hand it to the main loop yourself. on_gone(why) when it's unplugged or unreadable."""

    def __init__(self, knob, on_event, on_gone=None, opener=os.open, grab=True):
        self.knob, self.on_event, self.on_gone = knob, on_event, on_gone
        self.dec = Decoder(knob["kind"])
        self._stop = threading.Event()
        self.fd = opener(knob["path"], os.O_RDONLY | os.O_NONBLOCK)
        if grab:
            try:
                fcntl.ioctl(self.fd, EVIOCGRAB, 1)
            except OSError:
                pass                                   # not held: it still works, the desktop sees it too
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        buf = b""
        why = None
        while not self._stop.is_set():
            try:
                r, _w, _x = select.select([self.fd], [], [], 0.25)
                if not r:
                    continue
                data = os.read(self.fd, EVENT.size * 32)
            except BlockingIOError:
                continue
            except OSError as e:
                why = str(e)
                break
            if not data:
                why = "unplugged"
                break
            buf += data
            while len(buf) >= EVENT.size:
                _s, _us, typ, code, value = EVENT.unpack(buf[:EVENT.size])
                buf = buf[EVENT.size:]
                ev = self.dec.feed(typ, code, value)
                if ev:
                    self.on_event(ev)
        self._close()
        if why and self.on_gone and not self._stop.is_set():
            self.on_gone(why)

    def _close(self):
        fd, self.fd = self.fd, None
        if fd is not None:
            try:
                fcntl.ioctl(fd, EVIOCGRAB, 0)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass

    def stop(self):
        self._stop.set()


# ------------------------------------------------------------ permission (udev rule)

def rule_text(ids):
    return "".join(f'SUBSYSTEM=="input", ATTRS{{idVendor}}=="{v}", ATTRS{{idProduct}}=="{p}", '
                   f'TAG+="uaccess"  # OffGrid tuning knob\n' for v, p in (i.split(":") for i in sorted(set(ids))))


def rule_ids(path=RULE_PATH):
    try:
        text = open(path).read()
    except OSError:
        return set()
    return {f"{v}:{p}" for v, p in re.findall(r'idVendor\}=="([0-9a-f]{4})", ATTRS\{idProduct\}=="([0-9a-f]{4})"',
                                              text)}


def install_rule(knob_id, run=None):
    """Let whoever's at the screen read this knob: the udev rule (keeping any knob already in it),
    then re-trigger input devices. -> (ok, message)."""
    import shutil
    import subprocess
    run = run or subprocess.run
    text = rule_text(rule_ids() | {knob_id})
    script = (f"printf '%s' \"$1\" > {RULE_PATH} && chmod 644 {RULE_PATH} && udevadm control --reload-rules "
              "&& udevadm trigger --subsystem-match=input --action=change")
    if not shutil.which("pkexec"):
        return False, f"pkexec isn't installed. In a terminal: echo '{text.strip()}' | sudo tee {RULE_PATH}"
    try:
        r = run(["pkexec", "/bin/sh", "-c", script, "sh", text], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    if r.returncode == 0:
        return True, "the knob's rule is in place -- unplug it and plug it back in if it still can't be read"
    if r.returncode in (126, 127):
        return False, "the password box was closed -- nothing was changed"
    return False, ((r.stderr or r.stdout or "").strip().splitlines() or ["it didn't install"])[-1]


STEPS = [10, 100, 1_000, 10_000, 100_000, 1_000_000]


def step_label(hz):
    return f"{hz // 1_000_000} MHz" if hz >= 1_000_000 else f"{hz // 1000} kHz" if hz >= 1000 else f"{hz} Hz"


def next_step(hz):
    return STEPS[(STEPS.index(hz) + 1) % len(STEPS)] if hz in STEPS else 1_000
