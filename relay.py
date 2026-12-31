"""
Relay: a field station holding mail for another field station, one hop.

A station can be someone's relay ("send via AG7JC-4") when home doesn't
answer or a direct call goes unanswered. The sender adds a header

    relay: AG7JC-4

and queues the message for AG7JC-4. With "Relay for other stations" on,
AG7JC-4 passes it to the station in its "to:" header -- unchanged, with
"relayed_by: AG7JC-4" added -- and its connector calls that station.

One hop, on purpose:
  * a message that already has relayed_by is never relayed again;
  * never to this station itself, never back to the sender;
  * only to another station ("to:"), never on to home: home is the other
    hub, and mail for home goes to home. (Answering AS home when the shack
    is down is a separate, deliberate switch.)

relayed.json (next to the incoming spool) remembers what was passed on, so a
message is relayed once, and lets the relay show "relayed to X / delivered".
"""

import json
import os
from pathlib import Path

import hf_mail

DROP = ("route", "relay", "relayed_by")


def wants_relay(msg, me):
    """The station this message should be relayed to, or None.
    msg is a parsed incoming message (hf_mail.inbox)."""
    me = (me or "").upper()
    to = (msg.get("to") or "").upper()
    sender = (msg.get("callsign") or "").upper()
    if not to or to == me or to == sender or msg.get("relayed_by"):
        return None
    if msg.get("type") not in (None, "", "report"):
        return None                     # polls, replies from home, outside mail: not ours to pass on
    if (msg.get("relay") or "").upper() not in ("", me):
        return None                     # it named a different relay
    try:
        hf_mail.normalize_callsign(to)
    except ValueError:
        return None
    return to


def forwarded(text, me):
    """The message as passed on: same body and headers, minus routing,
    plus relayed_by."""
    head, sep, body = text.partition("\n\n")
    keep = [l for l in head.splitlines() if l.partition(":")[0].strip().lower() not in DROP]
    keep.append(f"relayed_by: {hf_mail.normalize_callsign(me)}")
    return "\n".join(keep) + "\n\n" + body.lstrip("\n")


# ------------------------------------------------------------ the log

def _log_path(incoming_dir):
    return Path(incoming_dir).expanduser().parent / "relayed.json"


def load_log(incoming_dir):
    try:
        d = json.loads(_log_path(incoming_dir).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_log(incoming_dir, log):
    p = _log_path(incoming_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name("." + p.name + ".tmp")
    tmp.write_text(json.dumps(log, indent=1))
    os.replace(tmp, p)


def relay_all(msgs, me, mc, log, now=None, crypto_mode=None):
    """Pass on every incoming message that asks for it and hasn't been yet.
    Returns [(msg, to, queued_path)]. Needs incoming files readable.
    crypto_mode (Dec 20): one marked 'encrypt: only' is held for an encrypted link (enc_hold)."""
    import time
    done = []
    inc = Path(mc["incoming_dir"]).expanduser()
    for m in msgs:
        name = m.get("file")
        if not name or name in log:
            continue
        to = wants_relay(m, me)
        if not to:
            continue
        try:
            text = (inc / name).read_text(errors="replace")
        except OSError:
            continue
        if crypto_mode is None:
            path, enc = hf_mail.queue_message(mc["outgoing_dir"], to, forwarded(text, me)), False
        else:
            import enc_hold
            path, enc = enc_hold.queue_onward(mc, to, forwarded(text, me), crypto_mode)
        log[name] = {"to": to, "from": (m.get("callsign") or "").upper(), "queued": path.name,
                     "at": now or time.time(), **({"enc_only": True} if enc else {})}
        done.append((m, to, path))
    return done


def status(entry, queued_names):
    """'relaying' while the passed-on copy waits in the outbox, else 'relayed'."""
    return "relaying" if entry.get("queued") in queued_names else "relayed"
