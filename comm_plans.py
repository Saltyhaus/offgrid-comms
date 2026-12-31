"""
Comm plans and PACE -- optional, editable, importable.

A comm plan is a small JSON file: who wrote it and under what license, a
version (it goes up each time you save it in the editor, so a station
that gets it shared can tell it's newer), its
nets (frequency, mode, weekly UTC windows, groups) and message templates.
Plans live in ~/.config/offgrid-comms/plans/, one file each; none is on
until you switch it on. Import from a file (a regional net, an ARES plan, a
friend's), edit in the app, export to share.

PACE is your own list of ways to reach people, in order (Primary,
Alternate, Contingency, Emergency), each with an optional one-tap action.
Kept in ~/.config/offgrid-comms/pace.json.

Times in plans are UTC; the app shows local time next to them.
"""

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "offgrid-comms"
PLANS = DIR / "plans"
PACE = DIR / "pace.json"

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
MODES = ["JS8", "Winlink P2P", "Voice", "FT8", "RTTY", "ALE", "Mercury", "DMR", "Other"]
APP_FOR_MODE = {"JS8": "js8call", "FT8": "wsjtx"}

BUILTIN_TEMPLATES = [
    {"name": "Check-in", "text": "{call} checking in {time}Z {grid}, all OK"},
    {"name": "POSREP", "text": "POSREP {call} {time}Z {grid} {latlon} status: OK"},
    {"name": "5 W's", "text": "WHO: · WHAT: · WHEN: {time}Z · WHERE: {grid} · WHY:"},
    {"name": "2-minute drill", "text": "DRILL {call} {time}Z {grid} · status: · needs: · power: {battery} · next window:"},
]

PACE_LEVELS = ["P", "A", "C", "E"]
PACE_NAMES = {"P": "Primary", "A": "Alternate", "C": "Contingency", "E": "Emergency"}
ACTIONS = [("none", "No action, just a note"), ("thread", "Open a conversation"),
           ("app", "Open an app on a frequency"), ("plan", "Go to the next net of a plan")]


# ------------------------------------------------------------ windows

ALWAYS = {"day": "daily", "start": "00:00", "end": "24:00"}


def parse_windows(text):
    """'thu 01:00-03:00, sat 18:00-19:00, daily 12:00-12:30' -> [{day, start, end}]. No day
    ('12:00-12:30') is every day; 'always' (or '24/7') is all day, every day. Times are UTC.
    Raises ValueError with a readable message."""
    out = []
    for part in [p.strip() for p in re.split(r"[,;\n]", text or "") if p.strip()]:
        if part.lower() in ("always", "24/7", "all day", "24h"):
            out.append(dict(ALWAYS))
            continue
        m = re.match(r"^(?:(mon|tue|wed|thu|fri|sat|sun|daily)\w*\s+)?(\d{1,2}):?(\d{2})\s*-\s*(\d{1,2}):?(\d{2})$",
                     part, re.I)
        if not m:
            raise ValueError(f"'{part}' -- write it like 'thu 01:00-03:00', '12:00-12:30' (every day) or "
                             "'always' (UTC)")
        d, h1, m1, h2, m2 = m.groups()
        d = d or "daily"
        h1, m1, h2, m2 = int(h1), int(m1), int(h2), int(m2)
        if h1 > 23 or h2 > 24 or m1 > 59 or m2 > 59:
            raise ValueError(f"'{part}' has a time that doesn't exist")
        out.append({"day": d.lower()[:3] if d.lower() != "daily" else "daily",
                    "start": f"{h1:02d}:{m1:02d}", "end": f"{h2:02d}:{m2:02d}"})
    return out


def format_windows(windows):
    return ", ".join("always" if w == ALWAYS else f"{w['day']} {w['start']}-{w['end']}" for w in windows or [])


def _occurrences(window, now):
    """(start, end) datetimes (UTC) of this window around now: this week's and next."""
    days = range(7) if window["day"] == "daily" else [DAYS.index(window["day"])]
    sh, sm = map(int, window["start"].split(":"))
    eh, em = map(int, window["end"].split(":"))
    week0 = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    for w in (-1, 0, 1):
        for d in days:
            day = week0 + timedelta(days=d + 7 * w)
            start = day + timedelta(hours=sh, minutes=sm)
            end = day + timedelta(hours=eh, minutes=em)
            if end <= start:
                end += timedelta(days=1)                # runs past midnight UTC
            yield start, end


def _upcoming(plans, now, level):
    """Every window not over yet, across the plans that are on (and the nets their level allows)."""
    out, seen = [], set()
    for p in plans:
        if not p.get("enabled"):
            continue
        for net in p.get("nets") or []:
            if int(net.get("min_level") or 1) > level:
                continue
            for w in net.get("windows") or []:
                for start, end in _occurrences(w, now):
                    k = (p.get("name"), net.get("name"), start)
                    if end <= now or k in seen:
                        continue
                    seen.add(k)
                    out.append({"plan": p, "net": net, "start": start, "end": end, "live": start <= now})
    return out


def _first(x):
    """Order inside a group of overlapping nets: the security plan's first, then by start."""
    return (0 if x["plan"].get("_fsp") else 1, x["start"], x["plan"].get("name") or "", x["net"].get("name") or "")


def next_windows(plans, now=None, level=1):
    """The net(s) on now, or the next ones -- every window that overlaps the first, security plan's
    first (Dec 2026: two nets at once used to show only one, and the other got no reminder)."""
    now = now or datetime.now(timezone.utc)
    ups = _upcoming(plans, now, level)
    if not ups:
        return []
    live = [x for x in ups if x["live"]]
    if live:
        group = live
    else:
        first = min(ups, key=lambda x: x["start"])
        group = [x for x in ups if x["start"] < first["end"]]
    return sorted(group, key=_first)


def next_window(plans, now=None, level=1):
    """The net window on now, or the next one, across the plans that are on.
    Nets marked for a higher level than `level` (the active security plan's)
    are left out. When nets overlap, the security plan's comes first.
    {plan, net, start, end, live} or None."""
    g = next_windows(plans, now, level)
    return g[0] if g else None


def overlapping(x, plans, now=None, level=1):
    """The other windows (not over) that run at the same time as x -- due for a reminder or not."""
    now = now or datetime.now(timezone.utc)
    k = window_key(x)
    return sorted((y for y in _upcoming(plans, now, level)
                   if window_key(y) != k and y["start"] < x["end"] and x["start"] < y["end"]), key=_first)


def due_reminders(plans, now=None, level=1, extra=None):
    """Windows whose reminder is due now: not started, and starting within the plan's remind_min
    (or extra[(plan, net, start iso)] minutes, from REMIND ME). Grouped by start time:
    [[window, ...], ...], security plan's first in each."""
    now = now or datetime.now(timezone.utc)
    due = {}
    for x in _upcoming(plans, now, level):
        if x["live"]:
            continue
        rem = int(x["plan"].get("remind_min") or 0)
        k = window_key(x)
        rem = max(rem, int((extra or {}).get(k, 0)))
        if rem and (x["start"] - now).total_seconds() / 60 <= rem:
            due.setdefault(x["start"], []).append(x)
    return [sorted(v, key=_first) for _s, v in sorted(due.items())]


def window_key(x):
    return (x["plan"].get("name"), x["net"].get("name"), x["start"].isoformat())


def today_windows(plans, now=None, level=1):
    """Today's net windows (local day) across the plans that are on, in time order:
    [{plan, net, start, end, state}] -- state done | live | next | later (only the first
    upcoming one is 'next')."""
    now = now or datetime.now(timezone.utc)
    day = now.astimezone().date()
    seen, out = set(), []
    for p in plans:
        if not p.get("enabled"):
            continue
        for net in p.get("nets") or []:
            if int(net.get("min_level") or 1) > level:
                continue
            for w in net.get("windows") or []:
                for start, end in _occurrences(w, now):
                    if start.astimezone().date() != day:
                        continue
                    k = (p.get("name"), net.get("name"), start)
                    if k in seen:
                        continue
                    seen.add(k)
                    state = "done" if end <= now else ("live" if start <= now else "later")
                    out.append({"plan": p, "net": net, "start": start, "end": end, "state": state})
    out.sort(key=lambda x: (x["start"], _first(x)))
    for x in out:
        if x["state"] == "later":
            x["state"] = "next"
            break
    for x in out:                    # nets that run at the same time, marked on both
        x["overlaps"] = [y for y in out if y is not x and y["start"] < x["end"] and x["start"] < y["end"]]
    return out


def is_voice(mode):
    """A net you talk on (VOICE setup) rather than a data mode."""
    return (mode or "").strip().upper() in ("VOICE", "SSB", "LSB", "USB", "AM", "FM")


def countdown(start, now=None):
    """'02:50:12' to start (hours can pass 24)."""
    now = now or datetime.now(timezone.utc)
    s = max(0, int((start - now).total_seconds()))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def describe_window(nw, now=None, tail_min=None):
    """'Regional Net · NA regional · Thu 17:00 local (in 2 h 5 min) · 7.107 JS8'."""
    now = now or datetime.now(timezone.utc)
    net, plan = nw["net"], nw["plan"]
    local = nw["start"].astimezone()
    if nw["live"]:
        left = int((nw["end"] - now).total_seconds() // 60)
        when = f"on now, {left} min left"
        tail = int(plan.get("monitor_tail_min") or 0) if tail_min is None else tail_min
        if tail and left <= tail:
            when += " -- monitor to the end"
    else:
        mins = int((nw["start"] - now).total_seconds() // 60)
        span = f"{mins // 60} h {mins % 60} min" if mins >= 60 else f"{mins} min"
        day = local.strftime("%a %H:%M") if mins > 18 * 60 else local.strftime("%H:%M")
        when = f"{day} local (in {span})"
    freq = f"{float(net['freq_mhz']):.3f} {net.get('mode', '')}".strip() if net.get("freq_mhz") else net.get("mode", "")
    return " · ".join(x for x in (plan.get("name"), net.get("name"), when, freq) if x)


# ------------------------------------------------------------ plans on disk

def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "plan"


def validate(plan):
    """Clean a plan dict (from a file or the editor). Raises ValueError."""
    if not isinstance(plan, dict) or not str(plan.get("name", "")).strip():
        raise ValueError("a plan needs a name")
    out = {"format": "offgrid-comm-plan/1", "name": " ".join(str(plan["name"]).split()),
           "author": str(plan.get("author", "")).strip(), "license": str(plan.get("license", "")).strip(),
           "source": str(plan.get("source", "")).strip(), "notes": str(plan.get("notes", "")).strip(),
           "enabled": bool(plan.get("enabled", False)), "version": max(1, int(plan.get("version", 1) or 1)),
           "remind_min": int(plan.get("remind_min", 15) or 0),
           "monitor_tail_min": int(plan.get("monitor_tail_min", 0) or 0), "nets": [], "templates": []}
    for n in plan.get("nets") or []:
        name = " ".join(str(n.get("name", "")).split())
        if not name:
            raise ValueError("every net needs a name")
        freq = n.get("freq_mhz")
        if freq not in (None, ""):
            try:
                freq = float(str(freq).replace(",", "."))
            except ValueError:
                raise ValueError(f"{name}: the frequency has to be in MHz, e.g. 7.107")
            if not 0.1 < freq < 3000:
                raise ValueError(f"{name}: {freq} MHz doesn't look right")
        else:
            freq = None
        wins = n.get("windows") or []
        if isinstance(wins, str):
            wins = parse_windows(wins)
        else:
            wins = parse_windows(format_windows(wins))
        groups = n.get("groups") or []
        if isinstance(groups, str):
            groups = groups.replace(",", " ").split()
        net = {"name": name, "freq_mhz": freq, "mode": str(n.get("mode", "")).strip(),
               "windows": wins, "groups": [str(g).strip() for g in groups if str(g).strip()],
               "band_side": "other" if n.get("band_side") == "other" else "amateur",
               "notes": str(n.get("notes", "")).strip(), "min_level": _level(n.get("min_level"))}
        net.update(_radio_fields(name, freq, n))
        out["nets"].append(net)
    for t in plan.get("templates") or []:
        if str(t.get("name", "")).strip() and str(t.get("text", "")).strip():
            out["templates"].append({"name": str(t["name"]).strip(), "text": str(t["text"]).strip()})
    return out


# ------------------------------------------------------------ a net on a VHF/UHF radio
# Optional, for 2 m / 70 cm nets: tx_mhz (a repeater's input; None = simplex), tone_tx / tone_rx
# ('100.0' or 'D023'; '' = none), narrow (12.5 kHz). The net editor also takes an offset
# ('+0.6', '-5'). Nets without them are simplex, no tone, wide.

def parse_tx(text, freq):
    """'' -> None (simplex); '+0.6' / '-5' -> freq + offset; '146.34' -> that. MHz."""
    t = str(text if text is not None else "").strip().replace(",", ".")
    if not t:
        return None
    v = float(t)
    if t[0] in "+-":
        if freq is None:
            raise ValueError("an offset needs the net's frequency")
        v = round(float(freq) + v, 6)
    return None if freq is not None and abs(v - float(freq)) < 1e-6 else v


def offset_text(net):
    """How the editor shows a net's TX: '+0.600', '-5.000', '146.340', or '' (simplex)."""
    tx, f = net.get("tx_mhz"), net.get("freq_mhz")
    if tx is None or f is None:
        return ""
    off = round(tx - f, 6)
    return f"{off:+.3f}" if abs(off) < 10 else f"{tx:.4f}"


def _radio_fields(name, freq, n):
    import tones
    out = {}
    try:
        tx = n.get("tx_mhz")
        tx = parse_tx(n.get("tx_offset"), freq) if n.get("tx_offset") not in (None, "") else (
            None if tx in (None, "") else parse_tx(str(tx), freq))
    except ValueError as e:
        raise ValueError(f"{name}: the repeater offset / TX frequency: {e}")
    if tx is not None:
        if not 0.1 < tx < 3000:
            raise ValueError(f"{name}: TX {tx} MHz doesn't look right")
        out["tx_mhz"] = tx
    for k in ("tone_tx", "tone_rx"):
        v = n.get(k)
        if v not in (None, "", 0, "0"):
            try:
                out[k] = tones.tone_text(tones.parse_tone(v))
            except ValueError as e:
                raise ValueError(f"{name}: {e}")
    if n.get("narrow"):
        out["narrow"] = True
    return out


def is_dmr(net):
    return (net.get("mode") or "").strip().upper() == "DMR"


def uv_channel(net, name=None):
    """A plan's net as a UV-PRO channel: (channel, notes) -- or (None, why it can't be one).
    Other services (band_side 'other': GMRS, marine, business) and TX outside the ham bands are
    receive only: the UV-PRO isn't type-accepted for them."""
    import uvpro_channels as uc
    f = net.get("freq_mhz")
    if not f:
        return None, "no frequency"
    if is_dmr(net):
        return None, "DMR -- the UV-PRO is analog only"
    rx = int(round(float(f) * 1e6))
    if not any(lo <= rx <= hi for lo, hi in uc.RX_RANGES):
        return None, f"{float(f):.3f} MHz -- outside the UV-PRO's {uc.RANGE_TEXT} MHz"
    tx = int(round(float(net["tx_mhz"]) * 1e6)) if net.get("tx_mhz") else rx
    ch = {"name": name or net.get("name", ""), "rx_hz": rx, "tx_hz": tx,
          "tx_tone": uc.parse_tone(net.get("tone_tx") or ""), "rx_tone": uc.parse_tone(net.get("tone_rx") or ""),
          "power": "H", "wide": not net.get("narrow"), "scan": True,
          "rx_only": net.get("band_side") == "other"}
    try:
        return uc.check(ch)
    except ValueError as e:
        return None, str(e)


def uv_plan(plan, plain=False):
    """A plan's nets on the UV-PRO: ([(net name, channel)], [(net name, why skipped)], [notes]).
    plain: channels named NET 1, NET 2 ... (the security plan's: nothing on the radio's screen says
    whose they are). Same frequency, offset and tones twice: once."""
    chans, skipped, notes, seen = [], [], [], set()
    for net in plan.get("nets") or []:
        ch, more = uv_channel(net, name=f"NET {len(chans) + 1}" if plain else None)
        if ch is None:
            skipped.append((net["name"], more))
            continue
        key = (ch["rx_hz"], ch["tx_hz"], ch["tx_tone"], ch["rx_tone"])
        if key in seen:
            skipped.append((net["name"], "same channel as a net above"))
            continue
        seen.add(key)
        chans.append((net["name"], ch))
        notes += [f"{net['name']}: {x}" for x in more]
    return chans, skipped, notes


def uv_sig(chans):
    """A fingerprint of what a plan puts on the radio: changes when a net's channel does."""
    import hashlib
    import json as _json
    return hashlib.sha1(_json.dumps([[n, c["name"], c["rx_hz"], c["tx_hz"], c["tx_tone"], c["rx_tone"], c["wide"],
                                      c.get("rx_only")] for n, c in chans]).encode()).hexdigest()[:12]


def _level(v):
    """A net's 'only from level N up' (1-3; 1 = always)."""
    try:
        return min(max(int(v or 1), 1), 3)
    except (TypeError, ValueError):
        return 1


def load_all(d=None):
    d = Path(d or PLANS)
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            p = validate(json.loads(f.read_text()))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        p["_file"] = str(f)
        out.append(p)
    return out


def save(plan, d=None):
    d = Path(d or PLANS)
    d.mkdir(parents=True, exist_ok=True)
    p = validate(plan)
    f = Path(plan.get("_file") or d / f"{_slug(p['name'])}.json")
    if not plan.get("_file"):
        i = 2
        while f.exists():
            f = d / f"{_slug(p['name'])}-{i}.json"
            i += 1
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(p, indent=1))
    os.replace(tmp, f)
    p["_file"] = str(f)
    return p


def delete(plan):
    try:
        Path(plan["_file"]).unlink()
    except (KeyError, OSError):
        pass


def import_file(path, d=None):
    """A plan file someone made (a regional net, ARES...). Comes in switched off."""
    data = json.loads(Path(path).read_text())
    data["enabled"] = False
    data.pop("_file", None)
    return save(data, d)


def export(plan, path):
    p = {k: v for k, v in plan.items() if not k.startswith("_")}
    p["enabled"] = False
    Path(path).write_text(json.dumps(p, indent=1))


def templates(plans):
    """Built-in templates first, then those of the plans that are on."""
    out = [dict(t, plan="") for t in BUILTIN_TEMPLATES]
    for p in plans:
        if p.get("enabled"):
            out += [dict(t, plan=p["name"]) for t in p.get("templates") or []]
    return out


def fill(text, **v):
    """{call} {time} {date} {grid} {latlon} {battery} -- unknown ones stay as they are."""
    return re.sub(r"\{(\w+)\}", lambda m: str(v[m.group(1)]) if v.get(m.group(1)) not in (None, "") else
                  ("?" if m.group(1) in ("grid", "latlon", "battery") else m.group(0)), text)


# ------------------------------------------------------------ PACE

def load_pace(path=None):
    try:
        steps = json.loads(Path(path or PACE).read_text()).get("steps") or []
    except (OSError, ValueError, AttributeError):
        return []
    return [clean_step(s) for s in steps if isinstance(s, dict)]


def clean_step(s):
    lvl = str(s.get("level", "P")).upper()[:1]
    act = s.get("action") or {}
    return {"level": lvl if lvl in PACE_LEVELS else "P", "title": " ".join(str(s.get("title", "")).split()),
            "note": str(s.get("note", "")).strip(),
            "action": {"type": act.get("type", "none") if act.get("type") in dict(ACTIONS) else "none",
                       "target": str(act.get("target", "")).strip()}}


def save_pace(steps, path=None):
    p = Path(path or PACE)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"steps": [clean_step(s) for s in steps]}, indent=1))
    os.replace(tmp, p)


def example_pace(home="N0CALL"):
    return [
        {"level": "P", "title": "HF mail to home", "note": "Mercury, the usual way",
         "action": {"type": "thread", "target": home}},
        {"level": "A", "title": "Email or text through home", "note": "New message, a contact or a real address",
         "action": {"type": "thread", "target": ""}},
        {"level": "C", "title": "JS8Call / Winlink P2P", "note": "When home doesn't answer",
         "action": {"type": "app", "target": "js8call 7.078"}},
        {"level": "E", "title": "PLB", "note": "Life threatening only: antenna up, clear sky, press and hold",
         "action": {"type": "none", "target": ""}},
    ]
