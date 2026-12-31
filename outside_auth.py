"""
Outside mail: signing and checking requests to send an email or SMS
through home, over HF.  Shared, unchanged, by the field stations (OffGrid
Comms) and home (hf_sync / HBlinkx) -- keep the two copies identical.

Each field station has its own secret, made once at home and pasted into
OffGrid once. Every request carries a message number (seq) and a short tag:

    tag = base32(HMAC-SHA256(secret, canonical(request)))[:10]

The tag fits only that exact station + number + kind + recipient + subject
+ text, so a copy heard on the air can't be reused or altered, and home
refuses a number it has already accepted. Nothing is hidden: the request
stays plain text, the tag only proves who sent it. No clock is needed.

Request file (in the outbox to home, like any other HF mail):

    type: email                 (or sms)
    to: sam                     (a contact name from home's address book)
    subject: Arrived            (email only, optional)
    seq: 2954131
    auth: AG7JC-3 2954131 K7QF2MX9AB

    Made camp at the lake, all good.

A contact change (Dec 23 2026) is a request of its own kind, signed the same way, that home holds
for approval and never applies by itself:

    type: contact
    to: casey                   (the contact as home has it)
    change: email=casey@example.org      (or sms=+16195550100, or name=Casey M)
    seq: 2954132
    auth: AG7JC-2 2954132 Q4M2ZK7PLA

    Change casey's email to casey@example.org.

The change line is part of the signed text (one more line after the body, only on this kind), so
it can't be altered on the air. Requests without it sign exactly as before.
"""

import base64
import hashlib
import hmac
import os
import re
import secrets

VERSION = "OUTSIDE1"
TAG_LEN = 10                         # base32 chars = 50 bits
KINDS = ("email", "sms", "contact")
CHANGE_FIELDS = ("email", "sms", "name")
CALL_RE = re.compile(r"^[A-Z0-9]{3,10}(-[0-9]{1,2})?$")


# ------------------------------------------------------------ keys

def new_secret():
    """A new station secret, as base32 text to paste into OffGrid."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def pretty(secret):
    """Groups of 4 for reading out / typing: ABCD-EFGH-..."""
    s = clean_secret(secret)
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def clean_secret(text):
    return re.sub(r"[^A-Z2-7]", "", str(text).upper())


def _key(secret):
    s = clean_secret(secret)
    if len(s) < 26:
        raise ValueError("that key is too short -- copy the whole thing")
    return base64.b32decode(s + "=" * (-len(s) % 8))


# ------------------------------------------------------------ canonical form

def norm_body(text):
    lines = [ln.rstrip() for ln in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def norm_change(text):
    """A contact change as signed and sent: 'email=<address>', 'sms=<+number>' or 'name=<new name>'.
    '' for none; ValueError when it isn't one of those."""
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    field, sep, value = text.partition("=")
    field, value = field.strip().lower(), value.strip()
    if not sep or field not in CHANGE_FIELDS or not value:
        raise ValueError("a change is email=<address>, sms=<+number> or name=<name>")
    if field == "email":
        value = value.lower()
        if not re.match(r"^[^@\s<>,;:\"]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$", value):
            raise ValueError(f"{value} isn't an email address")
    elif field == "sms":
        value = re.sub(r"[\s().-]", "", value)
        if not re.match(r"^\+[1-9]\d{6,14}$", value):
            raise ValueError(f"{value} isn't a phone number (+country code)")
    return f"{field}={value}"


def canonical(station, seq, kind, to, subject, body, change=""):
    lines = [VERSION, station.strip().upper(), str(int(seq)), kind.strip().lower(),
             " ".join(str(to).split()).lower(), " ".join(str(subject or "").split()), norm_body(body)]
    change = norm_change(change)
    if change:                       # only a contact change has it: other requests sign as before
        lines.append("change: " + change)
    return "\n".join(lines)


def tag(secret, station, seq, kind, to, subject, body, change=""):
    mac = hmac.new(_key(secret), canonical(station, seq, kind, to, subject, body, change).encode("utf-8"),
                   hashlib.sha256).digest()
    return base64.b32encode(mac).decode()[:TAG_LEN]


# ------------------------------------------------------------ files

def build(secret, station, seq, kind, to, body, subject="", change=""):
    """The request file's text."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    if not CALL_RE.match(station.upper()):
        raise ValueError(f"{station!r} isn't a callsign")
    change = norm_change(change)
    if (kind == "contact") != bool(change):
        raise ValueError("a contact request needs a change, and only a contact request has one")
    to = " ".join(str(to).split())
    subject = " ".join(str(subject or "").split()) if kind == "email" else ""
    head = [f"type: {kind}", f"to: {to}"]
    if change:
        head.append(f"change: {change}")
    if subject:
        head.append(f"subject: {subject}")
    t = tag(secret, station, seq, kind, to, subject, body, change)
    head += [f"seq: {int(seq)}", f"auth: {station.upper()} {int(seq)} {t}"]
    return "\n".join(head) + "\n\n" + norm_body(body) + "\n"


def parse(text):
    """(headers dict, body). Header names lowercased; first blank line ends them."""
    head, _, body = str(text).replace("\r\n", "\n").partition("\n\n")
    h = {}
    for line in head.split("\n"):
        k, sep, v = line.partition(":")
        if sep:
            h[k.strip().lower()] = v.strip()
    return h, body


def check(text, secret_for, last_seq_for):
    """Check a request. secret_for(station) -> secret or None;
    last_seq_for(station) -> highest seq already accepted (0 if none).

    Returns (ok, why, request) where request is a dict with station, seq,
    kind, to, subject, body, change ('' unless kind is contact). why is a
    short reason when not ok."""
    h, body = parse(text)
    kind = h.get("type", "").lower()
    if kind not in KINDS:
        return False, "not an outside-mail request", None
    try:
        station, seq_s, got = h.get("auth", "").split()
        seq = int(seq_s)
    except ValueError:
        return False, "no auth line", None
    station = station.upper()
    req = {"station": station, "seq": seq, "kind": kind, "to": h.get("to", ""),
           "subject": h.get("subject", "") if kind == "email" else "", "body": norm_body(body), "change": ""}
    try:
        req["change"] = norm_change(h.get("change", ""))
    except ValueError as e:
        return False, str(e), req
    if (kind == "contact") != bool(req["change"]):
        return False, "a change line belongs on a contact request, and only there", req
    if str(seq) != h.get("seq", str(seq)):
        return False, "seq and auth disagree", req
    secret = secret_for(station)
    if not secret:
        return False, f"no key for {station}", req
    want = tag(secret, station, seq, kind, req["to"], req["subject"], body, req["change"])
    if not hmac.compare_digest(want, got.upper()):
        return False, "bad tag (wrong key, or the message was changed)", req
    if seq <= last_seq_for(station):
        return False, f"message number {seq} was already used", req
    return True, "", req


def first_seq():
    """A starting number that won't collide after a reinstall: minutes
    since 1970. Any later number works; home only needs it to go up."""
    import time
    return int(time.time() // 60)


def save_private(path, text):
    """Write a file only this user can read (keys, counters)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    os.chmod(path, 0o600)
