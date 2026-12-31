"""
Deleting a conversation from the Messages list (HF; APRS is aprs.Store.remove_peer).

A conversation is the files in the inbox and the sent copies whose message belongs
to it (threads.thread_key). Deleting moves them into <incoming>/.deleted/<time>/
with a list of where each came from, so Undo puts them back; old ones are cleared
after a week. Unsent messages (still in the outbox) are left alone -- they still go
out and their sent copy stays -- unless "also cancel unsent" is ticked, which takes
them out of the outbox too.
"""

import json
import shutil
import time
from pathlib import Path

import hf_mail
import threads

KEEP_S = 7 * 86400


def _parse(p):
    try:
        m = hf_mail.parse_message(p.read_text(errors="replace"))
    except OSError:
        return None
    m["time"] = time.localtime(p.stat().st_mtime)
    return m


def files_for(key, mc, stations, queued_names=()):
    """-> (received, sent, unsent): paths of this conversation's files.
    unsent: outbox files (any peer folder) whose sent copy is in 'sent'."""
    inc, sent_dir = Path(mc["incoming_dir"]).expanduser(), Path(mc["sent_dir"]).expanduser()
    home = (mc.get("peers") or ["HOME"])[0]
    sent = []
    for p in hf_mail._visible_files(sent_dir):
        m = _parse(p)
        if m is not None:
            m["direction"] = "out"
            sent.append((p, m))
    seqs = threads.outside_seqs([m for _p, m in sent])
    got_in = []
    for p in hf_mail._visible_files(inc):
        m = _parse(p)
        if m is None:
            continue
        m["direction"] = "in"
        if threads.thread_key(m, home, stations, seqs) == key:
            got_in.append(p)
    got_sent = [p for p, m in sent if threads.thread_key(m, home, stations, seqs) == key]
    names = {p.name for p in got_sent}
    unsent = []
    for paths in hf_mail.queued(mc["outgoing_dir"], hf_mail.all_peers(mc)).values():
        unsent += [p for p in paths if p.name in names]
    return got_in, got_sent, unsent


def delete(key, mc, stations, cancel_unsent=False, now=None):
    """Move the conversation's files aside. -> (manifest path or None, count, kept_unsent)."""
    got_in, got_sent, unsent = files_for(key, mc, stations)
    keep = set() if cancel_unsent else {p.name for p in unsent}
    move = got_in + [p for p in got_sent if p.name not in keep] + (unsent if cancel_unsent else [])
    if not move:
        return None, 0, len(keep)
    base = Path(mc["incoming_dir"]).expanduser() / ".deleted" / time.strftime("%Y%m%d-%H%M%S",
                                                                               time.localtime(now))
    n = 0
    while (base.parent / f"{base.name}-{n}").exists():
        n += 1
    base = base.parent / f"{base.name}-{n}"
    base.mkdir(parents=True)
    moved = []
    for i, p in enumerate(move):
        dest = base / f"{i:04d}-{p.name}"
        try:
            shutil.move(str(p), dest)
            moved.append({"from": str(p), "to": str(dest)})
        except OSError:
            continue
    (base / "moved.json").write_text(json.dumps({"key": key, "t": now or time.time(), "moved": moved}))
    return base / "moved.json", len(moved), len(keep)


def undo(manifest):
    """Put a deleted conversation back. -> how many came back."""
    try:
        d = json.loads(Path(manifest).read_text())
    except (OSError, ValueError):
        return 0
    n = 0
    for m in d.get("moved", []):
        src, dest = Path(m["to"]), Path(m["from"])
        if src.exists() and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), dest)
            n += 1
    shutil.rmtree(Path(manifest).parent, ignore_errors=True)
    return n


def purge(mc, now=None, keep_s=KEEP_S):
    """Clear deleted conversations older than a week."""
    root = Path(mc["incoming_dir"]).expanduser() / ".deleted"
    now = now or time.time()
    try:
        dirs = [d for d in root.iterdir() if d.is_dir()]
    except OSError:
        return 0
    n = 0
    for d in dirs:
        try:
            t = json.loads((d / "moved.json").read_text()).get("t", 0)
        except (OSError, ValueError):
            t = d.stat().st_mtime
        if now - t > keep_s:
            shutil.rmtree(d, ignore_errors=True)
            n += 1
    return n
