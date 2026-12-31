"""
How a radio is wired to this computer: its interface (the radio's own USB, a
Digirig, a LiNK500...), how PTT is keyed, and what the serial lines do at rest.

rigctld does the keying for everything (Mercury -R 2, modem73, WSJT-X, JS8Call
all key through it), so the whole setting comes down to rigctld's arguments:
  PTT over CAT   nothing extra -- the radio's own command
  PTT on RTS/DTR -P RTS|DTR (and -p <port> when the PTT line is on another port)
  PTT on CM108   -P CM108 -p /dev/hidrawN (the sound card's own GPIO3)
  VOX            -P NONE: the radio keys itself on the audio
  lines at rest  -C rts_state=OFF,dtr_state=OFF (never for the line that keys PTT)

A radio remembers each interface's own port, sound card, PTT and lines
(rc["interfaces"]), so moving the TX-500 from the Digirig to the LiNK500 and
back is one pick. The values in use stay where they always were (rc["device"],
rc["mercury_audio"]...) so nothing else in the app had to change.
"""

import os
import re
from pathlib import Path

# (id, label, what it sets for a new interface, note)
PRESETS = [
    ("own-usb", "Radio's own USB", {"ptt": "cat"},
     "One cable: the radio's USB port gives CAT and its sound card. PTT over CAT."),
    ("digirig-mobile", "Digirig Mobile", {"ptt": "cat", "rts": "OFF", "dtr": "OFF"},
     "CAT on its serial port, audio on its sound card. PTT over CAT with RTS and DTR held off, so opening "
     "the port never keys the radio. If your Digirig cable keys PTT from RTS instead, pick PTT: RTS."),
    ("digirig-lite", "Digirig Lite", {"ptt": "cm108"},
     "Audio only, no serial port: PTT from the sound card's own GPIO (CM108). For rig control, the radio "
     "still needs a CAT cable (its own USB) -- or use the Lite for APRS (Radio > TNCs)."),
    ("aioc", "AIOC (all-in-one cable)", {"ptt": "cm108"},
     "Sound card with PTT on its CM108 GPIO. Older AIOC firmware keys from its serial port's DTR/RTS "
     "instead -- pick PTT: DTR and its port then."),
    ("kxusb", "Elecraft KXUSB", {"ptt": "cat"},
     "Elecraft's USB CAT cable; audio on a separate sound card. PTT over CAT."),
    ("link500", "LiNK500 (Lab599)", {"ptt": "cat", "rts": "OFF", "dtr": "OFF"},
     "USB hub with sound card and CAT for the TX-500. Safe start: PTT over CAT with RTS and DTR held "
     "off. Check with Test PTT when it's plugged in."),
    ("vox", "VOX / SignaLink", {"ptt": "vox"},
     "No PTT line: the radio (or the SignaLink) keys on the audio. CAT, if any, is its own cable."),
    ("custom", "Custom", {"ptt": "cat"}, "Pick each setting yourself."),
]
IDS = [p[0] for p in PRESETS]
LABELS = {p[0]: p[1] for p in PRESETS}
NOTES = {p[0]: p[3] for p in PRESETS}

PTTS = [("cat", "CAT (the radio's command)"), ("rts", "RTS line"), ("dtr", "DTR line"),
        ("cm108", "CM108 (sound card GPIO)"), ("vox", "VOX (no PTT line)")]
PTT_SHORT = {"cat": "CAT", "rts": "RTS", "dtr": "DTR", "cm108": "CM108", "vox": "VOX"}
LINE_STATES = [("", "As the port opens"), ("OFF", "Held off"), ("ON", "Held on")]
HANDSHAKES = [("", "Hamlib's default"), ("None", "None"), ("Hardware", "Hardware (RTS/CTS)"),
              ("XONXOFF", "XON/XOFF")]
STOP_BITS = [("", "Hamlib's default"), ("1", "1"), ("2", "2")]

# what each interface remembers on its own
KEYS = ("device", "baud", "audio_device", "mercury_audio", "ptt", "ptt_port", "rts", "dtr", "handshake",
        "stop_bits", "hamlib_conf")
EMPTY = {"device": "", "audio_device": None, "mercury_audio": None, "ptt": "cat", "ptt_port": "", "rts": "",
         "dtr": "", "handshake": "", "stop_bits": "", "hamlib_conf": ""}

# Opening a serial port on Linux raises RTS and DTR. These radios have always been held off (patch 156).
LINES_OFF = {2050}                              # Lab599 TX-500
CONF_FIELDS = (("stop_bits", "stop_bits"), ("serial_handshake", "handshake"),
               ("rts_state", "rts"), ("dtr_state", "dtr"))


# ------------------------------------------------------------ parsing what older versions saved

def _parse_conf(text):
    """'a=1,b=2' -> [("a", "1"), ("b", "2")] (order kept)."""
    out = []
    for part in (text or "").split(","):
        if "=" in part:
            k, _, v = part.partition("=")
            if k.strip():
                out.append((k.strip(), v.strip()))
    return out


def _split_args(args):
    """rigctld_extra_args -> (conf pairs from every -C, ptt type, ptt file, everything else)."""
    conf, ptt, ptt_file, rest = [], None, None, []
    args = list(args or [])
    i = 0
    while i < len(args):
        a = str(args[i])
        nxt = str(args[i + 1]) if i + 1 < len(args) else None
        if a in ("-C", "--set-conf") and nxt is not None:
            conf += _parse_conf(nxt)
            i += 2
            continue
        if a.startswith("--set-conf="):
            conf += _parse_conf(a.split("=", 1)[1])
        elif a in ("-P", "--ptt-type") and nxt is not None:
            ptt = nxt
            i += 2
            continue
        elif a in ("-p", "--ptt-file") and nxt is not None:
            ptt_file = nxt
            i += 2
            continue
        else:
            rest.append(args[i])
        i += 1
    return conf, ptt, ptt_file, rest


def _model(rc):
    try:
        return int(rc.get("hamlib_model") or 0)
    except (TypeError, ValueError):
        return 0


def guess(rc):
    """The interface an older profile most likely is (the behaviour never depends on it)."""
    m = _model(rc)
    if m == 2050:
        return "digirig-mobile"                 # the TX-500 on its Digirig Mobile (what it's been set up for)
    if m in (2021, 2029, 2043, 2044, 2045, 2047):
        return "kxusb"                          # Elecraft
    return "own-usb"


def migrate(rc, interface=None):
    """Give an older radio profile the interface settings, keeping exactly what rigctld was
    started with: -C values become the fields they are, RTS/DTR stay held off where they were.
    Changes rc in place; True if it did anything. Safe to run again."""
    if not isinstance(rc, dict):
        return False
    conf, ptt, ptt_file, rest = _split_args(rc.get("rigctld_extra_args"))
    fresh = "interface" not in rc
    if not fresh and not conf and ptt is None and ptt_file is None:
        return False
    for k, v in EMPTY.items():
        rc.setdefault(k, v)
    extras = []
    for k, v in conf:
        field = dict(CONF_FIELDS).get(k)
        if field in ("rts", "dtr"):
            rc[field] = v.upper()
        elif field:
            rc[field] = v
        elif k == "ptt_type" and ptt is None:
            ptt = v
        elif k == "ptt_pathname" and ptt_file is None:
            ptt_file = v
        else:
            extras = [(a, b) for a, b in extras if a != k] + [(k, v)]
    if extras:
        mine = [(a, b) for a, b in _parse_conf(rc.get("hamlib_conf")) if a not in dict(extras)]
        rc["hamlib_conf"] = ",".join(f"{a}={b}" for a, b in mine + extras)
    if ptt:
        p = ptt.strip().lower()
        rc["ptt"] = {"rig": "cat", "rigmicdata": "cat", "none": "vox"}.get(p, p if p in PTT_SHORT else rc["ptt"])
    if ptt_file:
        rc["ptt_port"] = ptt_file
    rc["rigctld_extra_args"] = rest
    if fresh:
        if _model(rc) in LINES_OFF and not any(k in ("rts_state", "dtr_state") for k, _v in conf):
            rc["rts"] = rc["dtr"] = "OFF"
        rc["interface"] = interface or guess(rc)
        rc["interfaces"] = {rc["interface"]: snapshot(rc)}
    elif isinstance(rc.get("interfaces"), dict) and rc.get("interface"):
        rc["interfaces"][rc["interface"]] = snapshot(rc)
    return True


def migrate_config(cfg):
    """Every radio in cfg. True if any changed."""
    changed = False
    for rc in ((cfg or {}).get("radios") or {}).values():
        changed = migrate(rc) or changed
    return changed


# ------------------------------------------------------------ switching interface

def snapshot(rc):
    return {k: rc.get(k, EMPTY.get(k)) for k in KEYS if k in rc or k in EMPTY}


def defaults(iface, rc):
    """A new interface for this radio: nothing plugged in yet, the preset's PTT and lines,
    the radio's own CAT speed (and its known serial settings on its own USB)."""
    pre = next((p[2] for p in PRESETS if p[0] == iface), {})
    d = dict(EMPTY, baud=rc.get("baud") or 38400)
    d.update(pre)
    if iface == "own-usb":
        import radio_devices
        t = (radio_devices.TUNING.get(_model(rc)) or {}).get("rigctld_extra_args") or []
        conf, _p, _f, _r = _split_args(t)
        for k, v in conf:
            f = dict(CONF_FIELDS).get(k)
            if f:
                d[f] = v.upper() if f in ("rts", "dtr") else v
    return d


def switch(rc, iface):
    """Put the radio on another interface: what this one uses is remembered, the other's comes
    back (or the preset's, the first time). Changes rc in place."""
    migrate(rc)
    cur = rc.get("interface")
    mem = rc.setdefault("interfaces", {})
    if cur:
        mem[cur] = snapshot(rc)
    if iface == cur:
        return rc
    rc.update(mem.get(iface) or defaults(iface, rc))
    rc["interface"] = iface
    mem[iface] = snapshot(rc)
    return rc


# ------------------------------------------------------------ CM108 (the sound card's own PTT)

SYS = "/sys"


def card_id(alsa):
    """'plughw:CARD=Device,DEV=0' -> 'Device'; 'hw:2,0' -> '2'."""
    m = re.search(r"CARD=([^,]+)", alsa or "") or re.match(r"^(?:plug)?hw:([^,]+)", alsa or "")
    return m.group(1) if m else ""


def _usb_device(path):
    """The USB device directory a sysfs path sits under (the one with idVendor)."""
    p = Path(path)
    while p != p.parent:
        if (p / "idVendor").exists():
            return p
        p = p.parent
    return None


def card_usb(alsa, sys_root=None, proc_root=None):
    """The sysfs USB device directory of this ALSA card, or None."""
    root = Path(sys_root or SYS)
    cid = card_id(alsa)
    if not cid:
        return None
    num = cid if cid.isdigit() else None
    if num is None:
        m = re.search(r"card(\d+)$", os.path.realpath(Path(proc_root or "/proc") / "asound" / cid))
        num = m.group(1) if m else None
    if num is None:
        return None
    return _usb_device(os.path.realpath(root / "class" / "sound" / f"card{num}" / "device"))


def card_serial(alsa, sys_root=None, proc_root=None):
    """The serial ports (ttyUSB0...) in the same box as this sound card: a Digirig Mobile, a LiNK500
    or a radio's own USB put a hub, a sound card and a serial port in one device. A Digirig Lite
    (or AIOC, or a plain USB sound card) has none. [] when it can't tell."""
    card = card_usb(alsa, sys_root, proc_root)
    if card is None:
        return []
    hub = card.parent
    # only the device's own little hub -- never the computer's (usbN) or a hub with everything on it
    if hub.name.startswith("usb") or not (hub / "idVendor").exists():
        return []
    try:
        if (hub / "bDeviceClass").read_text().strip() != "09" or int((hub / "maxchild").read_text()) > 4:
            return []
    except (OSError, ValueError):
        return []
    found = []
    base = len(hub.parts)
    for d, dirs, _files in os.walk(hub):
        if len(Path(d).parts) - base > 4:
            dirs[:] = []
            continue
        found += [x for x in dirs if re.match(r"^tty(USB|ACM)\d+$", x)]
    return sorted(set(found))


# interfaces where the sound card and the CAT port are one box (a hub inside): the card is found from
# the CAT port, never by its ALSA name -- two identical cards swap names with the order they're plugged in
BOX = {"own-usb", "digirig-mobile", "link500"}


def cat_tty(rc):
    """'ttyUSB0' for the radio's CAT port if it's plugged in, else ''."""
    dev = (rc or {}).get("device") or ""
    if not dev or not os.path.exists(dev):
        return ""
    return os.path.basename(os.path.realpath(dev))


def box_card(rc, cards, serial=None):
    """The ALSA card in the same box as this radio's CAT port, from [(alsa, name)], or None."""
    serial = serial or card_serial
    tty = cat_tty(rc)
    if not tty or (rc or {}).get("interface", guess(rc or {})) not in BOX:
        return None
    return next((a for a, _n in cards if tty in serial(a)), None)


def with_card(saved, alsa):
    """saved ('plughw:CARD=Device,DEV=0') pointed at alsa's card, keeping saved's form."""
    new = card_id(alsa)
    if not saved or not new:
        return alsa or saved
    if "CARD=" in saved:
        return re.sub(r"CARD=[^,]+", f"CARD={new}", saved)
    return re.sub(r"^((?:plug)?hw:)[^,]+", rf"\g<1>{new}", saved)


def radio_audio(rc, saved, cards=None, serial=None):
    """The card a radio's audio really is: for a Digirig Mobile / LiNK500 / own-USB radio the one with
    its CAT port (whatever ALSA named it today); otherwise what was saved. (alsa, note or '')."""
    if not saved:
        return saved, ""
    try:
        if cards is None:
            import radio_devices
            cards = radio_devices.sound_cards()
        b = box_card(rc, cards, serial)
    except Exception:
        b = None
    if b and card_id(b) != card_id(saved):
        return with_card(saved, b), (f"the sound card with its CAT port is {card_id(b)} today "
                                     f"(saved as {card_id(saved)}) -- using {card_id(b)}")
    return saved, ""


def label_cards(cards, serial=None):
    """[(alsa, name)] -> [(alsa, label)] that tells identical cards apart: 'USB Audio Device (Device_1)
    · with ttyUSB0' (a Digirig Mobile, LiNK500 or radio's own USB) or '· no serial port' (a Lite, AIOC...)."""
    serial = serial or card_serial
    names = [n for _a, n in cards]
    out = []
    for alsa, name in cards:
        lab = f"{name} ({card_id(alsa)})"
        if names.count(name) > 1:
            try:
                tty = serial(alsa)
            except Exception:       # noqa: BLE001 -- a label never stops the screen
                tty = []
            lab += f" · with {', '.join(tty)}" if tty else " · no serial port"
        out.append((alsa, lab))
    return out


def cm108_for_card(alsa, sys_root=None, proc_root=None):
    """/dev/hidrawN on the same USB device as this sound card, or ''."""
    root = Path(sys_root or SYS)
    card = card_usb(alsa, sys_root, proc_root)
    if card is None:
        return ""
    hid = root / "class" / "hidraw"
    if not hid.is_dir():
        return ""
    for h in sorted(hid.iterdir()):
        if _usb_device(os.path.realpath(h / "device")) == card:
            return f"/dev/{h.name}"
    return ""


CM108_IDS = (("0d8c", "C-Media CM108/CM119 (Digirig Lite, most USB sound card PTT)"),
             ("1209", "AIOC"))
RULE_PATH = "/etc/udev/rules.d/60-offgrid-cm108.rules"
# udev takes a comment only on a line of its own: a "# ..." after a rule makes udev skip the rule.
RULE = "".join(
    f'# {why}\nSUBSYSTEM=="hidraw", ATTRS{{idVendor}}=="{v}", MODE="0660", GROUP="audio", TAG+="uaccess"\n'
    for v, why in CM108_IDS)


def cm108_access(dev):
    """(ok, why) for keying through this hidraw device as this user."""
    if not dev:
        return False, "no CM108 PTT found on that sound card -- is it plugged in?"
    if not os.path.exists(dev):
        return False, f"{dev} isn't there"
    if not os.access(dev, os.R_OK | os.W_OK):
        return False, f"{dev} is root-only: the CM108 PTT rule isn't in place yet"
    return True, dev


def rule_installed(path=RULE_PATH):
    try:
        return Path(path).read_text() == RULE
    except OSError:
        return False


def in_audio_group(user=None):
    """True if this login session has the audio group (what the CM108 rule gives access to)."""
    import grp
    try:
        gid = grp.getgrnam("audio").gr_gid
    except KeyError:
        return False
    return gid in os.getgroups() or os.getgid() == gid


def _user():
    import getpass
    return os.environ.get("USER") or getpass.getuser()


def needs_setup():
    """What's missing for keying CM108 PTT as this user: [] when nothing."""
    out = []
    if not rule_installed():
        out.append("rule")
    if not in_audio_group():
        out.append("group")
    return out


def install_script(packages=()):
    """One root shell script: the packages (if any), the CM108 rule, this user into the audio group.
    For pkexec /bin/sh -c ... sh RULE USER."""
    steps = []
    if packages:
        steps.append("apt-get install -y " + " ".join(packages))
    steps.append(f"printf '%s' \"$1\" > {RULE_PATH} && chmod 644 {RULE_PATH}")
    steps.append("udevadm control --reload-rules && udevadm trigger --subsystem-match=hidraw")
    steps.append('usermod -aG audio "$2"')
    return " && ".join(steps)


def install(packages=(), run=None, user=None):
    """Packages, the CM108 PTT rule and the audio group, through pkexec (one password box).
    (ok, message). A new group needs a fresh login: the message says so."""
    import shutil
    import subprocess
    run = run or subprocess.run
    user = user or _user()
    relogin = not in_audio_group()
    if not shutil.which("pkexec"):
        return False, ("pkexec isn't installed. In a terminal: " +
                       (f"sudo apt install {' '.join(packages)} && " if packages else "") +
                       f"echo '{RULE.strip()}' | sudo tee {RULE_PATH} && sudo usermod -aG audio {user}")
    try:
        r = run(["pkexec", "/bin/sh", "-c", install_script(packages), "sh", RULE, user], capture_output=True,
                text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    if r.returncode == 0:
        return True, ("installed" + (f" {', '.join(packages)} and" if packages else "") + " the CM108 PTT rule"
                      + (f", and added {user} to the audio group -- restart the computer (or log out and in) "
                         "before PTT works" if relogin else ""))
    if r.returncode in (126, 127):
        return False, "the password box was closed -- nothing was changed"
    return False, ((r.stderr or r.stdout or "").strip().splitlines() or ["it didn't install"])[-1]


# ------------------------------------------------------------ rigctld's arguments

def args(rc, find_cm108=None):
    """rigctld/rigctl arguments for this radio's interface (after -m -r -s -t)."""
    rc = dict(rc or {})
    if "interface" not in rc or _split_args(rc.get("rigctld_extra_args"))[0]:
        rc = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
              for k, v in rc.items()}
        migrate(rc)                             # an older profile: the same thing, worked out on a copy
    ptt = rc.get("ptt") or "cat"
    conf = []
    for key, field in CONF_FIELDS:
        v = rc.get(field) or ""
        if not v or (key == "rts_state" and ptt == "rts") or (key == "dtr_state" and ptt == "dtr"):
            continue                            # never hold the line that keys PTT
        conf.append((key, v))
    conf += [(k, v) for k, v in _parse_conf(rc.get("hamlib_conf")) if k not in dict(conf)]
    out = []
    if ptt in ("rts", "dtr"):
        out += ["-P", ptt.upper()]
        port = rc.get("ptt_port") or ""
        if port and port != rc.get("device"):
            out += ["-p", port]
    elif ptt == "cm108":
        dev = rc.get("ptt_port") or ""
        if not dev or dev == "auto":
            dev = (find_cm108 or cm108_for_card)(rc.get("mercury_audio") or rc.get("audio_device") or "")
        # never let Hamlib guess /dev/hidraw0 -- that could be a keyboard
        out += ["-P", "CM108", "-p", dev] if dev else ["-P", "NONE"]
    elif ptt == "vox":
        out += ["-P", "NONE"]
    if conf:
        out += ["-C", ",".join(f"{k}={v}" for k, v in conf)]
    return out + list(rc.get("rigctld_extra_args") or [])


def ptt_warning(rc, find_cm108=None):
    """A line for the log when this radio's PTT can't work as set, else ''."""
    r = dict(rc or {})
    if (r.get("ptt") or "cat") != "cm108" or (r.get("ptt_port") not in (None, "", "auto")):
        return ""
    card = r.get("mercury_audio") or r.get("audio_device") or ""
    dev = (find_cm108 or cm108_for_card)(card)
    if not dev:
        return f"CM108 PTT: no CM108 device found with the sound card {card or '(none picked)'} -- PTT is off"
    ok, why = cm108_access(dev)
    return "" if ok else f"CM108 PTT: {why}"


def summary(rc):
    """'Digirig Mobile · PTT CAT · RTS/DTR held off'."""
    r = dict(rc or {})
    if "interface" not in r:
        r = {k: v for k, v in r.items()}
        migrate(r)
    ptt = r.get("ptt") or "cat"
    bits = [LABELS.get(r.get("interface"), "Custom"), f"PTT {PTT_SHORT.get(ptt, ptt.upper())}"]
    held = [n.upper() for n in ("rts", "dtr") if r.get(n) == "OFF" and ptt != n]
    if held:
        bits.append("/".join(held) + " held off")
    return " · ".join(bits)


# ------------------------------------------------------------ Test PTT

TEST_S = 2.0


def _ok(text):
    return any(ln.strip() == "RPRT 0" for ln in (text or "").splitlines())


def key_test(port, seconds=TEST_S, ask=None, sleep=None):
    """Key the radio through its rigctld for a moment, then unkey -- always, whatever happened.
    (ok, message)"""
    import time
    if ask is None:
        import rig_link
        ask = rig_link.ask
    sleep = sleep or time.sleep
    try:
        on = ask(port, ["+\\set_ptt 1"], 3.0)
        if not _ok(on):
            last = [ln for ln in (on or "").splitlines() if ln.startswith("RPRT")]
            return False, (f"rigctld refused to key ({last[-1].strip()})" if last else
                           f"rigctld on {port} didn't answer")
        sleep(seconds)
    finally:
        off = ask(port, ["+\\set_ptt 0"], 3.0)
        if not _ok(off):
            off = ask(port, ["+\\set_ptt 0"], 3.0)          # once more: never leave it keyed
    if not _ok(off):
        return False, "keyed, but rigctld didn't confirm it unkeyed -- check the radio NOW"
    return True, f"keyed for {seconds:g} s and released -- did the radio's TX light come on?"
