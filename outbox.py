"""
The outbox: what's waiting to go out, and changing your mind about it.

Each queued message is a file in <outgoing>/<PEER>/ -- the station the
connector will call to hand it over. How it travels follows from that and
its headers:

    peer = the 'to' station, 'route: direct'   -> direct
    peer = a relay station,  'relay: <call>'   -> via that relay
    peer = home, with a 'to' station           -> via home
    peer = home, no 'to'                       -> to home

Changing the route moves the file to another peer's folder under the SAME
name and rewrites its headers, so the message list keeps tracking it.
Deleting removes it and its copy in the message list. A message the
connector is handing over at that moment may still arrive -- say so first.
"""

import os
import time
from pathlib import Path

import hf_mail

ROUTES = ("direct", "home", "relay")


def _head(text):
    head, _sep, body = text.partition("\n\n")
    h = {}
    for line in head.splitlines():
        k, sep, v = line.partition(":")
        if sep:
            h[k.strip().lower()] = v.strip()
    return h, body


def summary(body, category=""):
    """One line for a list: notices, plans and files by their first line."""
    body = (body or "").strip()
    for mark in ("OFFGRID-NOTICE 1", "OFFGRID-FILE 1", "OFFGRID-PLAN 1", "OFFGRID-PACE 1"):
        i = body.find(mark)
        if i > 0:
            body = body[:i].strip()
            break
    first = body.splitlines()[0] if body else ""
    return (first[:90] + "…") if len(first) > 90 else first or f"({category or 'empty'})"


def route_of(h, peer, home):
    to = (h.get("to") or "").upper()
    peer = peer.upper()
    if (h.get("route") or "").lower() == "direct" and to == peer:
        return "direct", "direct"
    if h.get("relay") and peer == h["relay"].upper():
        return "relay", f"via {peer} (relay)"
    if to and to != peer:
        return "home", f"via {peer}"
    return "home", f"to {peer}" if not to else f"via {peer}"


def items(outgoing_dir, peers, home, now=None):
    """Everything waiting, oldest first."""
    now = now or time.time()
    out = []
    for peer, paths in hf_mail.queued(outgoing_dir, peers).items():
        for p in paths:
            try:
                text = Path(p).read_text(errors="replace")
                age = now - Path(p).stat().st_mtime
            except OSError:
                continue
            h, body = _head(text)
            kind, how = route_of(h, peer, home)
            if (h.get("type") or "").lower() == "held":
                continue                       # the 'held' flag (enc_hold): a note, not a message
            out.append({"enc_only": (h.get("encrypt") or "").lower() == "only",
                        "path": str(p), "name": Path(p).name, "peer": peer.upper(),
                        "to": (h.get("to") or "").upper(), "category": h.get("category", ""),
                        "type": h.get("type", "report"), "route": kind, "how": how, "age": age,
                        "summary": summary(body, h.get("category", ""))})
    return sorted(out, key=lambda x: -x["age"])


def held_items(mc, home, now=None):
    """Messages waiting for an encrypted link (enc_hold), oldest first -- shown apart from the outbox."""
    import enc_hold
    now = now or time.time()
    out = []
    for peer, paths in enc_hold.held(mc).items():
        for p in paths:
            try:
                text = Path(p).read_text(errors="replace")
                age = now - Path(p).stat().st_mtime
            except OSError:
                continue
            h, body = _head(text)
            kind, how = route_of(h, peer, home)
            out.append({"enc_only": True, "held": True, "path": str(p), "name": Path(p).name,
                        "peer": peer.upper(), "to": (h.get("to") or "").upper(), "category": h.get("category", ""),
                        "type": h.get("type", "report"), "route": kind, "how": how, "age": age,
                        "summary": summary(body, h.get("category", ""))})
    return sorted(out, key=lambda x: -x["age"])


def choices(item, mycall, home, relay_station, direct_ok=True):
    """The other ways this message could go: [(route, label, peer)]."""
    to, me, home = item["to"], (mycall or "").upper(), home.upper()
    out = []
    if not to or item["type"] in ("email", "sms", "contact") or item["category"] in ("email", "sms"):
        return out                     # mail for home itself only goes to home
    if direct_ok and item["route"] != "direct":
        out.append(("direct", f"Direct to {to}", to))
    if not (item["route"] == "home" and item["peer"] == home):
        out.append(("home", f"Via {home}", home))
    r = (relay_station or "").upper()
    if r and r not in (me, to) and not (item["route"] == "relay" and item["peer"] == r):
        out.append(("relay", f"Via {r} (relay)", r))
    return out


def rewrite(text, route, relay=None):
    """The message's headers for a new route (body untouched)."""
    head, sep, body = text.partition("\n\n")
    keep = [l for l in head.splitlines() if l.partition(":")[0].strip().lower() not in ("route", "relay")]
    if route == "direct":
        keep.append("route: direct")
    elif route == "relay":
        keep.append(f"relay: {hf_mail.normalize_callsign(relay)}")
    return "\n".join(keep) + (sep or "\n\n") + body


def move(item, route, peer, outgoing_dir, sent_dir):
    """Send a queued message another way: same name, new folder, new headers.
    Returns the new path."""
    src = Path(item["path"])
    text = src.read_text(errors="replace")
    new = rewrite(text, route, relay=peer if route == "relay" else None)
    d = Path(outgoing_dir).expanduser() / hf_mail.normalize_callsign(peer)
    d.mkdir(parents=True, exist_ok=True)
    dst = d / src.name
    if dst.exists() and dst != src:
        raise FileExistsError(f"{dst} is already there")
    tmp = d / f".{src.name}.tmp"
    tmp.write_text(new)
    os.replace(tmp, dst)
    if dst != src:
        src.unlink()
    sent = Path(sent_dir).expanduser() / src.name
    if sent.exists():
        hf_mail.save_sent_copy(sent_dir, dst, new)
    return dst


def delete(item, sent_dir):
    """Take a message out of the outbox, and out of the message list."""
    for p in (Path(item["path"]), Path(sent_dir).expanduser() / item["name"]):
        try:
            p.unlink()
        except FileNotFoundError:
            pass
