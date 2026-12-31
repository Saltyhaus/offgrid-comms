"""
Interface profiles (Dec 21): the boxes and cables between a radio and this computer -- a Digirig, a
LiNK500, a radio's own USB cable, a KXUSB -- set up once, by name, and picked for a radio.

    cfg["iface_profiles"] = {"LiNK500": {"type": "link500", "device": ..., "mercury_audio": ...,
                                          "ptt": "cat", "rts": "OFF", "dtr": "OFF", ...}}
    cfg["radios"]["TX-500"]["iface_profile"] = "LiNK500"

A profile keeps what belongs to the box: its CAT port, its sound card, how it keys PTT and what its
serial lines do at rest. The radio keeps what belongs to the radio: its Hamlib model, its CAT speed,
its levels and setups.

The values in use still live in the radio (rc["device"], rc["mercury_audio"], ...), as they always
have, so nothing that starts rigctld or Mercury had to change: picking a profile copies it into the
radio (apply), and a change to a radio's interface rows goes back into its profile and on to every
radio that uses the same box (store).

The first start after this turns what each radio already had into profiles (migrate): one per box,
shared when two radios used the same port and sound card. Nothing is lost.
"""

import copy
import os
import re
from pathlib import Path

import radio_iface as ri

# what a profile keeps: the radio_iface fields without the CAT speed (that's the radio's)
KEYS = tuple(k for k in ri.KEYS if k != "baud")


def profiles(cfg):
    p = cfg.get("iface_profiles")
    if not isinstance(p, dict):
        p = cfg["iface_profiles"] = {}
    return p


def blank(itype):
    """A new profile of this type: nothing plugged in yet, the type's PTT and lines."""
    d = {k: v for k, v in ri.defaults(itype, {}).items() if k in KEYS}
    d["type"] = itype if itype in ri.IDS else "custom"
    return d


def _of(rc):
    return {k: copy.deepcopy(rc.get(k, ri.EMPTY.get(k))) for k in KEYS}


def users(cfg, name):
    """The radios that use this profile."""
    return [r for r, rc in (cfg.get("radios") or {}).items() if rc.get("iface_profile") == name]


def apply(cfg, radio):
    """Copy the radio's profile into it (the values everything else reads). True if it changed."""
    rc = (cfg.get("radios") or {}).get(radio)
    prof = profiles(cfg).get((rc or {}).get("iface_profile"))
    if rc is None or prof is None:
        return False
    before = {k: rc.get(k) for k in KEYS + ("interface",)}
    for k in KEYS:
        if k in prof:
            rc[k] = copy.deepcopy(prof[k])
    rc["interface"] = prof.get("type") or "custom"
    rc.setdefault("interfaces", {})[rc["interface"]] = ri.snapshot(rc)   # older versions read this
    return before != {k: rc.get(k) for k in KEYS + ("interface",)}


def store(cfg, radio):
    """The radio's interface values into its profile, then on to every other radio using it."""
    rc = (cfg.get("radios") or {}).get(radio)
    name = (rc or {}).get("iface_profile")
    if not name:
        return
    p = profiles(cfg).setdefault(name, {"type": rc.get("interface") or "custom"})
    p.update(_of(rc))
    p["type"] = rc.get("interface") or p.get("type") or "custom"
    for other in users(cfg, name):
        if other != radio:
            apply(cfg, other)


def save_profile(cfg, name, prof):
    """A profile edited on its own (Systems > Interfaces): saved, and every radio using it follows."""
    p = profiles(cfg)
    p[name] = dict(prof)
    for r in users(cfg, name):
        apply(cfg, r)


def assign(cfg, radio, name):
    """Put this radio on that profile."""
    rc = cfg["radios"][radio]
    rc["iface_profile"] = name
    apply(cfg, radio)


def rename(cfg, old, new):
    new = " ".join(str(new or "").split())
    p = profiles(cfg)
    if not new:
        raise ValueError("give it a name")
    if new != old and new in p:
        raise ValueError(f"there's already an interface called {new}")
    p[new] = p.pop(old)
    for r in users(cfg, old):
        cfg["radios"][r]["iface_profile"] = new
    return new


def remove(cfg, name):
    u = users(cfg, name)
    if u:
        raise ValueError(f"{', '.join(u)} use{'s' if len(u) == 1 else ''} it -- pick another interface for "
                         f"{'it' if len(u) == 1 else 'them'} first")
    profiles(cfg).pop(name, None)


def free_name(cfg, base):
    p = profiles(cfg)
    base = " ".join(str(base).split()) or "Interface"
    if base not in p:
        return base
    n = 2
    while f"{base} {n}" in p:
        n += 1
    return f"{base} {n}"


def _base_name(itype, radio):
    """'FT-991A USB', 'KX3 KXUSB', 'TX-500 interface' (a radio's own); 'Digirig Mobile', 'LiNK500' (boxes)."""
    own = {"own-usb": "USB", "kxusb": "KXUSB", "custom": "interface"}
    if itype in own:
        return f"{radio} {own[itype]}"
    return ri.LABELS.get(itype, "Interface").split(" (")[0]


def _same_box(a, b):
    """Two saved interfaces that are the same physical box: same type and the same CAT port (or, with
    no port, the same sound card)."""
    if a.get("type") != b.get("type"):
        return False
    # and set up the same way: two radios that keyed the same box differently stay two profiles, so
    # neither one's settings are lost
    if any((a.get(k) or "") != (b.get(k) or "") for k in ("ptt", "ptt_port", "rts", "dtr", "handshake",
                                                            "stop_bits", "hamlib_conf")):
        return False
    if a.get("device") or b.get("device"):
        return bool(a.get("device")) and a.get("device") == b.get("device")
    return bool(a.get("mercury_audio")) and a.get("mercury_audio") == b.get("mercury_audio")


def migrate(cfg):
    """Every radio's interfaces into profiles, once: what's in use, and what each radio remembered for
    its other interfaces. The same box used by two radios becomes one profile. True if anything changed."""
    radios = cfg.get("radios") or {}
    p = profiles(cfg)
    changed = False
    for radio, rc in radios.items():
        if rc.get("iface_profile") in p:
            continue
        ri.migrate(rc)
        cur = rc.get("interface") or "custom"
        mem = dict(rc.get("interfaces") or {})
        mem[cur] = ri.snapshot(rc)                   # what's in use wins over an older memory of it
        for itype, snap in mem.items():
            prof = {k: copy.deepcopy(snap.get(k, ri.EMPTY.get(k))) for k in KEYS}
            prof["type"] = itype
            if itype != cur and not (prof.get("device") or prof.get("mercury_audio")):
                continue                             # a memory with nothing in it: nothing to keep
            name = next((n for n, q in p.items() if _same_box(q, prof)), None)
            if name is None:
                name = free_name(cfg, _base_name(itype, radio))
                p[name] = prof
            if itype == cur:
                rc["iface_profile"] = name
        changed = True
    return changed


# ------------------------------------------------------------ what's plugged in

SYS = "/sys"
LINK500_IDS = {("16c0", "0483")}          # its Teensy TNC (with a CP2105 and a C-Media card on one hub)
CP2105 = ("10c4", "ea70")


def _read(p):
    try:
        return Path(p).read_text().strip()
    except OSError:
        return ""


def _ttys_under(dev):
    out = []
    for d, dirs, _f in os.walk(dev):
        out += [x for x in dirs if re.match(r"^tty(USB|ACM)\d+$", x)]
    return sorted(set(out))


def _by_id_for(tty, by_id):
    try:
        for p in Path(by_id).iterdir():
            if os.path.basename(os.path.realpath(p)) == tty:
                return str(p)
    except OSError:
        pass
    return ""


def find_link500(sys_root=None, by_id="/dev/serial/by-id", cards=None):
    """LiNK500s plugged in: [{"device": CAT port (its CP2105's first port, by-id), "ptt_line": the second
    port, "tnc": the Teensy's port, "hub": sysfs path, "card": its ALSA card or ''}].

    Tested Dec 21 on AG7JC's: CP2105 if00 answers CAT (the TX-500 read 14.212960 MHz), if01 is silent;
    the Teensy (ttyACM0) is the TNC; 'C-Media USB Headphone Set' is its sound card."""
    root = Path(sys_root or SYS) / "bus" / "usb" / "devices"
    found = []
    try:
        devs = list(root.iterdir())
    except OSError:
        return found
    for d in devs:
        if (_read(d / "idVendor"), _read(d / "idProduct")) not in LINK500_IDS:
            continue
        hub = Path(os.path.realpath(d)).parent
        cp = None
        for sib in hub.iterdir():
            if (_read(sib / "idVendor"), _read(sib / "idProduct")) == CP2105:
                cp = sib
        if cp is None:
            continue
        cat = line = ""
        for intf in sorted(cp.iterdir()):
            m = re.search(r":\d+\.(\d+)$", intf.name)
            if not m:
                continue
            t = _ttys_under(intf)
            if t:
                path = _by_id_for(t[0], by_id) or f"/dev/{t[0]}"
                if m.group(1) == "0":
                    cat = path
                else:
                    line = path
        tnc = _ttys_under(Path(os.path.realpath(d)))
        card = ""
        if cards is not None:
            for alsa, _n in cards:
                usb = ri.card_usb(alsa)
                if usb is not None and Path(usb).parent == hub:
                    card = alsa
        found.append({"device": cat, "ptt_line": line, "hub": str(hub), "card": card,
                      "tnc": (_by_id_for(tnc[0], by_id) or f"/dev/{tnc[0]}") if tnc else ""})
    return found


def link500_profile(found):
    """A LiNK500 profile from what find_link500 saw: CAT on its first port, its own sound card, PTT
    over CAT with RTS and DTR held off (opening the port never keys the radio)."""
    p = blank("link500")
    p.update(device=found.get("device") or "", mercury_audio=found.get("card") or None,
             ptt="cat", rts="OFF", dtr="OFF")
    return p


def plugged(prof, ports=None):
    """True/False: is its CAT port (or, with none, its sound card) here now."""
    dev = (prof or {}).get("device") or ""
    if dev:
        return os.path.exists(dev) if ports is None else dev in [p for p, _n in ports]
    card = (prof or {}).get("mercury_audio") or ""
    if not card:
        return False
    try:
        import radio_devices
        return ri.card_id(card) in [ri.card_id(a) for a, _n in radio_devices.sound_cards()]
    except Exception:
        return False


def summary(name, prof, cfg):
    u = users(cfg, name)
    t = ri.LABELS.get(prof.get("type"), "Custom")
    return f"{t} · " + (f"used by {', '.join(u)}" if u else "not used by a radio")
