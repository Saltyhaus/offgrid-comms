"""
Share this station's radio settings: a file (USB) or an HF attachment.

    offgrid-settings/1  (JSON, saved as <CALL>-settings.ogsettings)

You pick the parts. What never goes in a file, whatever you pick: serial
ports, sound cards, Bluetooth addresses, this station's callsign, the
Winlink password (Pat keeps it in its own config, which is never read),
station keys. On import a radio this computer already has keeps its own
port and sound card; a new one is added with none, to be picked in Radio
profiles.

Parts:
  radios    Radio profiles: Hamlib rig, speed, rig control port, extra
            rigctld arguments
  setups    DATA / VOICE setups saved with radio_profile.py (per radio)
  mercury   Mercury and mail settings (ports, extra args, resume time,
            quick messages) and mercury.ini values such as [audio]
            tx_gain_db
  stations  home, the field stations, your names for them, Direct, relay
  mesh      Reticulum on HF (modem73 modes and ports) and your TNCs
  pat       OffGrid's Pat settings (page address, listen)
"""

import json
import os
import re
import time
from pathlib import Path

FORMAT = "offgrid-settings/1"
EXT = ".ogsettings"
PROFILE_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "radio-profile"
PROFILE_IDS = {1035: "ft991a", 2045: "kx3", 2050: "tx500"}   # hamlib model -> radio_profile radio (as systems_page)

PARTS = [
    ("radios", "Radio profiles", "Rig, speed, rig control port (not the serial port or sound card)"),
    ("setups", "DATA / VOICE setups", "The saved radio setups, per radio"),
    ("mercury", "Mercury and mail", "Ports, resume time, quick messages, TX gain (mercury.ini)"),
    ("stations", "Stations", "Home, field stations, their names, Direct and relay"),
    ("mesh", "Mesh and TNCs", "modem73 modes and ports, your TNCs (not their Bluetooth addresses or ports)"),
    ("aprs", "APRS", "Frequency, path, position reports, iGate (not the callsign)"),
    ("pat", "Pat", "Page address and listen (never the Winlink password)"),
]
NEVER = "Never included: serial ports, sound cards, Bluetooth addresses, this station's callsign, " \
        "the Winlink password and station keys."

RADIO_KEYS = ("hamlib_model", "baud", "rigctld_port", "rigctld_extra_args")
# how a radio is wired here (its interface, PTT, ports) belongs to this station
LOCAL_RADIO_KEYS = ("device", "audio_device", "mercury_audio", "interface", "interfaces", "ptt", "ptt_port", "rts",
                    "dtr", "handshake", "stop_bits", "hamlib_conf")
MERCURY_KEYS = ("base_port", "extra_args", "retry_wait", "resume_mail_after", "startup_timeout", "category",
                "attach_gps", "quick_messages", "home_status_url")
STATION_KEYS = ("peers", "field_stations", "station_names", "direct_stations", "relay_station")
# kept out of shared settings: machine-specific, private, or [crypto] (encryption is
# each station's own choice, never switched on by a settings file or a kit)
INI_SKIP = re.compile(r"device|card|call|path|dir|file|host|key|pass|secret|crypto", re.I)


def rp_id(rc):
    import radio_profile
    return radio_profile.profile_id(rc)


class Bad(ValueError):
    pass


# ------------------------------------------------------------ export

def setup_files(cfg):
    """{radio name: {setup name: data}} for radios with saved DATA/VOICE setups."""
    out = {}
    for name, rc in (cfg.get("radios") or {}).items():
        rid = rp_id(rc)
        if not rid:
            continue
        d = PROFILE_HOME / rid
        got = {}
        for p in sorted(d.glob("*.json")) if d.is_dir() else []:
            if p.name == "current.json":
                continue
            try:
                got[p.stem] = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
        if got:
            out[name] = got
    return out


def read_ini(path):
    """{section: {key: value}} from mercury.ini, minus anything machine-specific."""
    out, sec = {}, None
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        s = line.strip()
        if not s or s[0] in "#;":
            continue
        m = re.match(r"^\[(.+)\]$", s)
        if m:
            sec = m.group(1).strip()
            continue
        if sec and "=" in s:
            k, _, v = s.partition("=")
            k, v = k.strip(), v.strip()
            if not INI_SKIP.search(k) and not INI_SKIP.search(sec):
                out.setdefault(sec, {})[k] = v
    return out


def available(cfg):
    """{part: short description of what this computer has}, for the export box."""
    mc = cfg.get("mercury") or {}
    ini = read_ini(Path(mc.get("workdir") or "").expanduser() / "mercury.ini") if mc.get("workdir") else {}
    st = setup_files(cfg)
    have = {
        "radios": ", ".join(cfg.get("radios") or {}) or "none",
        "setups": "; ".join(f"{r}: {', '.join(s)}" for r, s in st.items()) or "none saved yet",
        "mercury": "settings" + (", mercury.ini " + ", ".join(f"{k}" for s in ini.values() for k in s) if ini else ""),
        "stations": ", ".join(list(mc.get("peers") or []) + list(mc.get("field_stations") or [])) or "none",
        "mesh": ", ".join((cfg.get("modes") or {}).keys()) or "-",
        "aprs": f"{(cfg.get('aprs') or {}).get('freq_mhz', 144.39)} MHz, path {(cfg.get('aprs') or {}).get('path', '')}",
        "pat": (cfg.get("pat") or {}).get("addr", "-"),
    }
    return have


def collect(cfg, parts, radios=None, call=""):
    """The settings document. parts: the PART ids ticked; radios: limit
    radios/setups to these names (None = all)."""
    parts = [p for p, _t, _d in PARTS if p in set(parts)]
    if not parts:
        raise Bad("pick at least one part")
    mc = cfg.get("mercury") or {}
    doc = {"format": FORMAT, "from": (call or "").upper(), "made": int(time.time()), "parts": {}}
    pick = (lambda n: True) if radios is None else (lambda n: n in set(radios))
    for p in parts:
        if p == "radios":
            doc["parts"]["radios"] = {n: {k: rc[k] for k in RADIO_KEYS if k in rc}
                                      for n, rc in (cfg.get("radios") or {}).items() if pick(n)}
        elif p == "setups":
            doc["parts"]["setups"] = {n: s for n, s in setup_files(cfg).items() if pick(n)}
        elif p == "mercury":
            m = {k: mc[k] for k in MERCURY_KEYS if k in mc}
            ini = read_ini(Path(mc.get("workdir") or "").expanduser() / "mercury.ini") if mc.get("workdir") else {}
            if ini:
                m["ini"] = ini
            doc["parts"]["mercury"] = m
        elif p == "stations":
            me = (mc.get("mycall") or "").upper()
            s = {k: mc[k] for k in STATION_KEYS if k in mc}
            # field_stations stays whole (every station's list includes itself);
            # "direct to me" means nothing to the computer that reads it
            if "direct_stations" in s:
                s["direct_stations"] = [c for c in s["direct_stations"] if str(c).upper() != me]
            doc["parts"]["stations"] = s
        elif p == "mesh":
            mesh = {"modes": cfg.get("modes") or {}}
            m73 = cfg.get("modem73") or {}
            mesh["modem73"] = {k: m73[k] for k in ("control_port", "kiss_port") if k in m73}
            if "channel" in (cfg.get("anytone") or {}):
                mesh["anytone"] = {"channel": cfg["anytone"]["channel"]}
            if cfg.get("tncs"):
                mesh["tncs"] = {n: {k: v for k, v in t.items() if k not in ("mac", "path", "rfcomm_bin")}
                                for n, t in cfg["tncs"].items()}
            doc["parts"]["mesh"] = mesh
        elif p == "aprs":
            ap = cfg.get("aprs") or {}
            doc["parts"]["aprs"] = {k: ap[k] for k in ("freq_mhz", "path", "follow_plan", "position", "igate")
                                    if k in ap}
            if isinstance(doc["parts"]["aprs"].get("igate"), dict):
                doc["parts"]["aprs"]["igate"] = {k: v for k, v in doc["parts"]["aprs"]["igate"].items()
                                                 if k != "passcode"}
        elif p == "pat":
            pat = cfg.get("pat") or {}
            doc["parts"]["pat"] = {k: pat[k] for k in ("addr", "listen") if k in pat}
    return doc


def dumps(doc):
    return json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False)


def file_name(call):
    return f"{(call or 'station').upper()}-settings{EXT}"


# ------------------------------------------------------------ import

def loads(text):
    try:
        doc = json.loads(text)
    except ValueError:
        raise Bad("not a settings file (not JSON)")
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or not isinstance(doc.get("parts"), dict):
        raise Bad("not an OffGrid settings file")
    known = {p for p, _t, _d in PARTS}
    doc["parts"] = {k: v for k, v in doc["parts"].items() if k in known and isinstance(v, dict)}
    for n, rc in (doc["parts"].get("radios") or {}).items():
        for k in LOCAL_RADIO_KEYS:
            rc.pop(k, None)                 # never trust a file with this computer's ports
        if not isinstance(rc.get("hamlib_model", 0), int):
            raise Bad(f"{n}: the Hamlib model isn't a number")
    return doc


def describe(doc, cfg):
    """[(part, title, what, replaces)] for the import box."""
    rows = []
    title = {p: t for p, t, _d in PARTS}
    have_radios = set(cfg.get("radios") or {})
    for p in [x for x, _t, _d in PARTS if x in doc["parts"]]:
        v = doc["parts"][p]
        if p == "radios":
            what = ", ".join(f"{n}" + ("" if n in have_radios else " (new)") for n in v)
            rows.append((p, title[p], what, bool(set(v) & have_radios)))
        elif p == "setups":
            what = "; ".join(f"{n}: {', '.join(s)}" for n, s in v.items())
            rows.append((p, title[p], what, True))
        elif p == "mercury":
            ini = v.get("ini") or {}
            what = "settings" + (", mercury.ini " + ", ".join(f"[{s}] {k}={val}" for s, kv in ini.items()
                                                               for k, val in kv.items()) if ini else "")
            if "tx_gain_db" in str(ini):
                what += " -- TX gain suits the sender's sound card; check it with Level check"
            rows.append((p, title[p], what, True))
        elif p == "stations":
            what = ", ".join(list(v.get("peers") or []) + list(v.get("field_stations") or []))
            rows.append((p, title[p], what, True))
        else:
            rows.append((p, title[p], ", ".join(sorted(v)), True))
    return rows


def _short(v):
    t = json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else ("(none)" if v in (None, "") else str(v))
    return t if len(t) <= 40 else t[:37] + "…"


def _diff(prefix, cur, new, out):
    """'prefix key: old -> new' lines for what new changes in cur (flat dicts;
    lists and nested values compared whole)."""
    for k, v in (new or {}).items():
        old = (cur or {}).get(k)
        if old != v:
            out.append(f"{prefix}{k}: {_short(old)} → {_short(v)}")


def changes(doc, cfg, part, setups_home=None):
    """What importing `part` would change here, line by line -- [] when nothing.
    Reads only; changes nothing."""
    v = doc["parts"].get(part)
    out = []
    if v is None:
        return out
    mc = cfg.get("mercury") or {}
    if part == "radios":
        have = cfg.get("radios") or {}
        for n, rc in v.items():
            if n not in have:
                out.append(f"{n}: new radio (then pick its serial port and sound card)")
            else:
                _diff(f"{n} ", {k: have[n].get(k) for k in RADIO_KEYS},
                      {k: rc[k] for k in RADIO_KEYS if k in rc}, out)
    elif part == "setups":
        home = Path(setups_home or PROFILE_HOME)
        radios = cfg.get("radios") or {}
        for n, sets in v.items():
            rid = rp_id(radios.get(n) or {})
            if not rid:
                out.append(f"{n}: skipped -- no such radio here (take Radio profiles too)")
                continue
            for name, data in sets.items():
                f = home / rid / f"{name}.json"
                try:
                    cur = json.loads(f.read_text())
                except (OSError, ValueError):
                    cur = None
                if cur is None:
                    out.append(f"{n} {name} setup: new")
                elif cur != data:
                    out.append(f"{n} {name} setup: replaces yours")
    elif part == "mercury":
        _diff("", {k: mc.get(k) for k in MERCURY_KEYS}, {k: v[k] for k in MERCURY_KEYS if k in v}, out)
        if v.get("ini") and mc.get("workdir"):
            cur = read_ini(Path(mc["workdir"]).expanduser() / "mercury.ini")
            for sec, kv in v["ini"].items():
                _diff(f"mercury.ini [{sec}] ", cur.get(sec) or {},
                      {k: x for k, x in kv.items() if not (INI_SKIP.search(k) or INI_SKIP.search(sec))}, out)
    elif part == "stations":
        _diff("", {k: mc.get(k) for k in STATION_KEYS}, {k: v[k] for k in STATION_KEYS if k in v}, out)
    elif part == "mesh":
        if isinstance(v.get("modes"), dict):
            _diff("mode ", cfg.get("modes") or {}, v["modes"], out)
        if isinstance(v.get("modem73"), dict):
            _diff("modem73 ", cfg.get("modem73") or {}, v["modem73"], out)
        for n, t in (v.get("tncs") or {}).items():
            cur = (cfg.get("tncs") or {}).get(n)
            if cur is None:
                out.append(f"TNC {n}: new (pair it here)")
            else:
                _diff(f"TNC {n} ", cur, {k: x for k, x in t.items() if k not in ("mac", "path", "rfcomm_bin")}, out)
    elif part == "aprs":
        ap = cfg.get("aprs") or {}
        flat = {k: x for k, x in v.items() if k != "igate"}
        _diff("", ap, flat, out)
        if isinstance(v.get("igate"), dict):
            _diff("iGate ", ap.get("igate") or {}, v["igate"], out)
    elif part == "pat":
        _diff("", cfg.get("pat") or {}, v, out)
    return out


def _set_ini(path, values, skip=True):
    """Set [section] key = value lines in place (comments and the rest kept).
    skip: leave out machine-specific keys (for shared settings); the app's
    own writes (mercury_crypto's key paths) pass skip=False."""
    p = Path(path)
    try:
        lines = p.read_text().splitlines()
    except OSError:
        lines = []
    for sec, kv in values.items():
        start = next((i for i, l in enumerate(lines) if l.strip() == f"[{sec}]"), None)
        if start is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.append(f"[{sec}]")
            start = len(lines) - 1
        end = next((i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
        for k, v in kv.items():
            if skip and (INI_SKIP.search(k) or INI_SKIP.search(sec)):
                continue
            hit = next((i for i in range(start + 1, end)
                        if re.match(rf"^\s*{re.escape(k)}\s*=", lines[i])), None)
            if hit is not None:
                lines[hit] = f"{k} = {v}"
            else:
                lines.insert(end, f"{k} = {v}")
                end += 1
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name("." + p.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    os.replace(tmp, p)


def apply(doc, cfg, parts, setups_home=None):
    """Take the ticked parts into cfg (and the setup / ini files). Returns
    (changed config keys, notes, new radios without a port)."""
    parts = set(parts) & set(doc["parts"])
    changed, notes, need_port = set(), [], []
    mc = cfg.setdefault("mercury", {})
    me = (mc.get("mycall") or "").upper()
    for p in [x for x, _t, _d in PARTS if x in parts]:
        v = doc["parts"][p]
        if p == "radios":
            radios = cfg.setdefault("radios", {})
            for n, rc in v.items():
                cur = radios.get(n)
                new = {k: rc[k] for k in RADIO_KEYS if k in rc}
                if cur:
                    cur.update(new)
                else:
                    new.update(device="", audio_device=None, mercury_audio=None)
                    new.setdefault("rigctld_extra_args", [])
                    radios[n] = new
                    need_port.append(n)
            # two radios on one rig control port can't both run
            used = {}
            for n, rc in radios.items():
                port = int(rc.get("rigctld_port") or 0)
                if port in used:
                    notes.append(f"{n} and {used[port]} share rig control port {port} -- change one in Radio profiles")
                used.setdefault(port, n)
            changed.add("radios")
            notes.append(f"radios: {', '.join(v)}")
        elif p == "setups":
            home = Path(setups_home or PROFILE_HOME)
            radios = cfg.get("radios") or {}
            for n, s in v.items():
                rid = rp_id(radios.get(n) or {})
                if not rid:
                    notes.append(f"setups for {n} skipped: no such radio here (take Radio profiles too)")
                    continue
                d = home / rid
                d.mkdir(parents=True, exist_ok=True)
                for name, data in s.items():
                    if not re.match(r"^[A-Za-z0-9_-]{1,40}$", name) or not isinstance(data, dict):
                        continue
                    tmp = d / f".{name}.json.tmp"
                    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
                    os.replace(tmp, d / f"{name}.json")
                notes.append(f"{n} setups: {', '.join(s)}")
        elif p == "mercury":
            for k in MERCURY_KEYS:
                if k in v:
                    mc[k] = v[k]
            if v.get("ini") and mc.get("workdir"):
                _set_ini(Path(mc["workdir"]).expanduser() / "mercury.ini", v["ini"])
                notes.append("mercury.ini: " + ", ".join(f"{k}={x}" for kv in v["ini"].values() for k, x in kv.items()))
            changed.add("mercury")
            notes.append("Mercury and mail settings")
        elif p == "stations":
            for k in STATION_KEYS:
                if k in v:
                    mc[k] = v[k]
            for k in ("direct_stations",):
                if isinstance(mc.get(k), list):
                    mc[k] = [c for c in mc[k] if str(c).upper() != me]
            if me and isinstance(mc.get("relay_station"), str) and mc["relay_station"].upper() == me:
                mc["relay_station"] = ""
            changed.add("mercury")
            notes.append("stations: " + ", ".join(list(v.get("field_stations") or [])))
        elif p == "mesh":
            if isinstance(v.get("modes"), dict):
                cfg["modes"] = v["modes"]
                changed.add("modes")
            if isinstance(v.get("modem73"), dict):
                cfg.setdefault("modem73", {}).update(v["modem73"])
                changed.add("modem73")
            if isinstance(v.get("tncs"), dict):
                mine = cfg.setdefault("tncs", {})
                for n, t in v["tncs"].items():
                    if isinstance(t, dict) and t.get("kind") in ("rfcomm", "ble", "serial", "tcp"):
                        t = {k: x for k, x in t.items() if k not in ("mac", "path", "rfcomm_bin")}
                        mine[n] = dict(mine.get(n) or {}, **t)
                changed.add("tncs")
            if isinstance(v.get("anytone"), dict) and "channel" in v["anytone"]:
                cfg.setdefault("anytone", {})["channel"] = v["anytone"]["channel"]
                changed.add("anytone")
            notes.append("mesh and TNC settings")
        elif p == "aprs":
            mine = cfg.setdefault("aprs", {})
            for k in ("freq_mhz", "path", "follow_plan"):
                if k in v:
                    mine[k] = v[k]
            for k in ("position", "igate"):
                if isinstance(v.get(k), dict):
                    mine.setdefault(k, {}).update({x: y for x, y in v[k].items() if x != "passcode"})
            changed.add("aprs")
            notes.append("APRS settings")
        elif p == "pat":
            cfg.setdefault("pat", {}).update({k: v[k] for k in ("addr", "listen") if k in v})
            changed.add("pat")
            notes.append("Pat settings")
    return sorted(changed), notes, need_port
