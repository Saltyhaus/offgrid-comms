"""
Sharing comm plans and PACE between stations: over HF (relayed by home),
or as a file.

On the air it's an ordinary HF report to another station, relayed by
home, with a plain first line and the plan as plain JSON -- readable by
anyone listening (no codes, no compression):

    type: report
    callsign: AG7JC-3
    category: plan
    to: AG7JC-4

    Comm plan "Regional Net (North America)" v2 -- 3 nets. Open it in OffGrid: Plans.
    OFFGRID-PLAN 1
    {"format":"offgrid-comm-plan/1","name":"Regional Net (North America)",...}

Nothing received ever applies by itself: it waits under Received in the
Plans window with Look / Use / Ignore. "Use" on a plan you already have
(same name) replaces it and keeps it on or off as it was.
"""

import json
import os
import re
import time
from pathlib import Path

import comm_plans as cp

PLAN_MARK = "OFFGRID-PLAN 1"
PACE_MARK = "OFFGRID-PACE 1"
RECEIVED = cp.DIR / "received"


# ------------------------------------------------------------ building

def _compact(obj):
    return json.dumps(obj, separators=(",", ":"))          # plain ASCII on the air


def plan_data(plan):
    """What goes out: the plan as saved, switched off, no local fields."""
    p = cp.validate(plan)
    p["enabled"] = False
    return p


def plan_text(plan):
    """Marker line + JSON: the end of the HF body."""
    return f"{PLAN_MARK}\n{_compact(plan_data(plan))}"


def pace_text(steps, owner=""):
    return f"{PACE_MARK}\n{_compact({'owner': owner, 'steps': [cp.clean_step(s) for s in steps]})}"


def plan_summary(p):
    n = len(p.get("nets") or [])
    return f'Comm plan "{p["name"]}" v{p.get("version", 1)} -- {n} net{"s" if n != 1 else ""}'


def pace_summary(d):
    steps = d.get("steps") or []
    who = f" from {d['owner']}" if d.get("owner") else ""
    return f"PACE list{who} -- {len(steps)} step{'s' if len(steps) != 1 else ''}"


def share_body(kind, data, owner=""):
    """The HF message body: a plain sentence, then the marker and the JSON."""
    if kind == "plan":
        p = plan_data(data)
        return f"{plan_summary(p)}. Open it in OffGrid: Plans.\n{plan_text(p)}"
    d = {"owner": owner, "steps": data}
    return f"{pace_summary(d)}. Open it in OffGrid: Plans.\n{pace_text(data, owner)}"


# ------------------------------------------------------------ reading

def detect(text):
    """('plan', dict) / ('pace', dict) from a message body or a plan
    file's JSON. None if it's none of those.
    Tolerant of home re-wrapping lines: finds the marker, then the JSON."""
    text = (text or "").strip()
    for kind, mark in (("plan", PLAN_MARK), ("pace", PACE_MARK)):
        i = text.find(mark)
        if i < 0:
            continue
        rest = text[i + len(mark):]
        j = min([k for k in (rest.find("{"), rest.find("[")) if k >= 0], default=-1)
        if j < 0:
            return None
        try:
            obj, _end = json.JSONDecoder().raw_decode(rest[j:])
        except ValueError:
            return None
        return _checked(kind, obj)
    if text.startswith("{"):                       # a bare plan file pasted in
        try:
            obj = json.loads(text)
        except ValueError:
            return None
        if isinstance(obj, dict) and "steps" in obj and "nets" not in obj:
            return _checked("pace", obj)
        return _checked("plan", obj)
    return None


def _checked(kind, obj):
    try:
        if kind == "plan":
            p = cp.validate(obj)
            p["enabled"] = False
            return "plan", p
        steps = obj.get("steps") if isinstance(obj, dict) else obj
        if not isinstance(steps, list) or not steps:
            return None
        clean = [cp.clean_step(s) for s in steps if isinstance(s, dict)]
        return ("pace", {"owner": str(obj.get("owner", "")) if isinstance(obj, dict) else "", "steps": clean}) \
            if clean else None
    except (ValueError, TypeError, AttributeError):
        return None


# ------------------------------------------------------------ received

def _rid(source):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", source)[:80] or "item"


def note_received(kind, data, sender, source, d=None, now=None):
    """Keep something received until you Use or Ignore it. source is the
    message file name, so the same message isn't added
    twice. Returns the item, or None if it was already noted."""
    d = Path(d or RECEIVED)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{_rid(source)}.json"
    if p.exists():
        return None
    item = {"id": p.stem, "kind": kind, "from": sender or "", "time": now or time.time(), "data": data,
            "status": "new"}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(item, indent=1))
    os.replace(tmp, p)
    return item


def received(d=None, include_done=False):
    d = Path(d or RECEIVED)
    out = []
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            it = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if include_done or it.get("status") == "new":
            out.append(it)
    return sorted(out, key=lambda it: it.get("time") or 0, reverse=True)


def mark(item_id, status, d=None):
    p = Path(d or RECEIVED) / f"{_rid(item_id)}.json"
    try:
        it = json.loads(p.read_text())
    except (OSError, ValueError):
        return
    it["status"] = status
    p.write_text(json.dumps(it, indent=1))


def compare(plan, plans):
    """How a received plan stands against yours: ('new'|'newer'|'same'|'older', yours or None)."""
    mine = next((p for p in plans if p["name"].lower() == plan["name"].lower()), None)
    if not mine:
        return "new", None
    a, b = int(plan.get("version", 1)), int(mine.get("version", 1))
    if a > b:
        return "newer", mine
    if a < b:
        return "older", mine
    same = {k: v for k, v in plan.items() if k not in ("enabled", "_file")} == \
           {k: v for k, v in mine.items() if k not in ("enabled", "_file")}
    return ("same" if same else "newer"), mine     # same number, different content: treat it as an update


def use_plan(plan, plans_dir=None):
    """Save a received plan: replaces yours of the same name (kept on/off as
    it was), otherwise added switched off."""
    plans = cp.load_all(plans_dir)
    _how, mine = compare(plan, plans)
    p = dict(plan)
    p.pop("_file", None)
    if mine:
        p["_file"] = mine["_file"]
        p["enabled"] = mine.get("enabled", False)
    else:
        p["enabled"] = False
    return cp.save(p, plans_dir)
