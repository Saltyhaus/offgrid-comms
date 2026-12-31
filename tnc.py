"""
TNCs: the KISS TNCs this station can use for VHF/UHF (Reticulum on the Mesh
tab, and APRS chat).

Kinds:
  rfcomm  Bluetooth Classic serial (SPP), bound to /dev/rfcommN -- the
          Anytone AT-D890UV. Needs the sudoers line shown in TNCs.
  ble     Bluetooth LE KISS (Mobilinkd TNC4 and others using the BLE KISS
          service): tnc_ble.py bridges it to a pseudo-terminal.
  serial  USB / serial port (Mobilinkd TNC4 over USB, any KISS TNC).
  tcp     KISS over TCP (Direwolf, modem73's KISS port...).

Whichever TNC is in use, ~/.local/share/offgrid-comms/tnc/kiss points at
its device, so Reticulum's KISSInterface can use that one path and follow
the TNC you pick. Bluetooth TNCs connect directly (tnc_rfcomm.py), so there
is no /dev/rfcommN any more: Reticulum must use that path.

Only one program can use a TNC at a time.
"""

import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from bt_kiss import AnytoneKissTnc

HERE = Path(__file__).resolve().parent
LINK = Path.home() / ".local" / "share" / "offgrid-comms" / "tnc" / "kiss"
CTL = LINK.with_name("ctl")             # a UV-PRO's own command socket, beside the KISS link (tnc_rfcomm.py)
BLE_LOG = LINK.parent / "ble-bridge.log"

PRESETS = [
    ("anytone", "Anytone AT-D890UV (Bluetooth)", {"kind": "rfcomm", "channel": 2, "device": "rfcomm0"}),
    ("tnc4-bt", "Mobilinkd TNC4 (Bluetooth)", {"kind": "rfcomm", "channel": 1, "device": "rfcomm1"}),
    ("tnc4-usb", "Mobilinkd TNC4 (USB)", {"kind": "serial", "path": "", "baud": 38400}),
    ("tnc4-ble", "Mobilinkd TNC4 (Bluetooth LE)", {"kind": "ble"}),
    ("thd7x-bt", "Kenwood TH-D74 / D75 (Bluetooth)", {"kind": "rfcomm", "channel": 1, "device": "rfcomm2"}),
    ("thd7x-usb", "Kenwood TH-D74 / D75 (USB)", {"kind": "serial", "path": "", "baud": 9600}),
    ("uvpro-bt", "BTECH UV-PRO / Vero VR-N76 (Bluetooth)", {"kind": "rfcomm", "channel": 4, "device": "rfcomm2"}),
    ("link500-bt", "LiNK500 TNC (Bluetooth)", {"kind": "rfcomm", "channel": 1, "device": "rfcomm3"}),
    ("link500-usb", "LiNK500 TNC (USB)", {"kind": "serial", "path": "", "baud": 115200}),
    ("bt-radio", "Other Bluetooth KISS radio or TNC", {"kind": "rfcomm", "channel": 1, "device": "rfcomm2"}),
    ("digirig-lite", "Digirig Lite / sound card (Direwolf)",
     {"kind": "tcp", "host": "127.0.0.1", "tcp_port": 8001, "direwolf": {"card": "", "ptt": "cm108"}}),
    ("direwolf", "Direwolf (KISS over TCP)", {"kind": "tcp", "host": "127.0.0.1", "tcp_port": 8001}),
    ("serial", "Other USB / serial TNC", {"kind": "serial", "path": "", "baud": 9600}),
    ("tcp", "Other KISS over TCP", {"kind": "tcp", "host": "127.0.0.1", "tcp_port": 8001}),
]
# What to do on the radio itself, shown when one is set up (and in its row)
NOTES = {
    "anytone": "Fine for the mesh, and as its own APRS radio. Not for OffGrid's APRS chat: tested Nov 2026, its "
               "Bluetooth KISS link drops packets both ways -- most of what OffGrid sends never goes on the air, "
               "and it only passes on packets for its own APRS callsign, late. For APRS, use the radio behind a "
               "TNC4 (its own APRS receive off).",
    "thd7x-bt": "On the radio: switch its TNC to KISS mode (the TNC key or the menu), with Bluetooth on. "
                "In KISS mode the radio's own APRS steps aside and everything heard comes through.",
    "thd7x-usb": "On the radio: switch its TNC to KISS mode, and plug in the USB cable -- it shows up as "
                 "/dev/ttyACM0 or similar.",
    "uvpro-bt": "On the radio (or the BTECH app): turn on KISS TNC over Bluetooth (its KISS port is "
                "channel 4; OffGrid wakes it through channel 1 first). While APRS has it, OffGrid "
                "reads the radio's frequency and TUNE puts its VFO on the APRS frequency -- never a memory "
                "channel; turn dual watch off. If Set up finds it only as Bluetooth LE, that needs a small "
                "addition.",
    "digirig-lite": "On the radio: 144.390 MHz (or your APRS frequency), squelch open or just closed, and its "
                    "VOX OFF with CM108 PTT (ON with VOX). Set the volume so packets decode, and the radio's mic "
                    "gain low -- Direwolf's level shows in its log. OffGrid starts Direwolf when you Connect and "
                    "stops it after; nothing is sent unless you send it (no beacons, no digipeating).",
    "bt-radio": "Any radio or TNC that offers KISS over Bluetooth serial (SPP). Set up finds the channel.",
    "link500-bt": "The LiNK500's own modem (DIY599): AFSK 1200 / 9600 on VHF, Robust Packet or 300 baud on HF. "
                  "Bluetooth carries this TNC only -- no audio, no CAT (its only service is Serial Port, "
                  "checked Dec 21). Once, with DIY599's KISS-Tools or a terminal: switch it from Terminal to "
                  "KISS mode (the manual: ESC@KP1, then ESC%ZS to keep it). Set up finds the channel.",
    "link500-usb": "The same TNC over its USB cable: the Teensy port (Teensyduino in /dev/serial/by-id). Put it "
                   "in KISS mode once (see the Bluetooth one). The radio's CAT and sound card are its "
                   "interface profile (Systems > Interfaces), not this.",
}
KINDS = {"rfcomm": "Bluetooth", "ble": "Bluetooth LE", "serial": "USB / serial", "tcp": "TCP"}
MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
FEND, FESC, TFEND, TFESC = 0xC0, 0xDB, 0xDC, 0xDD


# ------------------------------------------------------------ profiles

NONE = "No TNC yet"
PLACEHOLDER = {"kind": "serial", "preset": "serial", "path": "", "baud": 9600, "placeholder": True}


def is_placeholder(p):
    return bool((p or {}).get("placeholder"))


def drop_placeholder(t):
    """When a real TNC is added, the "No TNC yet" stand-in goes."""
    for n in [n for n, p in t.items() if is_placeholder(p)]:
        del t[n]


def profiles(cfg):
    """cfg['tncs'] ({name: profile}), made from the old 'anytone' block the
    first time."""
    t = cfg.get("tncs")
    if isinstance(t, dict) and t and all(p.get("preset") == "anytone" and not p.get("mac") for p in t.values()):
        t = None                              # the made-up Anytone older versions gave a new station
    if not isinstance(t, dict) or not t:
        a = cfg.get("anytone") or {}
        if a.get("mac"):                      # an older config that had the Anytone set up
            t = {"Anytone D890UV": {"kind": "rfcomm", "preset": "anytone", "mac": a["mac"],
                                    "channel": a.get("channel", 2), "device": a.get("device", "rfcomm0"),
                                    "rfcomm_bin": a.get("rfcomm_bin", "/usr/bin/rfcomm")}}
        else:                                 # a new station: nothing set up yet (Set up… replaces this)
            t = {NONE: dict(PLACEHOLDER)}
        cfg["tncs"] = t
    if cfg.get("tnc_active") not in t:
        cfg["tnc_active"] = next(iter(t))
    return t


def remove_profile(cfg, name):
    """Remove a TNC. The active one may go too: the next one takes over, or the
    "No TNC yet" stand-in when none is left. An old 'anytone' block with the
    same address is cleared so it can't come back as a TNC."""
    t = profiles(cfg)
    gone = t.pop(name, None) or {}
    a = cfg.get("anytone")
    if isinstance(a, dict) and a.get("mac") and a.get("mac", "").upper() == (gone.get("mac") or "").upper():
        a["mac"] = ""
    if not t:
        t[NONE] = dict(PLACEHOLDER)
    if cfg.get("tnc_active") not in t:
        cfg["tnc_active"] = next(iter(t))
    return cfg["tnc_active"]


def active_name(cfg):
    profiles(cfg)
    return cfg["tnc_active"]


def new_profile(preset, existing=None):
    """A new TNC from a preset. A Bluetooth serial one gets the next free
    rfcommN, so the Anytone keeps rfcomm0."""
    for pid, _label, base in PRESETS:
        if pid == preset:
            import copy
            p = dict(copy.deepcopy(base), preset=pid)
            if p["kind"] == "rfcomm" and existing:
                used = {t.get("device") for t in existing.values() if t.get("kind") == "rfcomm"}
                n = 0
                while f"rfcomm{n}" in used:
                    n += 1
                p["device"] = f"rfcomm{n}"
            return p
    raise ValueError(f"unknown TNC type {preset!r}")


def forget(mac):
    """Remove a Bluetooth device from BlueZ (unpairs it). (ok, msg)"""
    rc, out = _run(["bluetoothctl", "remove", mac])
    return rc == 0, "forgotten" if rc == 0 else (out.strip().splitlines() or ["couldn't forget it"])[-1]


def preset_label(p):
    return next((label for pid, label, _b in PRESETS if pid == p.get("preset")), KINDS.get(p.get("kind"), "TNC"))


def check(p):
    """Raise ValueError when a profile can't work as filled in."""
    if is_placeholder(p):
        raise ValueError("no TNC set up yet -- Radio > TNCs > Set up… finds and connects one")
    k = p.get("kind")
    if k in ("rfcomm", "ble"):
        if not MAC_RE.match((p.get("mac") or "").upper()):
            raise ValueError("pick the Bluetooth device (Scan), or type its address like 00:11:22:33:44:55")
    if k == "rfcomm":
        if not 1 <= int(p.get("channel") or 0) <= 30:
            raise ValueError("the RFCOMM channel is 1-30")
        if not re.match(r"^rfcomm\d{1,2}$", p.get("device") or ""):
            raise ValueError("the device is rfcomm0, rfcomm1...")
    if k == "serial" and not p.get("path"):
        raise ValueError("pick the port")
    if p.get("direwolf") is not None and not (p["direwolf"].get("card") or ""):
        raise ValueError("pick the sound card Direwolf uses")
    if k == "tcp" and not (p.get("host") and 0 < int(p.get("tcp_port") or 0) < 65536):
        raise ValueError("host and port, like 127.0.0.1 and 8001")


def describe(p):
    k = p.get("kind")
    if k == "rfcomm":
        return f"{p.get('mac') or 'no address'} · channel {p.get('channel')}" + (
            "" if direct(p) else f" · /dev/{p.get('device')}")
    if k == "ble":
        return f"{p.get('mac') or 'no address'} · Bluetooth LE"
    if k == "serial":
        return f"{p.get('path') or 'no port'} · {p.get('baud')} baud"
    dw = p.get("direwolf")
    if dw is not None:
        return f"{dw.get('card_name') or dw.get('card') or 'no sound card'} · " \
               f"PTT {'VOX' if dw.get('ptt') == 'vox' else 'CM108'}"
    return f"{p.get('host')}:{p.get('tcp_port')}"


RNS_CONFIG = Path.home() / ".reticulum" / "config"
_PORT_RE = re.compile(r"^(\s*port\s*=\s*)(/dev/rfcomm\d+)\s*$", re.M)


def reticulum_rfcomm_ports(path=None):
    """KISSInterface ports in Reticulum's config that point at /dev/rfcommN --
    which no longer exist once Bluetooth TNCs connect directly."""
    try:
        text = Path(path or RNS_CONFIG).read_text()
    except OSError:
        return []
    return [m.group(2) for m in _PORT_RE.finditer(text)]


def fix_reticulum_ports(path=None):
    """Point those ports at LINK (the TNC in use); the old file is kept as
    config.before-offgrid. -> how many lines changed."""
    p = Path(path or RNS_CONFIG)
    text = p.read_text()
    new, n = _PORT_RE.subn(lambda m: m.group(1) + str(LINK), text)
    if n:
        bak = p.with_name(p.name + ".before-offgrid")
        if not bak.exists():
            bak.write_text(text)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(new)
        os.replace(tmp, p)
    return n


def sudoers_line(p, user=None):
    """The sudoers line rfcomm bind/release needs for this TNC."""
    user = user or os.environ.get("USER") or Path.home().name
    mac = (p.get("mac") or "").upper().replace(":", "\\:")
    b = p.get("rfcomm_bin") or "/usr/bin/rfcomm"
    return (f"{user} ALL=(root) NOPASSWD: {b} bind {p.get('device')} {mac} {p.get('channel')}, "
            f"{b} release {p.get('device')}")


# ------------------------------------------------------------ Bluetooth

def _run(cmd, timeout=12):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def parse_devices(text):
    """[(MAC, name)] from `bluetoothctl devices`."""
    out = []
    for line in text.splitlines():
        m = re.match(r"^\s*Device\s+([0-9A-Fa-f:]{17})\s*(.*)$", line)
        if m:
            out.append((m.group(1).upper(), m.group(2).strip() or m.group(1).upper()))
    return out


def scan(seconds=15):
    """Bluetooth devices nearby and already known: [(MAC, name)]."""
    if not shutil.which("bluetoothctl"):
        return []
    AnytoneKissTnc.ensure_powered(AnytoneKissTnc.__new__(AnytoneKissTnc))
    _run(["bluetoothctl", "--timeout", str(seconds), "scan", "on"], timeout=seconds + 5)
    _rc, out = _run(["bluetoothctl", "devices"])
    return parse_devices(out)


def pair(mac):
    """Pair a Classic Bluetooth TNC -- and NOT trust it. (ok, msg)

    A trusted TNC may connect itself to every computer it's paired with whenever it's in
    range, and each one gives its serial port to only one of them: the tablet holding the
    UV-PRO left the MSI refused (Dec 16). OffGrid always connects out, and that needs only
    the pairing."""
    rc, out = _run(["bluetoothctl", "pair", mac], timeout=30)
    if rc != 0 and "AlreadyExists" not in out:
        return False, out.strip().splitlines()[-1] if out.strip() else "pairing failed"
    _run(["bluetoothctl", "untrust", mac])
    return True, "paired"


# ------------------------------------------------------------ the link

def _point_link(target):
    LINK.parent.mkdir(parents=True, exist_ok=True)
    tmp = LINK.with_name(".kiss.tmp")
    try:
        tmp.unlink()
    except FileNotFoundError:
        pass
    os.symlink(target, tmp)
    os.replace(tmp, LINK)


def _drop_link():
    try:
        LINK.unlink()
    except FileNotFoundError:
        pass


# Classic Bluetooth straight over an RFCOMM socket (tnc_rfcomm.py): no rfcomm
# bind, so no root and no sudoers rule. "bind": true in a profile keeps the old way.
DIRECT = hasattr(socket, "AF_BLUETOOTH") and hasattr(socket, "BTPROTO_RFCOMM")


def direct(p):
    """True when this TNC connects without rfcomm bind (and so needs no sudoers rule)."""
    return (p or {}).get("kind") == "rfcomm" and DIRECT and not (p or {}).get("bind")


def needs_rule(p):
    return (p or {}).get("kind") == "rfcomm" and not direct(p)


class _Rfcomm(AnytoneKissTnc):
    def __init__(self, p):
        self.mac = p.get("mac", "")
        self.channel = p.get("channel", 2)
        self.device = p.get("device", "rfcomm0")
        self.rfcomm_bin = p.get("rfcomm_bin", "/usr/bin/rfcomm")


class Tnc:
    """The TNC in use. Same calls the Mesh tab always used:
    is_bound(), connect(), disconnect(), reconnect(), device_path."""

    STRAY_LETGO_S = 6.0      # after stopping a leftover bridge: the radio letting the old connection go

    def __init__(self, cfg):
        self.cfg = cfg
        self._dw = None
        self.reload()
        self._ble = None

    def reload(self):
        self.name = active_name(self.cfg)
        self.p = profiles(self.cfg)[self.name]
        self.kind = self.p.get("kind")
        self._direct = direct(self.p)
        self._rf = _Rfcomm(self.p) if self.kind == "rfcomm" and not self._direct else None
        self.mac = self.p.get("mac", "")
        self.channel = self.p.get("channel", "")

    @property
    def device_path(self):
        if self._direct:
            return str(LINK)
        if self.kind == "rfcomm":
            return self._rf.device_path
        if self.kind == "serial":
            return self.p.get("path", "")
        if self.kind == "ble":
            return str(LINK)
        return f"{self.p.get('host')}:{self.p.get('tcp_port')}"

    def summary(self):
        return f"{self.name} · {describe(self.p)}"

    def is_bound(self):
        if self._direct:
            return self._ble is not None and self._ble.poll() is None and LINK.exists()
        if self.kind == "rfcomm":
            return self._rf.is_bound()
        if self.kind == "serial":
            return bool(self.p.get("path")) and os.path.exists(self.p["path"])
        if self.kind == "ble":
            return self._ble is not None and self._ble.poll() is None and LINK.exists()
        if self.p.get("direwolf") is not None:          # ours: running is enough -- no knocking on its port
            return self._dw is not None and self._dw.poll() is None and getattr(self, "_dw_ready", False)
        return self._listening()

    def _listening(self):
        try:
            with socket.create_connection((self.p.get("host"), int(self.p.get("tcp_port"))), timeout=1):
                return True
        except (OSError, ValueError, TypeError):
            return False

    def connect(self, timeout=25.0):
        if self.kind == "rfcomm" and self.mac:
            for m in claim_tnc(self.mac, self.cfg):
                print(f"[tnc] {m} had connected itself here -- hung it up", flush=True)
        if self._direct:
            argv = [str(HERE / "tnc_rfcomm.py"), self.mac, str(self.channel or 1), str(LINK),
                    str(int(self.p.get("wake_channel", 1) or 0))]
            if resets_adapter(self.p):
                argv.append("reset")
                timeout = max(timeout, RESET_CONNECT_S)     # a refusal, the wake, the reset, then again
            if self.p.get("preset") == "uvpro-bt":
                argv.append(f"ctl={CTL}")                   # the radio's own commands, beside KISS
            return self._bridge_start(argv, timeout, "Bluetooth")
        if self.kind == "rfcomm":
            ok, msg = self._rf.connect(timeout=timeout)
            if ok:
                _point_link(self._rf.device_path)
            return ok, msg
        if self.kind == "serial":
            if not self.is_bound():
                return False, f"{self.p.get('path') or 'no port set'} isn't there -- is the TNC plugged in?"
            _point_link(self.p["path"])
            return True, f"using {self.p['path']}"
        if self.kind == "ble":
            return self._ble_start(timeout)
        if self.p.get("direwolf") is not None:
            return self._dw_start(timeout)
        if self.is_bound():
            return True, f"{self.device_path} answers"
        return False, f"nothing listening on {self.device_path} -- is Direwolf running?"

    def disconnect(self, timeout=10.0):
        if self._direct:
            ok, msg = self._ble_stop()
            msg = "Bluetooth link closed"
        elif self.kind == "rfcomm":
            ok, msg = self._rf.disconnect(timeout=timeout)
        elif self.kind == "ble":
            ok, msg = self._ble_stop()
        elif self._dw is not None:
            ok, msg = self._dw_stop()
        else:
            ok, msg = True, "let go"
        if ok and LINK.is_symlink():
            _drop_link()
        if ok and self.kind == "rfcomm":
            release_tnc(self.mac)
        return ok, msg

    def reconnect(self, timeout=25.0):
        if self.kind == "rfcomm" and not self._direct:
            ok, msg = self._rf.reconnect(timeout=timeout)
            if ok:
                _point_link(self._rf.device_path)
            return ok, msg
        self.disconnect()
        return self.connect(timeout)

    # -- Bluetooth LE: tnc_ble.py makes a pseudo-terminal the TNC talks through

    def _ble_start(self, timeout):
        if self.is_bound():
            return True, f"already connected ({LINK})"
        try:
            import bleak  # noqa: F401
        except ImportError:
            return False, "Bluetooth LE needs bleak: sudo apt install python3-bleak"
        return self._bridge_start([str(HERE / "tnc_ble.py"), self.mac, str(LINK)], timeout, "Bluetooth LE")

    def _bridge_start(self, argv, timeout, how):
        """Run a bridge helper (tnc_ble.py / tnc_rfcomm.py) that points LINK at a
        pseudo-terminal; wait for its "connected"."""
        if self.is_bound():
            return True, f"already connected ({LINK})"
        ok, msg = AnytoneKissTnc.ensure_powered(AnytoneKissTnc.__new__(AnytoneKissTnc))
        if not ok:
            return False, msg
        if argv and str(argv[0]).endswith("tnc_rfcomm.py") and len(argv) > 1:
            if stop_stray_bridges(argv[1]):
                # a bridge from an OffGrid that pkill stopped (an update) was still holding the radio: the
                # UV-PRO takes several seconds to let a closed connection go (Dec 18: 'not answering')
                time.sleep(self.STRAY_LETGO_S)
        _drop_link()
        LINK.parent.mkdir(parents=True, exist_ok=True)
        log = open(BLE_LOG, "w")
        self._ble = subprocess.Popen([sys.executable, *argv],
                                     stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        end = time.time() + timeout
        while time.time() < end:
            if self._ble.poll() is not None:
                break
            if LINK.exists() and "connected" in BLE_LOG.read_text(errors="replace"):
                return True, f"connected over {how} ({LINK})"
            time.sleep(0.3)
        why = BLE_LOG.read_text(errors="replace").strip().splitlines()
        self._ble_stop()
        last = why[-1] if why else "no answer"
        return False, last if "in range" in last else last + " -- is the TNC on and in range?"

    # -- a sound card (Digirig Lite...): OffGrid runs Direwolf for it, KISS over TCP

    def _dw_start(self, timeout):
        if self.is_bound():
            return True, f"Direwolf is running ({self.device_path})"
        self._dw_stop()
        if self._listening():
            return False, (f"something else already listens on {self.device_path} -- another Direwolf? Stop it, "
                           "or give this TNC another KISS port")
        card, why = tnc_card(self.p, self.cfg)
        if not card:
            return False, why
        if not shutil.which("direwolf"):
            return False, "Direwolf isn't installed -- Set up… (TNCs) installs it, or: sudo apt install direwolf"
        import radio_iface
        if self.p["direwolf"].get("ptt") != "vox":
            hid = radio_iface.cm108_for_card(card)
            ok, why = radio_iface.cm108_access(hid)
            if hid and not ok:                    # found but not ours to key (not found: Direwolf looks itself)
                return False, (f"can't key the sound card's PTT: {why}. " + (
                    "You're in the audio group, but this login started before -- restart the computer (or log "
                    "out and in)" if _audio_member() and not radio_iface.in_audio_group() else
                    "TNCs > Set up a sound-card TNC > Set up… puts the PTT rule and audio group in place"))
        set_rx_level(card, int(self.p["direwolf"].get("rx_level") or RX_LEVEL))
        call = self.p.get("aprs_call") or ((self.cfg.get("aprs") or {}).get("call") or "")
        conf = write_direwolf_conf(self.name, dict(self.p, direwolf=dict(self.p["direwolf"], card=card)), call)
        DW_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(DW_LOG, "w") as log:
            self._dw = subprocess.Popen(["direwolf", "-t", "0", "-c", str(conf)], stdout=log,
                                        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        end = time.time() + min(timeout, 15)
        while time.time() < end:
            if self._dw.poll() is not None:
                break
            if self._listening():
                self._dw_ready = True
                return True, f"Direwolf running on {card} ({self.device_path})"
            time.sleep(0.3)
        why = direwolf_trouble(DW_LOG.read_text(errors="replace"))
        self._dw_stop()
        return False, why

    def _dw_stop(self):
        self._dw_ready = False
        if self._dw is not None and self._dw.poll() is None:
            try:
                os.killpg(self._dw.pid, signal.SIGTERM)
                self._dw.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                self._dw.kill()
        self._dw = None
        return True, "Direwolf stopped"

    def _ble_stop(self):
        if self._ble and self._ble.poll() is None:
            try:
                os.killpg(self._ble.pid, signal.SIGTERM)
                self._ble.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                self._ble.kill()
        self._ble = None
        return True, "Bluetooth LE link closed"


# ------------------------------------------------------------ Direwolf for a sound-card TNC

DW_DIR = LINK.parent
DW_LOG = DW_DIR / "direwolf.log"
SOUNDCARD_RE = re.compile(r"digirig|c-media|cm108|cm119|usb audio|usb pnp|aioc|all-in-one", re.I)


def direwolf_conf_path(name):
    return DW_DIR / f"direwolf-{re.sub(r'[^a-z0-9_-]+', '-', name.lower()).strip('-') or 'tnc'}.conf"


def direwolf_conf(p, call=""):
    """The Direwolf config for a sound-card TNC: one channel, 1200 baud AFSK, KISS over TCP only.
    No beacons, no digipeating, no IGate: it sends only what OffGrid hands it."""
    dw = p.get("direwolf") or {}
    try:
        import aprs
        call = aprs.norm_call(call) if call else ""
    except Exception:
        call = ""
    lines = ["# Written by OffGrid Comms (Radio > TNCs). Set the TNC up again there to change it.",
             f"ADEVICE {dw.get('card') or 'default'}",
             "ACHANNELS 1",
             "CHANNEL 0",
             f"MYCALL {call or 'N0CALL'}",
             "MODEM 1200"]
    if dw.get("ptt") == "vox":
        lines += ["# VOX: no PTT line -- the radio keys on the audio, so give it time to open",
                  "TXDELAY 40"]
    else:
        lines += ["PTT CM108" + (f" {dw['hid']}" if dw.get("hid") else "")]
    lines += ["AGWPORT 0", f"KISSPORT {int(p.get('tcp_port') or 8001)}"]
    return "\n".join(lines) + "\n"


def write_direwolf_conf(name, p, call=""):
    path = direwolf_conf_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(direwolf_conf(p, call))
    return path


def direwolf_trouble(log):
    """Why Direwolf stopped, in a line, from its log."""
    t = log or ""
    if re.search(r"Could not open audio device|audio device .* (busy|not found)|No such file", t, re.I):
        return "Direwolf couldn't open the sound card -- is it plugged in, and not in use by another program?"
    if re.search(r"hidraw|CM108|GPIO", t, re.I) and re.search(r"permission|can't open|could not", t, re.I):
        return "Direwolf can't key the sound card's PTT -- Set up… again puts the CM108 rule in place, then " \
               "replug it"
    if re.search(r"address already in use|bind", t, re.I):
        return "the KISS port is already in use -- another Direwolf?"
    last = [ln.strip() for ln in t.splitlines() if ln.strip()]
    return (last[-1] if last else "Direwolf stopped without saying why") + " (log: " + str(DW_LOG) + ")"


def radio_cards(cfg, cards=None, serial=None):
    """{alsa: whose it is} for the sound cards plugged in now that belong to a radio. A Digirig Mobile,
    LiNK500 or own-USB radio owns the card in the same box as its CAT port -- and no other, whatever
    ALSA named it (two identical "USB Audio Device"s swap names with plug order). Any other radio owns
    the card saved for it."""
    import radio_iface
    serial = serial or radio_iface.card_serial
    cards = list(cards or [])
    radios = (cfg or {}).get("radios") or {}
    out = {}
    for rname, rc in radios.items():
        iface = rc.get("interface") or radio_iface.guess(rc)
        tty = radio_iface.cat_tty(rc)
        if iface in radio_iface.BOX:
            b = radio_iface.box_card(rc, cards, serial)
            if b:
                out.setdefault(b, f"the {rname}'s (in the same box as its CAT port)")
                continue
            if not tty:
                continue                  # its box isn't plugged in, so no card here is its
        used = {radio_iface.card_id(rc.get(k) or "") for k in ("mercury_audio", "audio_device")} - {""}
        for alsa, _n in cards:
            if radio_iface.card_id(alsa) in used:
                out.setdefault(alsa, f"the {rname}'s sound card")
    return out


def tnc_card(p, cfg, cards=None, serial=None):
    """(alsa, '') -- the card Direwolf should open today -- or ('', why not). The saved name first,
    unless it's a radio's now; else the one plugged-in card of the same kind that's nobody's."""
    import radio_iface
    serial = serial or radio_iface.card_serial
    if cards is None:
        import radio_devices
        cards = radio_devices.sound_cards()
    dw = p.get("direwolf") or {}
    saved, name = dw.get("card") or "", dw.get("card_name") or ""
    taken = radio_cards(cfg, cards, serial)
    if saved in dict(cards) and saved not in taken:
        return saved, ""
    same = [a for a, n in cards if a not in taken and (not name or n == name) and not serial(a)]
    if len(same) == 1:
        return same[0], ""
    if saved in taken:
        return "", f"{saved} is {taken[saved]} -- Direwolf would key that radio. Pick the Lite's card in TNCs"
    if not same:
        return "", f"the sound card ({name or saved}) isn't plugged in"
    return "", f"{len(same)} cards look like it -- pick the right one in TNCs"


RX_LEVEL = 40          # % mic capture: C-Media cards come up at full gain, too hot to decode


def set_rx_level(card, pct=RX_LEVEL, run=None):
    """The sound card's input for Direwolf: Mic capture on at pct, auto gain off. Never stops a start."""
    import radio_iface
    run = run or subprocess.run
    cid = radio_iface.card_id(card)
    if not cid or not shutil.which("amixer"):
        return
    for argv in (["amixer", "-q", "-c", cid, "sset", "Mic", f"{int(pct)}%", "cap"],
                 ["amixer", "-q", "-c", cid, "sset", "Auto Gain Control", "off"]):
        try:
            run(argv, capture_output=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            pass


def _audio_member():
    import grp
    import getpass
    try:
        return getpass.getuser() in grp.getgrnam("audio").gr_mem
    except KeyError:
        return False


def guess_soundcard(cards, taken=None, serial=None):
    """The likely TNC sound card from [(alsa, name)], or None. Never one a radio uses; one with no
    serial port in its box (a Lite) before one with (an AIOC, a Digirig Mobile nobody has set up)."""
    taken = taken or {}
    serial = serial or (lambda a: [])
    free = [c for c in cards if c[0] not in taken]
    like = [c for c in free if SOUNDCARD_RE.search(c[1] or "") or SOUNDCARD_RE.search(c[0] or "")]
    return next((c for c in like if not serial(c[0])), None) or (like[0] if like else None)


# ------------------------------------------------------------ Test

def kiss_frames(buf):
    """(frames, rest): complete KISS frames (unescaped, port byte kept) and
    what's left over."""
    frames, cur, inside = [], bytearray(), False
    i, last = 0, 0
    while i < len(buf):
        b = buf[i]
        if b == FEND:
            if inside and cur:
                frames.append(bytes(cur))
            cur, inside, last = bytearray(), True, i
        elif inside:
            if b == FESC and i + 1 < len(buf):
                i += 1
                cur.append(FEND if buf[i] == TFEND else FESC if buf[i] == TFESC else buf[i])
            else:
                cur.append(b)
        i += 1
    return frames, bytes(buf[last:]) if inside else b""


def kiss_and_gaia(buf):
    """(kiss frames, gaia frames, rest): like kiss_frames, but also pulls out the
    command frames a Benshi radio (UV-PRO) sends on the same Bluetooth link. They
    start 0xFF 0x01 where a KISS frame would start (no KISS frame begins 0xFF), so
    they're only taken between frames."""
    import benshi
    frames, gaia, cur, inside = [], [], bytearray(), False
    i, keep = 0, 0
    while i < len(buf):
        b = buf[i]
        if not cur and b == 0xFF and i + 1 < len(buf) and buf[i + 1] == 0x01:
            n = benshi.gaia_len(buf, i)
            if n is None:                       # not all here yet: wait for the rest
                return frames, gaia, bytes(buf[i:])
            gaia.append(bytes(buf[i:i + n]))
            i += n
            keep = i
            continue
        if not cur and b == 0xFF and i + 1 == len(buf):
            return frames, gaia, bytes(buf[i:])  # maybe the start of one
        if b == FEND:
            if inside and cur:
                frames.append(bytes(cur))
            cur, inside, keep = bytearray(), True, i
        elif inside:
            if b == FESC and i + 1 < len(buf):
                i += 1
                cur.append(FEND if buf[i] == TFEND else FESC if buf[i] == TFESC else buf[i])
            else:
                cur.append(b)
        i += 1
    return frames, gaia, (bytes(buf[keep:]) if inside else b"")


def ax25_source(frame):
    """'CALL-SSID' of an AX.25 frame (KISS port byte first), or None."""
    f = frame[1:]
    if len(f) < 14:
        return None
    a = f[7:14]
    call = "".join(chr(c >> 1) for c in a[:6]).strip()
    ssid = (a[6] >> 1) & 0x0F
    if not re.match(r"^[A-Z0-9]{1,6}$", call):
        return None
    return call + (f"-{ssid}" if ssid else "")


def listen(t, seconds=30):
    """Open the TNC and count what it hears. Returns a sentence."""
    p = t.p
    buf, frames, heard = b"", 0, []
    end = time.time() + seconds
    try:
        if t.kind == "tcp":
            s = socket.create_connection((p["host"], int(p["tcp_port"])), timeout=3)
            s.settimeout(0.5)
            read = lambda: s.recv(4096)  # noqa: E731
            close = s.close
        else:
            import termios
            import tty
            path = t.device_path
            fd = open_port(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            try:
                tty.setraw(fd)
                if t.kind == "serial":
                    sp = getattr(termios, f"B{int(p.get('baud') or 9600)}", termios.B9600)
                    a = termios.tcgetattr(fd)
                    a[4] = a[5] = sp
                    termios.tcsetattr(fd, termios.TCSANOW, a)
            except termios.error:
                pass

            def read():
                try:
                    return os.read(fd, 4096)
                except BlockingIOError:
                    time.sleep(0.2)
                    return b""
            close = lambda: os.close(fd)  # noqa: E731
    except (OSError, KeyError, ValueError) as e:
        return f"couldn't open {t.device_path}: {e}"
    try:
        while time.time() < end:
            try:
                got = read()
            except socket.timeout:
                continue
            except OSError as e:
                return f"lost the TNC after {frames} packet(s): {e}"
            if not got:
                continue
            fr, buf = kiss_frames(buf + got)
            for f in fr:
                if f and f[0] & 0x0F == 0:
                    frames += 1
                    src = ax25_source(f)
                    if src and src not in heard:
                        heard.append(src)
    finally:
        close()
    if not frames:
        return (f"no packets in {seconds} s. The link works; nothing was heard -- check the radio is on the "
                "right frequency with the volume/squelch set, or that nothing else (rnsd) is using the TNC")
    return f"{frames} packet{'s' if frames != 1 else ''} in {seconds} s" + \
        (f" -- heard {', '.join(heard[:8])}" if heard else "")


# ------------------------------------------------------------ Set up (one button)

KISS_BLE = "00000001-ba2a-46c9-ae49-01b0961f68bb"
SPP = "00001101-0000-1000-8000-00805f9b34fb"


def parse_info(text):
    """{name, uuids, paired, bonded, trusted, connected} from `bluetoothctl info MAC`."""
    out = {"name": "", "uuids": [], "paired": False, "bonded": False, "trusted": False,
           "connected": False}
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r"^(Name|Alias):\s*(.*)$", s)
        if m and not out["name"]:
            out["name"] = m.group(2).strip()
        m = re.match(r"^UUID:.*\(([0-9a-fA-F-]{36})\)", s)
        if m:
            out["uuids"].append(m.group(1).lower())
        for k in ("paired", "bonded", "trusted", "connected"):
            if s.lower().startswith(k + ":"):
                out[k] = s.split(":", 1)[1].strip().lower() == "yes"
    return out


def device_info(mac):
    _rc, out = _run(["bluetoothctl", "info", mac])
    return parse_info(out)


def guess_preset(name, uuids):
    """Which preset a Bluetooth device looks like, from its name and services.
    Bluetooth serial (SPP) wins over LE when it has both: that's what BlueZ
    connects with."""
    n = (name or "").lower()
    spp = SPP in uuids
    if "mobilinkd" in n or "tnc4" in n or "tnc3" in n:
        return "tnc4-bt" if spp or not uuids else "tnc4-ble"
    if "d890" in n or "anytone" in n or "at-d" in n:
        return "anytone"
    if "th-d7" in n or "thd7" in n or "th-d75" in n or "th-d74" in n:
        return "thd7x-bt"
    if "uv-pro" in n or "uvpro" in n or "vr-n76" in n or "vr-n7" in n or "ga-5wb" in n:
        return "uvpro-bt"
    if "link500" in n:
        return "link500-bt"
    if spp:
        return "bt-radio"          # any Bluetooth serial TNC sets up the same way
    if KISS_BLE in uuids:
        return "tnc4-ble"
    return None


def pair_auto(mac, timeout=40):
    """Pair (not trust -- see pair()), answering the "confirm passkey" question itself.
    (ok, message)."""
    import select
    try:
        p = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, bufsize=1)
    except OSError as e:
        return False, str(e)

    def send(cmd):
        try:
            p.stdin.write(cmd + "\n")
            p.stdin.flush()
        except (OSError, ValueError):
            pass
    send("agent NoInputNoOutput")
    send("default-agent")
    send(f"pair {mac}")
    end, result, seen = time.time() + timeout, None, ""
    while time.time() < end and result is None:
        r, _w, _x = select.select([p.stdout], [], [], 0.5)
        if not r:
            continue
        line = p.stdout.readline()
        if not line:
            break
        seen += line
        low = line.lower()
        if "(yes/no)" in low or "confirm passkey" in low or "authorize service" in low:
            send("yes")
        elif "pin code" in low:
            send("1234")
        elif "pairing successful" in low or "alreadyexists" in low or "already paired" in low:
            result = True
        elif "failed to pair" in low:
            result = False
    send(f"untrust {mac}")
    time.sleep(1)
    send("quit")
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        p.kill()
    if result:
        return True, "paired"
    why = next((ln.strip() for ln in reversed(seen.splitlines()) if "failed" in ln.lower()), "")
    if device_info(mac).get("paired"):
        return True, "paired"
    return False, (why or "no answer") + " -- is it on, close by, and not connected to a phone?"


def parse_sdp_channel(text):
    """The RFCOMM channel of the first Serial Port record in `sdptool browse`."""
    for rec in re.split(r"\n\s*\n", text):
        if "Serial Port" in rec or "0x1101" in rec:
            m = re.search(r"Channel:\s*(\d+)", rec)
            if m:
                return int(m.group(1))
    return None


def probe_channel(mac, channels=range(1, 31), timeout=4.0, sock=None):
    """The first RFCOMM channel that takes a connection, or None. For when sdptool isn't there
    (Ubuntu 26.04 doesn't ship it). Not for the UV-PRO: its first open channel is a control
    port, and it lists no services to sdptool -- FIXED_CHANNEL has its KISS port (Dec 15)."""
    import socket as _s
    make = sock or (lambda: _s.socket(_s.AF_BLUETOOTH, _s.SOCK_STREAM, _s.BTPROTO_RFCOMM))
    for ch in channels:
        try:
            s = make()
        except (OSError, AttributeError):
            return None                   # no Bluetooth sockets here at all
        try:
            s.settimeout(timeout)
            s.connect((mac, ch))
            return ch
        except OSError:
            continue
        finally:
            try:
                s.close()
            except OSError:
                pass
    return None


RESET_CONNECT_S = 45


def claim_tnc(mac, cfg, run=None):
    """Before APRS connects to the TNC at MAC: untrust it if it's still trusted, and hang up
    any OTHER TNC from OffGrid's list that has connected itself to this computer, so it's free
    for whichever computer wants it. Other Bluetooth devices are never touched. -> [MACs hung up]"""
    run = run or _run
    mine = (mac or "").upper()
    if mine and parse_info(run(["bluetoothctl", "info", mine])[1]).get("trusted"):
        run(["bluetoothctl", "untrust", mine])
    dropped = []
    for p in profiles(cfg or {}).values():
        other = (p.get("mac") or "").upper()
        if not other or other == mine or other in dropped:
            continue
        info = parse_info(run(["bluetoothctl", "info", other])[1])
        if info.get("trusted"):
            run(["bluetoothctl", "untrust", other])
        if info.get("connected"):
            run(["bluetoothctl", "disconnect", other])
            dropped.append(other)
    return dropped


def release_tnc(mac, run=None):
    """APRS let go of the TNC at MAC: hang up the Bluetooth link too, so the TNC is free for
    another computer instead of staying attached to this one."""
    if mac:
        (run or _run)(["bluetoothctl", "disconnect", mac.upper()])


def stray_bridges(mac, proc="/proc"):
    """PIDs of tnc_rfcomm.py bridges to this MAC left running -- OffGrid restarted (pkill after
    an update) while APRS had the TNC: the old bridge keeps the channel and every new connect
    says "busy" (Dec 16)."""
    out, me = [], os.getpid()
    mac = (mac or "").upper()
    try:
        names = os.listdir(proc)
    except OSError:
        return out
    for d in names:
        if not d.isdigit() or int(d) == me:
            continue
        try:
            with open(f"{proc}/{d}/cmdline", "rb") as f:
                args = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        if any(a.endswith("tnc_rfcomm.py") for a in args) and mac in (a.upper() for a in args):
            out.append(int(d))
    return out


def stop_stray_bridges(mac, proc="/proc", kill=os.kill, sleep=time.sleep):
    pids = stray_bridges(mac, proc)
    for pid in pids:
        try:
            kill(pid, signal.SIGTERM)
        except OSError:
            pass
    for _ in range(30):
        if not pids or not stray_bridges(mac, proc):
            break
        sleep(0.1)
    for pid in stray_bridges(mac, proc) if pids else []:
        try:
            kill(pid, signal.SIGKILL)
        except OSError:
            pass
    if pids:
        sleep(1.0)                       # the radio takes a moment to let the channel go
    return pids


def resets_adapter(p):
    """A Bluetooth TNC that still refuses after the channel-1 wake gets this computer's Bluetooth
    switched off and on, then one more try: the UV-PRO's only cure once a connection has closed
    (Dec 15), and the Anytone and TNC4 have needed it by hand too. It drops other Bluetooth
    devices for a few seconds, so a profile can say reset_adapter: false."""
    p = p or {}
    return bool(p.get("reset_adapter", p.get("kind") == "rfcomm"))


# radios whose KISS port is always on one channel -- Set up uses it and probes nothing (the
# UV-PRO answers BTECH commands on 1 but only keys on 4, and a channel sweep can wedge it)
FIXED_CHANNEL = {"uvpro-bt": 4}


def rfcomm_channel(mac, probe=None, preset=None):
    """The TNC's serial-port channel: fixed for some radios, else from sdptool's service list,
    else by trying them."""
    if preset in FIXED_CHANNEL:
        return FIXED_CHANNEL[preset]
    if shutil.which("sdptool"):
        _rc, out = _run(["sdptool", "browse", mac], timeout=20)
        ch = parse_sdp_channel(out)
        if ch:
            return ch
    return (probe or probe_channel)(mac)


def sudoers_name(name):
    """/etc/sudoers.d skips names with dots: letters, digits, - and _ only."""
    return "offgrid-tnc-" + (re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-") or "tnc")


def sudoers_ok(p):
    """True if this TNC's rfcomm bind already runs without a password."""
    _rc, out = _run(["sudo", "-n", "-l"], timeout=5)
    want = f"{p.get('rfcomm_bin') or '/usr/bin/rfcomm'} bind {p.get('device')} {(p.get('mac') or '').upper()} " \
           f"{p.get('channel')}"
    return want in out


def install_sudoers(name, p):
    """Write /etc/sudoers.d/offgrid-tnc-<name> through pkexec (the system's
    password box), checked by visudo first. (ok, message)."""
    import tempfile
    if not shutil.which("pkexec"):
        return False, "pkexec isn't installed (sudo apt install pkexec) -- or add the line with sudo visudo"
    line = sudoers_line(p) + "\n"
    dest = f"/etc/sudoers.d/{sudoers_name(name)}"
    fd, tmp = tempfile.mkstemp(prefix="offgrid-sudoers-")
    with os.fdopen(fd, "w") as f:
        f.write(line)
    try:
        r = subprocess.run(["pkexec", "/bin/sh", "-c",
                            'visudo -cf "$1" >/dev/null && install -m 440 -o root -g root "$1" "$2"',
                            "sh", tmp, dest], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    finally:
        os.unlink(tmp)
    if r.returncode == 0:
        return True, f"saved {dest}"
    if r.returncode in (126, 127):
        return False, "the password box was closed -- nothing was changed"
    return False, (r.stderr or r.stdout or "visudo refused the line").strip()


# ------------------------------------------------------------ a running link (APRS)


def open_port(path, flags, wait=4.0):
    """os.open() a TNC device. Right after rfcomm bind the new /dev/rfcommN
    is root-only for a moment until udev gives it to the dialout group (and
    the first open is what makes the Bluetooth link), so "permission
    denied" and friends are retried for a few seconds instead of failing
    the first try."""
    import errno
    end = time.monotonic() + wait
    while True:
        try:
            return os.open(path, flags)
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EPERM, errno.EHOSTDOWN, errno.ECONNREFUSED,
                               errno.EIO, errno.ETIMEDOUT, errno.ENOENT) or time.monotonic() >= end:
                raise
            time.sleep(0.4)

class KissLink:
    """Holds the TNC open: frames heard go to on_frame(frame) (called on the
    reader thread), send() writes KISS bytes. close() lets go."""

    def __init__(self, t, on_frame, on_close=None):
        import threading
        self.t, self.on_frame, self.on_close = t, on_frame, on_close
        self.on_gaia = None                  # a Benshi radio's command replies (benshi.UvPro.feed)
        self.lock = threading.Lock()
        self.alive = False
        self._fd = self._sock = None
        p = t.p
        if t.kind == "tcp":
            self._sock = socket.create_connection((p["host"], int(p["tcp_port"])), timeout=5)
            self._sock.settimeout(0.5)
        else:
            import termios
            import tty
            self._fd = open_port(t.device_path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            try:
                tty.setraw(self._fd)
                if t.kind == "serial":
                    sp = getattr(termios, f"B{int(p.get('baud') or 9600)}", termios.B9600)
                    a = termios.tcgetattr(self._fd)
                    a[4] = a[5] = sp
                    termios.tcsetattr(self._fd, termios.TCSANOW, a)
            except termios.error:
                pass
        self.alive = True
        self._th = threading.Thread(target=self._run, daemon=True)
        self._th.start()

    def _read(self):
        import select
        if self._sock is not None:
            try:
                return self._sock.recv(4096) or None
            except socket.timeout:
                return b""
        if self._fd is None:
            return None
        r, _w, _x = select.select([self._fd], [], [], 0.5)
        if not r:
            return b""
        try:
            return os.read(self._fd, 4096) or None
        except BlockingIOError:
            return b""

    def _run(self):
        buf, why = b"", ""
        while self.alive:
            try:
                got = self._read()
            except OSError as e:
                why = str(e)
                break
            if got is None:
                why = "the TNC closed the link"
                break
            if not got:
                continue
            frames, gaia, buf = kiss_and_gaia(buf + got)
            for g in gaia:
                if self.on_gaia:
                    try:
                        self.on_gaia(g)
                    except Exception:
                        pass
            for f in frames:
                try:
                    self.on_frame(f)
                except Exception:
                    pass
        was = self.alive
        self.close()                     # let go of the port, or the next open says "resource busy"
        if was and self.on_close:
            self.on_close(why)

    def send(self, data):
        with self.lock:
            if self._sock is not None:
                self._sock.sendall(data)
            else:
                n = 0
                end = time.time() + 5
                while n < len(data) and time.time() < end:
                    try:
                        n += os.write(self._fd, data[n:])
                    except BlockingIOError:
                        time.sleep(0.05)
                if n < len(data):
                    raise OSError("the TNC didn't take the packet")

    def close(self):
        self.alive = False
        sock, fd, self._sock, self._fd = self._sock, self._fd, None, None
        try:
            if sock is not None:
                sock.close()
            elif fd is not None:
                os.close(fd)
        except OSError:
            pass


def port_holders(path):
    """[(pid, command)] of the programs that have this device open (like
    fuser), to say who's holding a TNC."""
    try:
        want = os.path.realpath(path)
    except OSError:
        return []
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            for fd in os.listdir(f"/proc/{d}/fd"):
                try:
                    if os.path.realpath(f"/proc/{d}/fd/{fd}") == want:
                        cmd = open(f"/proc/{d}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace")
                        out.append((int(d), cmd.strip()))
                        break
                except OSError:
                    continue
        except OSError:
            continue
    return out


def rnsd_uses(path, config=None):
    """True if Reticulum's config has an enabled KISS interface on this
    device (then rnsd holds it, and APRS can't have it too)."""
    cfg = Path(config or Path.home() / ".reticulum" / "config")
    try:
        text = cfg.read_text()
    except OSError:
        return False
    want = {str(path)}
    try:
        want.add(os.path.realpath(path))
    except OSError:
        pass
    for block in re.split(r"\n\s*\[\[", text):
        if not re.search(r"type\s*=\s*(KISSInterface|AX25KISSInterface)", block):
            continue
        if re.search(r"(enabled|interface_enabled)\s*=\s*(no|false|off)", block, re.I):
            continue
        m = re.search(r"^\s*port\s*=\s*(\S+)", block, re.M)
        if m:
            p = m.group(1)
            if p in want or os.path.realpath(p) in want:
                return True
    return False


MARK = "# offgrid-aprs:"


def _kiss_blocks(lines, path):
    """[(header index, end index)] of the enabled KISS interfaces on this device."""
    want = {str(path)}
    try:
        want.add(os.path.realpath(path))
    except OSError:
        pass
    heads = [i for i, ln in enumerate(lines) if re.match(r"^\s*\[\[[^\]]+\]\]", ln)]
    out = []
    for k, h in enumerate(heads):
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        # a [section] (single brackets) ends the interfaces too
        nxt = next((i for i in range(h + 1, end) if re.match(r"^\s*\[[^\[]", lines[i])), end)
        block = "\n".join(lines[h:nxt])
        if not re.search(r"type\s*=\s*(KISSInterface|AX25KISSInterface)", block):
            continue
        if re.search(r"^\s*(enabled|interface_enabled)\s*=\s*(no|false|off)", block, re.I | re.M):
            continue
        m = re.search(r"^\s*port\s*=\s*(\S+)", block, re.M)
        if m and (m.group(1) in want or os.path.realpath(m.group(1)) in want):
            out.append((h, nxt))
    return out


def rnsd_release(path, config=None):
    """Turn off Reticulum's KISS interface on this TNC in its config (marked, so it can be put back),
    leaving every other interface alone. Returns how many it turned off. rnsd needs a restart to see it."""
    cfg = Path(config or RNS_CONFIG)
    lines = cfg.read_text().split("\n")
    n = 0
    for h, end in reversed(_kiss_blocks(lines, path)):
        hit = next((i for i in range(h + 1, end)
                    if re.match(r"^\s*(enabled|interface_enabled)\s*=", lines[i])), None)
        if hit is not None:
            indent = re.match(r"^(\s*)", lines[hit]).group(1)
            lines[hit] = f"{indent}interface_enabled = no  {MARK} was: {lines[hit].strip()}"
        else:
            indent = re.match(r"^(\s*)", lines[h]).group(1) + "  "
            lines.insert(h + 1, f"{indent}interface_enabled = no  {MARK} added")
        n += 1
    if n:
        tmp = cfg.with_name("." + cfg.name + ".offgrid")
        tmp.write_text("\n".join(lines))
        os.replace(tmp, cfg)
    return n


def rnsd_restore(config=None):
    """Put back what rnsd_release turned off. Returns how many lines it put back."""
    cfg = Path(config or RNS_CONFIG)
    try:
        lines = cfg.read_text().split("\n")
    except OSError:
        return 0
    out, n = [], 0
    for ln in lines:
        if MARK in ln:
            n += 1
            was = ln.split(MARK, 1)[1].strip()
            if was.startswith("was:"):
                out.append(re.match(r"^(\s*)", ln).group(1) + was[4:].strip())
            continue                                  # "added": just drop it
        out.append(ln)
    if n:
        tmp = cfg.with_name("." + cfg.name + ".offgrid")
        tmp.write_text("\n".join(out))
        os.replace(tmp, cfg)
    return n


def test_ptt(t, call, path=""):
    """Send one short status packet so the radio keys up. (ok, message)"""
    import aprs
    frame = aprs.ui_frame(call, ">OffGrid TX test", path=path)
    try:
        if t.kind == "tcp":
            with socket.create_connection((t.p["host"], int(t.p["tcp_port"])), timeout=3) as s:
                s.sendall(frame)
        else:
            fd = open_port(t.device_path, os.O_RDWR | os.O_NOCTTY)
            try:
                os.write(fd, frame)
                time.sleep(0.5)
            finally:
                os.close(fd)
    except (OSError, KeyError, ValueError) as e:
        return False, f"couldn't send: {e}"
    return True, f"sent {call}>{aprs.TOCALL}:>OffGrid TX test -- did the radio key up?"
