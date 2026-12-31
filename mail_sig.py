"""
Signed HF mail: how home (HBlinkX hf_sync) signs the mail it sends, and how a
field station checks it. Same file on both sides -- copy it as is.

A signed message carries two more header lines:

    sent: 1765065600            when it was signed (epoch seconds)
    sig:  <base64 Ed25519 signature, 88 characters>

The signature is the station key's (keys.py: offgrid-signed/1, kind "mail") over

    {"sha256": <hex of canon(message)>}

canon(message) is every header except sig, relayed_by, relay, route and encrypt (relays
change those on the way; home may add or take off "encrypt: only"), as "key: value" lines sorted by key, a blank line, then the
body with its ends trimmed. Header keys lower-case, values with runs of spaces
made one -- the same way hf_mail.parse_message reads them, so a message signed
from its text checks from its parsed form.

Plain text, nothing hidden: anyone can read a signed message (Part 97); the
signature only proves who sent it and that it wasn't changed.
"""

import hashlib

# not covered: the signature itself, what relays change on the way (relay.DROP), and what
# OffGrid adds when it reads a file (file, time, direction, status)
# Dec 21: "encrypt" too -- home adds or takes off "encrypt: only" on a signed message (relaying it,
# Send in the clear), and that mustn't break the signature
SKIP = {"sig", "relayed_by", "relay", "route", "encrypt", "body", "file", "time", "direction", "status"}
_OLD_SKIP = SKIP - {"encrypt"}          # signed before Dec 21: checked this way too, for messages in flight


def canon(msg, skip=None):
    """msg: hf_mail.parse_message(text) -- {header: value, ..., "body": text}."""
    skip = SKIP if skip is None else skip
    lines = []
    for k in sorted(msg):
        if k in skip or not isinstance(msg[k], str):
            continue
        lines.append(f"{k.strip().lower()}: {' '.join(msg[k].split())}")
    return ("\n".join(lines) + "\n\n" + (msg.get("body") or "").strip()).encode("utf-8")


def digest(msg, skip=None):
    return {"sha256": hashlib.sha256(canon(msg, skip)).hexdigest()}


def sign_text(text, now=None, d=None):
    """Home's side: the message text with sent: and sig: added (its station key)."""
    import time

    import hf_mail
    import keys
    head, sep, body = text.partition("\n\n")
    head = "\n".join(l for l in head.splitlines() if not l.lower().startswith(("sent:", "sig:")))
    head += f"\nsent: {int(now if now is not None else time.time())}"
    msg = hf_mail.parse_message(head + sep + body)
    sig = keys.sign_detached("mail", digest(msg), d)
    return head + f"\nsig: {sig}" + sep + body


def check(msg, pub):
    """True: signed by this public key and unchanged. False: signed, but not by it (or changed).
    None: not signed at all."""
    sig = msg.get("sig")
    if not sig:
        return None
    if not pub:
        return False
    import keys
    try:
        if keys.verify_detached(pub, "mail", digest(msg), sig):
            return True
        # signed by a home that still covered "encrypt" -- only if the line is there, unchanged
        return "encrypt" in msg and bool(keys.verify_detached(pub, "mail", digest(msg, _OLD_SKIP), sig))
    except Exception:          # noqa: BLE001 -- a bad signature is just "not verified"
        return False


def sent_at(msg):
    try:
        return int(msg.get("sent") or 0) or None
    except (TypeError, ValueError):
        return None
