"""
Notices between stations: a level change, a station's own status ("hot
zone"), and the replies to them. They travel as ordinary HF messages
(category "notice"), direct or via home, in plain text anyone can read
(97.113) -- signed, not hidden:

    DRILL: Family MARSEC 2 (Heightened) -- set by AG7JC-2. Storm coming in.
    OFFGRID-NOTICE 1
    {"v":1,"kind":"level","from":"AG7JC-2","seq":4,"t":1795290000,...}
    OFFGRID-SIG 3q2+7w...

Nothing a notice says happens by itself: the other end confirms (Accept /
Hold / Seen), and that answer goes back as a signed reply. Places never go
in a notice -- only level numbers and names, and a grid square if you choose.

Each station numbers its notices (seq); one that's not newer than the last
seen from that station is a replay and is set aside.
"""

import json
import re
import time
from pathlib import Path

import fsp
import keys

MARK = "OFFGRID-NOTICE 1"
SIG = "OFFGRID-SIG"
STORE = fsp.DIR.parent / "notices" / "notices.json"
KINDS = ("level", "status", "checkin", "home", "reply")
ANSWERS = ("accepted", "holding", "seen")
KEEP = 300
_CALL = re.compile(r"^[A-Z0-9]{3,10}(-[0-9]{1,2})?$")
_GRID = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$", re.I)


class Bad(Exception):
    pass


# ------------------------------------------------------------ store (private)

def load(path=None):
    try:
        s = json.loads(Path(path or STORE).read_text())
    except (OSError, ValueError):
        s = {}
    return {"seq": int(s.get("seq") or 0), "seen": dict(s.get("seen") or {}), "items": list(s.get("items") or [])}


def save(store, path=None):
    store["items"] = store["items"][-KEEP:]
    p = Path(path or STORE)
    fsp._private_dir(p.parent)
    fsp._write_private(p, json.dumps(store, indent=1))


# ------------------------------------------------------------ text

def _tag(n):
    return "DRILL" if n.get("drill") else "REAL"


def level_words(plan, n):
    if not plan:
        return f"level {n}"
    lv = fsp.level(plan, n)
    return f"{fsp.display_name(plan, n)} ({lv['meaning']})"


def sentence(n, plan=None):
    """The plain first line: what a person listening (or HF Desk) reads."""
    k, who = n["kind"], n["from"]
    note = f" {n['note']}" if n.get("note") else ""
    if k == "level":
        how = "set by" if n.get("role") in keys.SIGNERS else "proposed by"
        return f"{_tag(n)}: {level_words(plan, n['level'])} -- {how} {who}.{note}"
    if k == "status":
        if n["status"] == 1:
            s = f"{_tag(n)}: {who} all clear -- {level_words(plan, 1)}."
        else:
            s = f"{_tag(n)}: {who} is at {level_words(plan, n['status'])}."
        if n.get("grid"):
            s += f" At {n['grid']}."
        rec = n.get("recommend")
        if rec == "hold":
            s += " Recommends: hold your level."
        elif isinstance(rec, int):
            s += f" Recommends {level_words(plan, rec)}."
        return s + note
    if k == "checkin":
        s = f"{_tag(n)}: {who} checked in"
        s += " -- NEEDS HELP." if n.get("help") else " · OK."
        if n.get("status", 1) > 1:
            s += f" Status {level_words(plan, n['status'])}."
        if n.get("grid"):
            s += f" At {n['grid']}."
        return s + note
    if k == "home":
        if n.get("acting"):
            return (f"{_tag(n)}: {who} is answering as {n['home']} -- home is off the air. "
                    f"Calls to {n['home']} reach {who}; mail for home waits until it's back.{note}")
        return f"{_tag(n)}: {who} handed {n['home']} back -- home answers again.{note}"
    about = n.get("about") or f"notice {n.get('ref', '')}"
    return f"{who} {n['answer']}: {about}.{note}"


# ------------------------------------------------------------ build / parse

def _clean(n):
    out = {"v": 1, "kind": n["kind"], "from": n["from"].upper(), "seq": int(n["seq"]), "t": int(n["t"]),
           "plan": str(n.get("plan") or "")[:80], "pv": int(n.get("pv") or 0), "drill": bool(n.get("drill"))}
    if n.get("role") in keys.ROLES:
        out["role"] = n["role"]
    if n.get("note"):
        out["note"] = " ".join(str(n["note"]).split())[:200]
    k = n["kind"]
    if k == "level":
        out["level"] = _n13(n.get("level"))
    elif k == "status":
        out["status"] = _n13(n.get("status"))
        rec = n.get("recommend")
        if rec == "hold":
            out["recommend"] = "hold"
        elif rec not in (None, "", 0):
            out["recommend"] = _n13(rec)
        if n.get("grid"):
            g = str(n["grid"]).strip()
            if not _GRID.match(g):
                raise Bad(f"not a grid square: {g}")
            out["grid"] = g[:2].upper() + g[2:4] + g[4:].lower()
    elif k == "checkin":
        out["status"] = _n13(n.get("status") or 1)
        if n.get("help"):
            out["help"] = True
        if n.get("grid"):
            g = str(n["grid"]).strip()
            if not _GRID.match(g):
                raise Bad(f"not a grid square: {g}")
            out["grid"] = g[:2].upper() + g[2:4] + g[4:].lower()
    elif k == "home":
        h = str(n.get("home") or "").strip().upper()
        if not _CALL.match(h):
            raise Bad(f"not a callsign: {h!r}")
        out["home"] = h
        out["acting"] = bool(n.get("acting"))
    elif k == "reply":
        if n.get("answer") not in ANSWERS:
            raise Bad(f"unknown answer {n.get('answer')!r}")
        out["answer"] = n["answer"]
        out["ref"] = str(n.get("ref") or "")[:40]
        if n.get("about"):
            out["about"] = " ".join(str(n["about"]).split())[:80]
    else:
        raise Bad(f"unknown notice kind {k!r}")
    return out


def _n13(v):
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise Bad("level must be 1, 2 or 3")
    if v not in (1, 2, 3):
        raise Bad("level must be 1, 2 or 3")
    return v


def build(kind, my_call, store, plan=None, drill=False, role=None, now=None, d=None, **fields):
    """(body, notice): the signed HF body and the notice (store['seq'] +1;
    save the store after queueing)."""
    store["seq"] += 1
    n = _clean(dict(fields, kind=kind, **{"from": my_call}, seq=store["seq"], t=now or time.time(),
                    plan=(plan or {}).get("name", ""), pv=(plan or {}).get("version", 0), drill=drill, role=role))
    sig = keys.sign_detached("notice", n, d=d)
    body = f"{sentence(n, plan)}\n{MARK}\n{json.dumps(n, separators=(',', ':'), ensure_ascii=False)}\n{SIG} {sig}"
    return body, n


def parse(body):
    """(notice, sig) from a message body, or None. Tolerant of home
    re-wrapping lines."""
    body = body or ""
    i = body.find(MARK)
    if i < 0:
        return None
    rest = body[i + len(MARK):]
    j = rest.find("{")
    if j < 0:
        return None
    try:
        obj, end = json.JSONDecoder().raw_decode(rest[j:])
        n = _clean(obj)
    except (ValueError, KeyError, TypeError, Bad):
        return None
    if n != obj:                      # anything extra or out of shape: the signature covers exactly this
        return None
    m = re.search(SIG + r"\s+([A-Za-z0-9+/=]{80,100})", rest[j + end:])
    return n, (m.group(1) if m else "")


def first_line(body):
    i = (body or "").find(MARK)
    return body[:i].strip() if i > 0 else body


# ------------------------------------------------------------ trust

def verify(n, sig, my_pub="", d=None):
    """verified (master/alternate) | station | unknown | changed | bad | unsigned"""
    if not sig:
        return "unsigned"
    t = keys.trusted(d).get(n["from"])
    if not t:
        return "unknown"
    if not keys.verify_detached(t["pub"], "notice", n, sig):
        return "changed"           # signed, but not by the key we have for that call (or altered)
    return "verified" if t["role"] in keys.SIGNERS else "station"


TRUST_TEXT = {"verified": "Verified (master/alternate key)", "station": "Verified station key",
              "unknown": "UNVERIFIED: this station doesn't know that key",
              "changed": "UNVERIFIED: not signed by the key you trust for that station, or changed on the way",
              "unsigned": "UNVERIFIED: not signed"}


def trusted_enough(state):
    return state in ("verified", "station")


# ------------------------------------------------------------ receiving

def note(store, n, sig, file="", relayed_by="", my_pub="", d=None, now=None):
    """Record an incoming notice. Returns the stored item, or None when it's
    already known. A replay (seq not newer) is kept but marked 'old'."""
    nid = f"{n['from']}#{n['seq']}"
    if any(it["id"] == nid and it["dir"] == "in" for it in store["items"]):
        return None
    last = int(store["seen"].get(n["from"], 0))
    state = verify(n, sig, my_pub, d)
    it = {"id": nid, "dir": "in", "n": n, "trust": state, "at": now or time.time(), "file": file,
          "via": relayed_by, "answer": None}
    if n["seq"] <= last:
        it["answer"] = "old"
    elif trusted_enough(state):
        store["seen"][n["from"]] = n["seq"]
    if it["answer"] is None and (n["kind"] == "home" or (n["kind"] == "checkin" and not n.get("help"))):
        it["answer"] = "-"                 # an OK check-in or a home notice needs no answer
    if n["kind"] == "reply":
        it["answer"] = "-"
        for out in store["items"]:
            if out["dir"] == "out" and out["id"] == n.get("ref") and trusted_enough(state):
                out.setdefault("answers", {})[n["from"]] = n["answer"]
    store["items"].append(it)
    return it


def sent(store, n, to, now=None):
    store["items"].append({"id": f"{n['from']}#{n['seq']}", "dir": "out", "n": n, "to": list(to),
                           "at": now or time.time(), "answers": {}})


def answer(store, item_id, ans):
    for it in store["items"]:
        if it["dir"] == "in" and it["id"] == item_id:
            it["answer"] = ans
            it["answered_at"] = time.time()


def pending(store):
    """Incoming level/status notices nobody here has answered yet (newest first)."""
    return [it for it in reversed(store["items"])
            if it["dir"] == "in" and it["answer"] is None and it["n"]["kind"] in ("level", "status", "checkin")]


def standing_in(store, max_age=7 * 86400, now=None, with_time=False):
    """{HOME: (CALL, trust, drill)}: who last said it is answering as home,
    unless it handed back since (latest "home" notice per home callsign).
    with_time: (CALL, trust, drill, t) -- for standin.home_state, which decides
    whether the claim still holds."""
    now = now or time.time()
    last = {}
    for it in store["items"]:
        n = it["n"]
        if it["dir"] != "in" or n["kind"] != "home" or it["answer"] == "old":
            continue
        if now - n["t"] > max_age:
            continue
        h = n["home"]
        if h not in last or n["t"] >= last[h][0]:
            last[h] = (n["t"], n["acting"], n["from"], it["trust"], n["drill"])
    if with_time:
        return {h: (c, tr, dr, t) for h, (t, a, c, tr, dr) in last.items() if a}
    return {h: (c, tr, dr) for h, (_t, a, c, tr, dr) in last.items() if a}


def station_status(store, max_age=7 * 86400, now=None):
    """{CALL: (status, trust, drill)} from each station's latest status notice
    (kept until its all clear, or a week)."""
    now = now or time.time()
    out = {}
    for it in store["items"]:
        n = it["n"]
        if it["dir"] != "in" or n["kind"] not in ("status", "checkin") or it["answer"] == "old":
            continue
        if now - n["t"] > max_age:
            continue
        out[n["from"]] = (n["status"], it["trust"], n["drill"])
    return {c: v for c, v in out.items() if v[0] > 1}


def last_checkins(store):
    """{CALL: (time, help, trust)} -- each station's latest check-in heard here."""
    out = {}
    for it in store["items"]:
        n = it["n"]
        if it["dir"] == "in" and n["kind"] == "checkin" and it["answer"] != "old":
            if n["from"] not in out or n["t"] >= out[n["from"]][0]:
                out[n["from"]] = (n["t"], bool(n.get("help")), it["trust"])
    return out


def plan_behind(n, current_version, plan_name=""):
    """True when a station's notice says it's using an older version of the
    plan (every notice carries plan + pv). False when current, None when it
    can't tell (another plan, or no version)."""
    if not n.get("pv") or (plan_name and n.get("plan") and n["plan"] != plan_name):
        return None
    return int(n["pv"]) < int(current_version)


def plan_versions(store, plan_name=""):
    """{CALL: version} -- the plan version each station's latest notice carried."""
    out = {}
    for it in sorted(store["items"], key=lambda it: it["n"]["t"]):
        n = it["n"]
        if it["dir"] == "in" and n.get("pv") and (not plan_name or n.get("plan") in ("", plan_name)):
            out[n["from"]] = n["pv"]
    return out


def report(store, item_id, plan=None):
    """How a notice this station sent was answered: {sent, to, rows:[{call,
    answer, after_s}], missing:[calls], done, drill, what}. For drills."""
    out = next((it for it in store["items"] if it["dir"] == "out" and it["id"] == item_id), None)
    if not out:
        return None
    sent = out["n"]["t"]
    rows, seen = [], set()
    for it in store["items"]:
        n = it["n"]
        if it["dir"] == "in" and n["kind"] == "reply" and n.get("ref") == item_id and n["from"] not in seen \
                and trusted_enough(it["trust"]):
            seen.add(n["from"])
            rows.append({"call": n["from"], "answer": n["answer"], "after_s": max(0, int(n["t"] - sent))})
    missing = [c for c in out.get("to") or [] if c not in seen]
    return {"sent": sent, "to": list(out.get("to") or []), "rows": sorted(rows, key=lambda r: r["after_s"]),
            "missing": missing, "done": not missing, "drill": out["n"].get("drill", False),
            "what": sentence(out["n"], plan)}


def report_text(r):
    """The drill report as plain lines (for the log, a message, or print)."""
    if not r:
        return ""
    lines = [("DRILL " if r["drill"] else "") + "report: " + r["what"]]
    for row in r["rows"]:
        m, s = divmod(row["after_s"], 60)
        lines.append(f"  {row['call']}: {row['answer']} after {m} min {s:02d} s")
    for c in r["missing"]:
        lines.append(f"  {c}: no answer yet")
    return "\n".join(lines)


def age_text(t, now=None):
    s = max(0, int((now or time.time()) - t))
    return "just now" if s < 90 else f"{s // 60} min ago" if s < 5400 else \
        f"{s // 3600} h ago" if s < 172800 else f"{s // 86400} days ago"
