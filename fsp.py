"""
Security plans (the FSP and anything like it): levels, what each level
means, where to go, what to bring, and the EMCON each level suggests.

One plan is *active*: its level drives the banner and the EMCON
suggestions. Other comm plans (a regional net, ARES...) can still be followed for
net reminders; the active plan can carry nets of its own, some only from a
level up.

Levels are always 1-3 underneath. What they're called is the plan's own:
a preset (MARSEC, ARES-style, Plain) or custom names and colours. Rules,
suggestions and (later) notices work on the number, so renaming never
breaks anything.

Two levels are kept per station:
  level   -- the plan's level (the family's / group's), set here or (later)
             by a notice someone sends;
  status  -- this station's own situation on the same scale ("I'm in a hot
             zone" = 3), which can suggest a tighter EMCON for itself.
Nothing changes EMCON by itself: a change only suggests one.

The file holds private details (places, people, phone numbers). It is kept
readable by you only and never goes on the air -- only short notices do
(phase 3). Plans live in ~/.config/offgrid-comms/fsp/, one JSON file each.
"""

import json
import os
import re
import stat
import time
from pathlib import Path

import comm_plans as cp
import keys

FORMAT = "offgrid-fsp/1"
DIR = cp.DIR / "fsp"
STATE = cp.DIR / "fsp_state.json"

COLORS = ("green", "blue", "amber", "orange", "red", "purple", "gray")
EMCON_DEFAULT = ["Routine", "Essential", "Silence", "Blackout"]

PRESETS = {
    "marsec": {"label": "MARSEC", "title": "MARSEC", "levels": [
        {"name": "MARSEC 1", "color": "green", "meaning": "Normal"},
        {"name": "MARSEC 2", "color": "amber", "meaning": "Heightened"},
        {"name": "MARSEC 3", "color": "red", "meaning": "Incident"}]},
    "ares": {"label": "ARES-style", "title": "Activation", "levels": [
        {"name": "Standby", "color": "blue", "meaning": "Be ready to respond"},
        {"name": "Alert", "color": "amber", "meaning": "Activation expected"},
        {"name": "Activated", "color": "red", "meaning": "Deployed"}]},
    "plain": {"label": "Plain", "title": "Level", "levels": [
        {"name": "Normal", "color": "green", "meaning": "All normal"},
        {"name": "Elevated", "color": "amber", "meaning": "Be ready"},
        {"name": "High", "color": "red", "meaning": "Act now"}]},
}
PRESET_ORDER = ("marsec", "ares", "plain", "custom")


# ------------------------------------------------------------ cleaning

def _s(v):
    return " ".join(str(v or "").split())


def _t(v):
    return str(v or "").strip()


def _int(v, lo, hi, default):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return default
    return min(max(n, lo), hi)


def _list(v):
    if isinstance(v, str):
        v = [x for x in re.split(r"[,\n]", v)]
    return [_s(x) for x in v or [] if _s(x)]


def validate(plan):
    """Clean a plan dict (from a file or HBlinkX). Raises ValueError with a
    readable message. Missing level fields come from the preset."""
    if not isinstance(plan, dict):
        raise ValueError("that isn't a security plan")
    if plan.get("format") not in (None, "", FORMAT):
        raise ValueError(f"unknown format '{plan.get('format')}' (this OffGrid reads {FORMAT})")
    name = _s(plan.get("name"))
    if not name:
        raise ValueError("a security plan needs a name")
    scale = plan.get("scale") or {}
    preset = str(scale.get("preset") or "marsec").lower()
    if preset not in PRESET_ORDER:
        raise ValueError(f"unknown level preset '{preset}' -- use marsec, ares, plain or custom")
    base = PRESETS.get(preset, PRESETS["plain"])
    title = _s(scale.get("title")) or base["title"]
    given = plan.get("levels") or []
    if not isinstance(given, list) or len(given) > 3:
        raise ValueError("levels: a list of exactly three (1, 2, 3)")
    by_n = {}
    for i, lv in enumerate(given):
        if not isinstance(lv, dict):
            raise ValueError(f"level {i + 1} isn't readable")
        by_n[_int(lv.get("n", i + 1), 1, 3, i + 1)] = lv
    levels = []
    for n in (1, 2, 3):
        lv, d = by_n.get(n, {}), base["levels"][n - 1]
        if preset == "custom" and not _s(lv.get("name")):
            raise ValueError(f"custom levels need a name for level {n}")
        color = str(lv.get("color") or d["color"]).lower()
        if color not in COLORS:
            raise ValueError(f"level {n}: colour '{color}' -- pick one of {', '.join(COLORS)}")
        levels.append({
            "n": n, "name": _s(lv.get("name")) or d["name"], "color": color,
            "meaning": _s(lv.get("meaning")) or d["meaning"],
            "emcon": _int(lv.get("emcon"), 1, 4, n),           # suggested for everyone at this level
            "my_emcon": _int(lv.get("my_emcon"), 1, 4, n),     # suggested for a station whose own status is this
            "what": _t(lv.get("what")), "where": _t(lv.get("where")), "bring": _list(lv.get("bring")),
            "checkins": _t(lv.get("checkins")), "comms": _t(lv.get("comms")),
            "rally": _s(lv.get("rally")), "measures": _list(lv.get("measures")),
            # the template's split: what sets it off, what the family does, what operators do
            "triggers": _t(lv.get("triggers")), "family": _list(lv.get("family")),
            "operator": _list(lv.get("operator")),
            # minutes between check-ins at this level; 0 = none. Text stays
            # what people read; this number is what apps act on.
            "checkin_min": _int(lv.get("checkin_min"), 0, 24 * 60, 0),
        })
    names = plan.get("emcon_names") or EMCON_DEFAULT
    if not isinstance(names, list) or len(names) != 4 or not all(_s(x) for x in names):
        raise ValueError("emcon_names: four names, for EMCON 1 to 4")
    rally = []
    for r in plan.get("rally") or []:
        if _s(r.get("name")):
            rid = _s(r.get("id")) or f"rally{len(rally) + 1}"
            rally.append({"id": rid, "name": _s(r["name"]), "details": _t(r.get("details")),
                          "who": _t(r.get("who"))})
    ids = {r["id"] for r in rally}
    for lv in levels:
        if lv["rally"] and lv["rally"] not in ids:
            raise ValueError(f"level {lv['n']}: rally point '{lv['rally']}' isn't in the rally list")
    contacts = []
    for c in plan.get("contacts") or []:
        if _s(c.get("name")):
            contacts.append({k: _t(c.get(k)) for k in ("name", "role", "phone", "radio", "notes")})
    plan_keys, seen = [], set()
    for k in plan.get("keys") or []:
        if not isinstance(k, dict):
            continue
        call, role = _s(k.get("call")).upper(), str(k.get("role") or "station").lower()
        if not call:
            raise ValueError("keys: every key needs the station's callsign")
        if role not in keys.ROLES:
            raise ValueError(f"keys: {call}'s role '{role}' -- use master, alternate or station")
        try:
            pub = keys.clean_pub(k.get("pub"))
        except keys.KeyError_ as e:
            raise ValueError(f"keys: {call}: {e}")
        if call in seen:
            raise ValueError(f"keys: {call} is listed twice")
        seen.add(call)
        plan_keys.append({"call": call, "role": role, "pub": pub, "name": _s(k.get("name"))})
    # nets ride on the comm-plan rules (times, frequencies, min_level)
    as_cp = cp.validate({"name": name, "nets": plan.get("nets") or []})
    extra = _extras(plan)
    return {
        **extra,
        "format": FORMAT, "name": name, "version": max(1, _int(plan.get("version"), 1, 10 ** 6, 1)),
        "author": _s(plan.get("author")), "updated": _s(plan.get("updated")), "notes": _t(plan.get("notes")),
        "scale": {"preset": preset, "title": title}, "levels": levels,
        "emcon_names": [_s(x) for x in names], "show_level_1": bool(plan.get("show_level_1", False)),
        "rally": rally, "contacts": contacts, "nets": as_cp["nets"],
        "remind_min": _int(plan.get("remind_min", 15), 0, 240, 15),
        "plans": _list(plan.get("plans")),
        "keys": plan_keys,
    }


# ------------------------------------------------------------ the rest of the template
#
# All optional: a plan without them is the same plan. Each is something a
# station shows (or, for standing orders, can act on) during an incident.

RULES = ("battery_below", "home_silent_min", "note")


def _date(v):
    v = _s(v)
    if v and not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
        raise ValueError(f"'{v}' -- write dates like 2026-11-21")
    return v


def _extras(plan):
    pace = [cp.clean_step(s) for s in plan.get("pace") or [] if isinstance(s, dict)]
    phases = []
    for ph in plan.get("phases") or []:
        if isinstance(ph, dict) and _s(ph.get("name")):
            phases.append({"name": _s(ph["name"]), "about": _t(ph.get("about")), "items": _list(ph.get("items")),
                           "from_level": _int(ph.get("from_level"), 1, 3, 3)})
    orders = []
    for o in plan.get("standing_orders") or []:
        if not isinstance(o, dict) or not _s(o.get("text")):
            continue
        r = o.get("rule") or {}
        kind = str(r.get("kind") or "note")
        if kind not in RULES:
            raise ValueError(f"standing order rule '{kind}' -- use {', '.join(RULES)}")
        rule = {"kind": kind}
        if kind == "battery_below":
            rule.update(value=_int(r.get("value"), 5, 95, 25), suggest_emcon=_int(r.get("suggest_emcon"), 1, 4, 3))
        elif kind == "home_silent_min":
            rule.update(value=_int(r.get("value"), 10, 24 * 60, 120))
        orders.append({"text": _t(o["text"]), "rule": rule})
    caches = [{"where": _s(c.get("where")), "what": _t(c.get("what")), "checked": _date(c.get("checked"))}
              for c in plan.get("caches") or [] if isinstance(c, dict) and _s(c.get("where"))]
    k = plan.get("kit") or {}
    kit = None
    if isinstance(k, dict) and (k.get("items") or k.get("order")):
        kit = {"name": _s(k.get("name")) or "Kit", "about": _t(k.get("about")),
               "from_level": _int(k.get("from_level"), 1, 3, 3), "order": _list(k.get("order")),
               "items": [{"item": _s(i.get("item")), "does": _t(i.get("does")), "notes": _t(i.get("notes"))}
                         for i in k.get("items") or [] if isinstance(i, dict) and _s(i.get("item"))]}
    dz = plan.get("disaster") or {}
    disaster = None
    if isinstance(dz, dict) and (dz.get("script") or dz.get("enter")):
        disaster = {"enter": _list(dz.get("enter")), "who": _t(dz.get("who")), "script": _t(dz.get("script")),
                    "marine": _t(dz.get("marine")), "ends": _t(dz.get("ends"))}
    drills = [{"every": _s(x.get("every")), "what": _t(x.get("what")), "last": _date(x.get("last"))}
              for x in plan.get("drills") or [] if isinstance(x, dict) and _s(x.get("what"))]
    return {"how_heard": _t(plan.get("how_heard")), "lowering": _t(plan.get("lowering")), "pace": pace,
            "phases": phases, "standing_orders": orders, "caches": caches, "kit": kit, "disaster": disaster,
            "drills": drills}


_EVERY = re.compile(r"every\s+(\d+(?:\.\d+)?)\s*(h|hr|hrs|hours?|m|min|mins|minutes?)\b", re.I)


def checkin_minutes(plan, n):
    """Minutes between check-ins at level n: the level's checkin_min when set,
    else read from its check-ins wording ("every 4 hours", "hourly",
    "every 30 min"); 0 when there's none. Apps should use this, not parse
    the text themselves."""
    lv = level(plan, n)
    if lv.get("checkin_min"):
        return lv["checkin_min"]
    text = (lv.get("checkins") or "").lower()
    m = _EVERY.search(text)
    if m:
        v = float(m.group(1))
        return int(v * 60 if m.group(2).startswith("h") else v)
    if re.search(r"\bhourly\b|every hour|each hour|top of (the|every|each) hour", text):
        return 60
    return 0


def battery_order(plan):
    """The plan's 'battery below N% -> EMCON X' order, or None."""
    for o in (plan or {}).get("standing_orders") or []:
        if o["rule"]["kind"] == "battery_below":
            return o
    return None


def stale_checks(plan, days=365, today=None):
    """Caches and drills not checked within `days` (or never)."""
    import datetime as _dt
    today = today or _dt.date.today()
    out = []
    for c in plan.get("caches") or []:
        if not c["checked"] or (today - _dt.date.fromisoformat(c["checked"])).days > days:
            out.append(f"{c['where']}: {'never checked' if not c['checked'] else 'checked ' + c['checked']}")
    return out


def phase_key(phase, item):
    return re.sub(r"[^a-z0-9]+", "-", f"{phase['name']}-{item}".lower())[:80]


# ------------------------------------------------------------ files (private)

def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "plan"


def _private_dir(d):
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass


def _write_private(path, data):
    path = Path(path)
    tmp = path.with_name("." + path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load_all(d=None):
    d = Path(d or DIR)
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            p = validate(json.loads(f.read_text()))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        p["_file"] = str(f)
        p["_id"] = f.stem
        out.append(p)
    return out


def save(plan, d=None):
    d = Path(d or DIR)
    _private_dir(d)
    p = validate(plan)
    f = Path(plan.get("_file") or d / f"{_slug(p['name'])}.json")
    _write_private(f, json.dumps(p, indent=1))
    p["_file"], p["_id"] = str(f), f.stem
    return p


def compare(plan, plans):
    """('new'|'newer'|'same'|'older', yours or None) by name and version."""
    mine = next((p for p in plans if p["name"].lower() == plan["name"].lower()), None)
    if not mine:
        return "new", None
    a, b = plan["version"], mine["version"]
    if a != b:
        return ("newer" if a > b else "older"), mine
    strip = lambda x: {k: v for k, v in x.items() if not k.startswith("_")}     # noqa: E731
    return ("same" if strip(plan) == strip(mine) else "newer"), mine


class NeedPassphrase(Exception):
    """The file is locked with a passphrase."""


def read_file(path, passphrase=None):
    """A plan file from anywhere (a USB drive...): (plan, envelope) --
    envelope is the signed wrapper, or None for a plain unsigned file.
    Raises NeedPassphrase for a locked file opened without one, ValueError
    for anything unreadable (wrong passphrase, bad signature...), OSError."""
    raw = Path(path).read_bytes()
    try:
        obj = json.loads(raw)
    except ValueError as e:
        raise ValueError(f"not a plan file ({e})")
    try:
        if keys.is_sealed(obj):
            if passphrase is None:
                raise NeedPassphrase()
            obj = json.loads(keys.unseal(obj, passphrase))
        env = None
        if keys.is_signed(obj):
            if obj.get("kind") != "fsp":
                raise ValueError(f"that's a signed {obj.get('kind')}, not a security plan")
            keys.check(obj)
            env, obj = obj, obj["data"]
    except keys.KeyError_ as e:
        raise ValueError(str(e))
    return validate(obj), env


def verdict(plan, env, my_call="", my_pub="", d=None):
    """How far to trust a plan file:
      {state: verified | mine | station | unknown | changed | unsigned,
       text, call, key, role}
    'unknown' / 'changed' mean: compare fingerprint words before trusting."""
    if not env:
        return {"state": "unsigned", "text": "Not signed: only use it if you made it or got it by hand",
                "call": "", "key": "", "role": None}
    call, pub = env["call"], env["key"]
    listed = keys.role_in_plan(plan, call, pub)
    how, role = keys.standing(call, pub, d=d, my_call=my_call, my_pub=my_pub)
    out = {"call": call, "key": pub, "role": role or listed}
    if how == "mine":
        out.update(state="mine", text=f"Signed by this station ({call})")
    elif how == "trusted" and role in keys.SIGNERS:
        out.update(state="verified", text=f"Verified: signed by {call} ({role})")
    elif how == "trusted":
        out.update(state="station", text=f"Signed by {call}, a station key -- not a master or alternate")
    elif how == "changed":
        out.update(state="changed", text=f"WARNING: signed by {call} with a key that isn't the one you have "
                                         f"for {call}. Check with them before trusting it.")
    else:
        out.update(state="unknown", text=f"Signed by {call}, a key this station doesn't know yet"
                                         + (f" (the plan lists it as {listed})" if listed else ""))
    return out


def use(plan, d=None):
    """Keep a plan you looked at: replaces yours of the same name."""
    _how, mine = compare(plan, load_all(d))
    p = {k: v for k, v in plan.items() if not k.startswith("_")}
    if mine:
        p["_file"] = mine["_file"]
    return save(p, d)


def delete(plan):
    try:
        Path(plan["_file"]).unlink()
    except (KeyError, OSError):
        pass


def _data(plan):
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def export(plan, path, call=None, passphrase=None, d=None):
    """A copy for a USB drive: signed by this station when call is given,
    locked with a passphrase when one is given. Always readable by you only."""
    data = _data(plan)
    obj = keys.sign("fsp", data, call, d=d) if call else data
    raw = json.dumps(obj, indent=1).encode()
    if passphrase:
        raw = json.dumps(keys.seal(raw, passphrase)).encode()
    _write_private(path, raw.decode())


def set_key(plan, call, role, pub, name="", d=None):
    """Add or change a station key in the plan (saves, version +1)."""
    call = call.upper()
    p = _data(plan)
    ks = [k for k in p.get("keys") or [] if k["call"] != call]
    ks.append({"call": call, "role": role, "pub": keys.clean_pub(pub), "name": name})
    p["keys"] = sorted(ks, key=lambda k: (keys.ROLES.index(k["role"]), k["call"]))
    p["version"] = plan["version"] + 1
    p["_file"] = plan.get("_file")
    return save(p, d)


def drop_key(plan, call, d=None):
    p = _data(plan)
    p["keys"] = [k for k in p.get("keys") or [] if k["call"] != call.upper()]
    p["version"] = plan["version"] + 1
    p["_file"] = plan.get("_file")
    return save(p, d)


def is_private(path):
    try:
        return not (os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO))
    except OSError:
        return True


# ------------------------------------------------------------ state

def load_state(path=None):
    try:
        s = json.loads(Path(path or STATE).read_text())
    except (OSError, ValueError):
        s = {}
    return {"active": str(s.get("active") or ""), "level": _int(s.get("level"), 1, 3, 1),
            "level_by": _s(s.get("level_by")), "level_at": float(s.get("level_at") or 0),
            "status": _int(s.get("status"), 1, 3, 1), "status_at": float(s.get("status_at") or 0),
            "drill": bool(s.get("drill", False)), "checkin_at": float(s.get("checkin_at") or 0),
            "checks": {str(k): float(v) for k, v in (s.get("checks") or {}).items()
                       if isinstance(v, (int, float))},
            # each plan keeps its own level: the family can be at 1 while a club activation is at 3
            "levels": {str(k): {"level": _int(v.get("level"), 1, 3, 1), "level_by": _s(v.get("level_by")),
                                "level_at": float(v.get("level_at") or 0)}
                       for k, v in (s.get("levels") or {}).items() if isinstance(v, dict)}}


def plan_level(state, plan_id):
    """(level, level_by, level_at) a plan is at -- the active one's is in
    state["level"], the others' in state["levels"]."""
    if plan_id == state.get("active"):
        return state["level"], state.get("level_by", ""), state.get("level_at", 0)
    v = (state.get("levels") or {}).get(plan_id) or {}
    return v.get("level", 1), v.get("level_by", ""), v.get("level_at", 0)


def switch_active(state, plan_id):
    """Make another plan the active one: the old one's level is kept with it,
    the new one's level comes back. Your own status, drill and check-in
    stay as they are (they're about you, not the plan)."""
    s = dict(state)
    if plan_id == s.get("active"):
        return s
    levels = dict(s.get("levels") or {})
    if s.get("active"):
        levels[s["active"]] = {"level": s["level"], "level_by": s.get("level_by", ""),
                               "level_at": s.get("level_at", 0)}
    v = levels.pop(plan_id, None) or {}
    s.update(active=plan_id, level=v.get("level", 1), level_by=v.get("level_by", ""),
             level_at=v.get("level_at", 0), levels=levels)
    return s


def set_level_of(state, plan_id, n, by="", now=None):
    """Set a plan's level whether or not it's the active one."""
    if plan_id == state.get("active"):
        return set_level(state, n, by, now)
    s = dict(state)
    levels = dict(s.get("levels") or {})
    levels[plan_id] = {"level": _int(n, 1, 3, 1), "level_by": by, "level_at": now or time.time()}
    s["levels"] = levels
    return s


def save_state(state, path=None):
    p = Path(path or STATE)
    _private_dir(p.parent)
    _write_private(p, json.dumps(state, indent=1))


def active(plans, state):
    """The active plan, or None. With exactly one plan and none chosen, that one."""
    for p in plans:
        if p["_id"] == state.get("active"):
            return p
    return plans[0] if len(plans) == 1 and not state.get("active") else None


def set_level(state, n, by="", now=None):
    n = _int(n, 1, 3, 1)
    s = dict(state, level=n, level_by=by, level_at=now or time.time())
    if n == 1:
        s["checks"] = {}              # back to normal: the incident checklists start fresh next time
    return s


def set_status(state, n, now=None):
    return dict(state, status=_int(n, 1, 3, 1), status_at=now or time.time())


# ------------------------------------------------------------ reading a plan

def level(plan, n):
    return plan["levels"][_int(n, 1, 3, 1) - 1]


def level_label(plan, n):
    """'MARSEC 2' / 'Alert' -- with the number when the name doesn't carry it."""
    lv = level(plan, n)
    return lv["name"] if str(lv["n"]) in lv["name"] else f"{lv['name']} ({lv['n']})"


def display_name(plan, n):
    """The level with the plan's title: 'Family MARSEC 2', 'Activation: Alert'."""
    name, title = level(plan, n)["name"], plan["scale"]["title"]
    if not title or title.lower() in name.lower():
        return name
    last = title.split()[-1]
    if name.lower().startswith(last.lower()):          # 'Family MARSEC' + 'MARSEC 2'
        return title + name[len(last):]
    return f"{title}: {name}"


def suggest_emcon(plan, level_n, status_n):
    """The EMCON the plan suggests for this station: the tighter of the
    plan level's and this station's own status's."""
    return max(level(plan, level_n)["emcon"], level(plan, status_n)["my_emcon"])


def suggestion(plan, state, current_emcon, old_state=None):
    """(emcon, why) to offer after a level/status change, or None.
    Raising is suggested whenever the plan wants more than you have;
    lowering only when the change itself was a step down."""
    want = suggest_emcon(plan, state["level"], state["status"])
    if want == current_emcon:
        return None
    if want < current_emcon:
        if not old_state:
            return None
        before = suggest_emcon(plan, old_state["level"], old_state["status"])
        if want >= before:
            return None
    parts = [level_label(plan, state["level"])]
    if state["status"] > 1:
        parts.append(f"your status {level_label(plan, state['status'])}")
    return want, " + ".join(parts)


def rally(plan, rid):
    return next((r for r in plan["rally"] if r["id"] == rid), None)


def banner(plan, state):
    """What the level banner shows: {show, color, title, sub} -- or show False."""
    if not plan:
        return {"show": False}
    lv = level(plan, state["level"])
    mine = state["status"]
    show = state["level"] > 1 or mine > 1 or plan.get("show_level_1") or state.get("drill")
    title = f"{display_name(plan, state['level'])} · {lv['meaning']}"
    color = lv["color"]
    sub = []
    if mine > 1:
        ms = level(plan, mine)
        sub.append(f"You: {ms['name']}")
        if mine > state["level"]:
            color = ms["color"]
    if state.get("drill"):
        title = "DRILL · " + title
    return {"show": bool(show), "color": color, "title": title, "sub": " · ".join(sub)}


def level_text(plan, n, short=False):
    """The message for a level, as (heading, text) lines.
    short: only what a person needs in the moment -- what's happening, where
    to go, what to bring, check-ins, EMCON. The rest is behind More."""
    lv = level(plan, n)
    if short:
        out = [(h, lv[k]) for k, h in (("what", "What's happening"), ("where", "Where to go")) if lv[k]]
        if lv["rally"] and not lv["where"]:
            r = rally(plan, lv["rally"])
            if r:
                out.append(("Where to go", r["name"]))
        if lv["bring"]:
            out.append(("Bring", ", ".join(lv["bring"])))
        if lv["checkins"]:
            out.append(("Check-ins", lv["checkins"]))
        out.append(("EMCON", f"{lv['emcon']} · {plan['emcon_names'][lv['emcon'] - 1]} suggested"))
        return out
    out = []
    if lv.get("triggers"):
        out.append(("Set off by", lv["triggers"]))
    for key, head in (("what", "What's happening"), ("where", "Where to go"), ("comms", "Comms"),
                      ("checkins", "Check-ins")):
        if lv[key]:
            out.append((head, lv[key]))
    if lv["rally"]:
        r = rally(plan, lv["rally"])
        if r:
            out.append(("Rally point", r["name"] + (f" -- {r['details']}" if r["details"] else "")))
    if lv["bring"]:
        out.append(("Bring", ", ".join(lv["bring"])))
    if lv.get("family"):
        out.append(("Family does", " · ".join(lv["family"])))
    if lv.get("operator"):
        out.append(("Operators do", " · ".join(lv["operator"])))
    if lv["measures"]:
        out.append(("Do", " · ".join(lv["measures"])))
    if n > 1 and plan.get("pace"):
        out.append(("PACE", " → ".join(f"{s['level']}: {s['title']}" for s in plan["pace"])))
    if n == 1 and plan.get("lowering"):
        out.append(("Lowering", plan["lowering"]))
    out.append(("EMCON", f"{lv['emcon']} · {plan['emcon_names'][lv['emcon'] - 1]} suggested"))
    return out


def as_comm_plan(plan):
    """The plan's own nets as a comm plan, for the net reminders."""
    return {"name": plan["name"], "enabled": True, "nets": plan["nets"], "remind_min": plan["remind_min"],
            "monitor_tail_min": 0, "templates": [], "_fsp": True}


def summary(plan):
    nets = len(plan["nets"])
    return (f"v{plan['version']} · {PRESETS.get(plan['scale']['preset'], {'label': 'Custom'})['label']} levels"
            f" · {len(plan['rally'])} rally point{'s' if len(plan['rally']) != 1 else ''}"
            f" · {nets} net{'s' if nets != 1 else ''}")


def template(preset="marsec", name="Family Security Plan", author=""):
    """A starting file: the preset's names, nothing private."""
    base = PRESETS.get(preset, PRESETS["marsec"])
    levels = [{"n": i + 1, "name": lv["name"], "color": lv["color"], "meaning": lv["meaning"],
               "emcon": i + 1, "my_emcon": i + 1, "what": "", "where": "", "bring": [], "checkins": ""}
              for i, lv in enumerate(base["levels"])]
    return validate({"format": FORMAT, "name": name, "author": author, "version": 1,
                     "scale": {"preset": preset if preset in PRESETS else "custom", "title": base["title"]},
                     "levels": levels, "rally": [{"id": "rally1", "name": "Home"}]})
