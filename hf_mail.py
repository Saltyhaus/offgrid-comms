"""
OffGrid Comms - HF mail files for mercury-connector.

Messages use the same plain header + body format as the hamshack's
hf_sync_service.py (both ends read and write it):

    type: report
    callsign: AG7JC-3
    category: status
    to: AG7JC-2            (optional: home relays it to that station)
    lat: 32.71570          (optional; 5 decimals, about a metre)
    lon: -117.16110        (optional)
    acc: 4                 (optional: the GPS's own estimate, in metres)
    aprs: no               (with a position: may home put it on APRS? the station's own say)

    All well, heading to camp 2.

A body of exactly "WX <lat> <lon>" or "WXM <lat> <lon>" gets a land or
marine forecast sent back by home.

Outgoing files go in <outgoing>/<PEER>/, written under a hidden temp
name and renamed into place so the connector never reads a half-written
file. Anything in there gets transmitted the next time the connector
reaches that station.
"""

import json
import os
import re
import shutil
import socket
import time
from datetime import datetime
from pathlib import Path

CALLSIGN_RE = re.compile(r"^[A-Z0-9]{3,10}(-[0-9]{1,2})?$")


def normalize_callsign(call):
    c = (call or "").strip().upper()
    if not CALLSIGN_RE.match(c):
        raise ValueError(f"invalid callsign {call!r}")
    return c


def build_message(sender, body, category="status", to=None, lat=None, lon=None, direct=False, relay=None, acc=None,
                  extra=None, aprs_ok=None):
    """direct: sent straight to the 'to' station over the air, not via
    home (a 'route: direct' header says so, for both ends' message lists).
    relay: handed to that field station to pass on (relay.py)."""
    lines = ["type: report", f"callsign: {normalize_callsign(sender)}"]
    if category:
        lines.append(f"category: {category}")
    if to:
        lines.append(f"to: {normalize_callsign(to)}")
    if direct and to:
        lines.append("route: direct")
    if relay and to and not direct:
        lines.append(f"relay: {normalize_callsign(relay)}")
    if lat is not None and lon is not None:
        lines.append(f"lat: {lat:.5f}")
        lines.append(f"lon: {lon:.5f}")
        if acc is not None:
            lines.append(f"acc: {max(1, round(acc))}")
        if aprs_ok is not None:            # whether home may put this position on APRS (the station decides)
            lines.append(f"aprs: {'yes' if aprs_ok else 'no'}")
    for k, v in (extra or {}).items():            # more header lines (a shared marker's mark-*: lines)
        k = re.sub(r"[^a-z0-9-]", "", str(k).lower())
        v = " ".join(str(v).split())
        if k and v:
            lines.append(f"{k}: {v}")
    body = " ".join(body.split()) if "\n" not in body else body.strip()
    return "\n".join(lines) + "\n\n" + body + "\n"


def aprs_ok(cfg):
    """This station's say on whether home may put its HF positions on APRS (Systems › GPS). Off unless set."""
    return bool((cfg.get("gps") or {}).get("aprs_ok"))


def all_peers(mc):
    """Every station the connector may call: home first (it gets mail put
    in the outbox root), then the field stations and any station you've
    sent to directly. Never this station itself."""
    me = (mc.get("mycall") or "").upper()
    out = []
    for c in list(mc.get("peers") or []) + list(mc.get("field_stations") or []) \
            + list(mc.get("direct_peers") or []):
        c = str(c).strip().upper()
        if c and c != me and c not in out:
            out.append(c)
    return out


def without_direct(content):
    """The same message, sent via home instead (drops 'route: direct')."""
    head, sep, body = content.partition("\n\n")
    return "\n".join(l for l in head.splitlines() if l.strip().lower() != "route: direct") + sep + body


def via_relay(content, relay):
    """The same message, handed to a relay station instead (drops 'route'
    and any earlier 'relay' header, adds 'relay: <station>')."""
    head, sep, body = content.partition("\n\n")
    keep = [l for l in head.splitlines() if l.partition(":")[0].strip().lower() not in ("route", "relay")]
    return "\n".join(keep + [f"relay: {normalize_callsign(relay)}"]) + (sep or "\n\n") + body


def build_poll(sender):
    """Check mail: a tiny file whose only job is to make the connector call
    home, so home sends whatever is waiting for us in that session. Home
    files it quietly (hf_sync: type poll)."""
    return f"type: poll\ncallsign: {normalize_callsign(sender)}\n\ncheck mail\n"


def parse_message(text):
    if "\n\n" not in text:
        return {"body": text.strip()}
    head, body = text.split("\n\n", 1)
    out = {}
    for line in head.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            out[k.strip().lower()] = v.strip()
    out["body"] = body.strip()
    return out


def queue_message(outgoing_dir, peer, content, sent_dir=None, tag=""):
    """Write one message into <outgoing>/<PEER>/. Returns the path. The name
    is also kept clear of <sent_dir>, so a message queued in the same second
    as one already delivered never overwrites that one's saved copy.
    tag: a mark in the name (enc_hold's 'e'), so held files never share a name with outbox ones."""
    d = Path(outgoing_dir).expanduser() / normalize_callsign(peer)
    d.mkdir(parents=True, exist_ok=True)
    sd = Path(sent_dir).expanduser() if sent_dir else None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 0
    while True:
        name = f"msg_{stamp}{'_' + tag if tag else ''}{'_' + str(n) if n else ''}.txt"
        if not (d / name).exists() and not (sd and (sd / name).exists()):
            break
        n += 1
    tmp = d / f".{name}.tmp"
    with open(tmp, "w") as f:
        f.write(content)
    os.replace(tmp, d / name)
    return d / name


def _visible_files(d):
    try:
        return [p for p in Path(d).iterdir() if p.is_file() and not p.name.startswith(".")]
    except OSError:
        return []


def queued(outgoing_dir, peers):
    """{peer: [paths]} of messages waiting to go out. Files in the root
    of the outgoing dir go to the first peer, like the connector does."""
    root = Path(outgoing_dir).expanduser()
    result = {}
    for i, peer in enumerate(peers):
        files = _visible_files(root / peer)
        if i == 0:
            files += _visible_files(root)
        result[peer] = sorted(files)
    return result


def inbox(incoming_dir, limit=30):
    """Newest-first list of received messages as dicts (adds 'file', 'time')."""
    files = _visible_files(Path(incoming_dir).expanduser())
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for p in files[:limit]:
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        msg = parse_message(text)
        msg["file"] = p.name
        msg["time"] = datetime.fromtimestamp(p.stat().st_mtime)
        out.append(msg)
    return out


# -- sent copies, so the panel can show both sides like a chat ------------
#
# The connector deletes outbox files once they're delivered, so a copy of
# each queued message is kept in <sent_dir> under the same name. While the
# outbox still has that name it's "queued"; once it's gone it's "sent", and
# the copy's mtime is bumped to the moment we noticed (≈ delivery time).

def save_sent_copy(sent_dir, outbox_path, content):
    d = Path(sent_dir).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    name = Path(outbox_path).name
    tmp = d / f".{name}.tmp"
    with open(tmp, "w") as f:
        f.write(content)
    os.replace(tmp, d / name)
    return d / name


def delete_sent_copies(sent_dir, names):
    d = Path(sent_dir).expanduser()
    for n in names:
        try:
            (d / n).unlink()
        except OSError:
            pass


def mark_delivered(sent_dir, name):
    p = Path(sent_dir).expanduser() / name
    try:
        os.utime(p, None)
        return True
    except OSError:
        return False


def sent_messages(sent_dir, queued_names, limit=40):
    files = _visible_files(Path(sent_dir).expanduser())
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for p in files[:limit]:
        try:
            msg = parse_message(p.read_text(errors="replace"))
        except OSError:
            continue
        msg["file"] = p.name
        msg["time"] = datetime.fromtimestamp(p.stat().st_mtime)
        msg["direction"] = "out"
        msg["status"] = "queued" if p.name in queued_names else "sent"
        out.append(msg)
    return out


def conversation(incoming_dir, sent_dir, queued_names, limit=40):
    """Received and sent messages together, oldest first (chat order)."""
    rx = [m for m in inbox(incoming_dir, limit)
          if m.get("type") not in ("poll", "held")]   # a poll only makes a call; 'held' is a flag (enc_hold)
    for m in rx:
        m["direction"] = "in"
    both = rx + sent_messages(sent_dir, queued_names, limit)
    both.sort(key=lambda m: m["time"])
    return both[-limit:]


# -- deleting, cancelling, asking again ------------------------------------
#
# Delete never really deletes: files move to a trash folder (Undo puts them
# back exactly where they were), and the trash is emptied after 30 days.

TRASH_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "offgrid-comms" / "trash"


def to_trash(paths, trash_dir=None):
    """Move files into the trash. Returns [(original, in_trash)] for undo."""
    d = Path(trash_dir or TRASH_DIR)
    batch = d / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    moves = []
    for i, p in enumerate(paths):
        p = Path(p).expanduser()
        if not p.exists():
            continue
        batch.mkdir(parents=True, exist_ok=True)
        dest = batch / f"{i}_{p.name}"
        os.replace(p, dest)
        moves.append((p, dest))
    return moves


def restore(moves):
    """Undo to_trash. Never overwrites a file that has come back meanwhile."""
    for orig, dest in moves:
        if dest.exists() and not orig.exists():
            orig.parent.mkdir(parents=True, exist_ok=True)
            os.replace(dest, orig)


def purge_trash(trash_dir=None, days=30, now=None):
    d = Path(trash_dir or TRASH_DIR)
    if not d.is_dir():
        return 0
    cutoff = (now if now is not None else datetime.now().timestamp()) - days * 86400
    n = 0
    for batch in d.iterdir():
        try:
            if batch.stat().st_mtime < cutoff:
                shutil.rmtree(batch) if batch.is_dir() else batch.unlink()
                n += 1
        except OSError:
            pass
    return n


def outbox_path(outgoing_dir, name):
    """Where a queued message's file sits in the outbox (any station's
    folder, or the top), or None if it has gone out."""
    root = Path(outgoing_dir).expanduser()
    for p in [root / name] + [d / name for d in root.iterdir() if d.is_dir()] if root.is_dir() else []:
        if p.is_file():
            return p
    return None


def requeue(outgoing_dir, peer, sent_dir, name):
    """Put a sent message back in the outbox under its own name (its saved
    copy flips back to 'queued'). Same bytes: for an email/text request that
    means the same number and tag, so home repeats its answer instead of
    sending it twice."""
    content = (Path(sent_dir).expanduser() / name).read_text()
    d = Path(outgoing_dir).expanduser() / normalize_callsign(peer)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{name}.tmp"
    tmp.write_text(content)
    os.replace(tmp, d / name)
    return d / name


def age_text(seconds):
    s = max(0, int(seconds))
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600} h"
    return f"{s // 86400} d"


def format_chat_line(msg, home="home"):
    t = msg["time"].strftime("%m-%d %H:%M")
    body = msg.get("body", "")
    if msg.get("direction") == "out":
        dest = msg.get("to") or home
        via = f" via {home}" if msg.get("to") else ""
        if msg.get("status") != "sent":
            mark = "⏳ queued"
        else:
            mark = f"✓ delivered to {home}, relaying" if msg.get("to") else "✓✓ delivered"
        return f"{body}\n{t}  me → {dest}{via}  {mark}"
    sender = msg.get("callsign", "?")
    if msg.get("type") == "reply":
        sender = f"✉ {msg['outside-from']} via HOME" if msg.get("outside-from") else "HOME"
    via = f" via {msg['relayed_by']}" if msg.get("relayed_by") else ""
    return f"{sender}{via}: {body}\n{t}"


def format_inbox_line(msg):
    t = msg["time"].strftime("%m-%d %H:%M")
    sender = msg.get("callsign", "?")
    if msg.get("type") == "reply":
        sender = "HOME"          # replies carry the recipient as callsign
        if msg.get("outside-from"):
            sender = f"✉ {msg['outside-from']} via HOME"
    via = f" via {msg['relayed_by']}" if msg.get("relayed_by") else ""
    body = msg.get("body", "")
    if "OFFGRID-FILE 1" in body:
        import attachments
        body = attachments.summary(body)
    return f"{t}  {sender}{via}: {body}"


def gps_fix(host="127.0.0.1", port=2947, timeout=6.0):
    """(lat, lon) from gpsd, or None. Plain socket, no gps module needed."""
    try:
        s = socket.create_connection((host, port), timeout=2)
    except OSError:
        return None
    try:
        s.sendall(b'?WATCH={"enable":true,"json":true};\n')
        s.settimeout(1.0)
        buf = b""
        end = time.time() + timeout
        while time.time() < end:
            try:
                chunk = s.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("class") == "TPV" and r.get("mode", 0) >= 2 and "lat" in r and "lon" in r:
                    return float(r["lat"]), float(r["lon"])
    finally:
        s.close()
    return None


# connector stderr lines -> panel link state
_LINK_PATTERNS = [
    (re.compile(r"TNC: CONNECTED (\S+) (\S+)"), lambda m: ("connected", f"CONNECTED {m.group(1)} ↔ {m.group(2)}")),
    (re.compile(r"CONNECTING\.\.\. CONNECT \S+ (\S+)"), lambda m: ("calling", f"CALLING {m.group(1)}")),
    (re.compile(r"CONNECTING\.\.\."), lambda m: ("calling", "CALLING")),
    (re.compile(r"TNC: DISCONNECTED"), lambda m: ("idle", "IDLE")),
    (re.compile(r"Call to (\S+) failed, retrying in (\d+) s"), lambda m: ("failed", f"NO ANSWER {m.group(1)} -- retry {m.group(2)} s")),
    (re.compile(r"Session with (\S+) ended"), lambda m: ("idle", "IDLE")),
    (re.compile(r"Connection to TNC failure"), lambda m: ("failed", "LOST MERCURY")),
    # from Mercury's own log: another station calling us
    (re.compile(r"Incoming connection from (\S+) on"), lambda m: ("calling", f"INCOMING CALL from {m.group(1)}")),
    (re.compile(r"Incoming connection cancelled"), lambda m: ("idle", "IDLE -- listening")),
]


# A call that wasn't answered, and the connector waiting to call again. "LINK FAILED" in red read
# as something broken; a missed call or two is routine on HF (and a key search fails one on
# purpose). Amber with the wait counting down until the same station has missed NOANSWER_RED in
# a row, then red. Dec 22.
NOANSWER_RED = 3
_NOANSWER = re.compile(r"NO ANSWER (\S+) -- retry (\d+) s")


def noanswer_from_text(text):
    """(peer, seconds) from the link text of a missed call, else None."""
    m = _NOANSWER.match(text or "")
    return (m.group(1), int(m.group(2))) if m else None


def wait_text(left_s):
    """'2:17' for the time left before the next call."""
    left_s = max(0, int(left_s))
    return f"{left_s // 60}:{left_s % 60:02d}"


def noanswer_words(peer, n, key, left_s):
    """(panel text, sentence, soft) for the n-th missed call in a row to peer.
    key: whose key the next call tries ("home's" / "AG7JC-4's"), when that changed."""
    soft = n < NOANSWER_RED
    wait = wait_text(left_s)
    if key and soft:
        return (f"{peer}: TRYING {key.upper()} KEY · retry {wait}",
                f"Trying {key} key on {peer} · next call in {wait}", True)
    times = f" ×{n}" if n > 1 else ""
    return (f"NO ANSWER {peer}{times} · retry {wait}",
            f"No answer from {peer}{times} · next call in {wait}", soft)


# Mercury hanging up: the connector says the session ended (and the panel goes IDLE) seconds before
# Mercury has finished hanging up on the air. A restart in between cuts its DISCONNECT and its wait for
# the peer's answer short (Dec 22: -2 and -3 restarted 1 s into it). HANGUP_MAX: never wait longer.
HANGUP_MAX = 45
_HANGUP_START = re.compile(r"DISCONNECTING|Teardown starts")
_HANGUP_END = re.compile(r"TNC: DISCONNECTED|\[arq\] Disconnected|Disconnect finalized")


def hangup_from_line(line):
    """'start' while Mercury hangs up, 'end' once it has, else None."""
    if _HANGUP_END.search(line):
        return "end"
    if _HANGUP_START.search(line):
        return "start"
    return None


def link_state_from_line(line):
    for rx, fn in _LINK_PATTERNS:
        m = rx.search(line)
        if m:
            return fn(m)
    return None


# connector / Mercury lines -> live activity for the panel lights
_ACTIVITY_PATTERNS = [
    (re.compile(r"^PTT ON\b"), lambda m: ("ptt", True)),
    (re.compile(r"^PTT OFF\b"), lambda m: ("ptt", False)),
    (re.compile(r"^SN (-?\d+(?:\.\d+)?)"), lambda m: ("snr", float(m.group(1)))),
    (re.compile(r"^BITRATE \(\d+\) (\d+) BPS"), lambda m: ("bps", int(m.group(1)))),
    (re.compile(r"^Incoming message (\S+)"), lambda m: ("rx_msg", m.group(1))),
    (re.compile(r"Messages successfully sent"), lambda m: ("tx_done", True)),
]


def activity_from_line(line):
    s = line.strip()
    for rx, fn in _ACTIVITY_PATTERNS:
        m = rx.search(s)
        if m:
            return fn(m)
    return None
