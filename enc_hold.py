"""
Send encrypted only (Dec 20): a message that must never go out in the clear.

With encryption MIXED, Mercury decides per link -- encrypted when both stations have it on and hold each
other's keys, else in the clear -- and a message sitting in the outbox goes out on whatever link comes
up. So a message marked "encrypted only" isn't put in the outbox. It waits here:

    <outgoing>-held/<PEER>/msg_*.txt      (beside the outbox, never inside it: the connector doesn't
                                           see it, so nothing calls for it on its own)

and a small poll goes in the outbox so the connector calls that station. When Mercury reports the link
ENCRYPTED with that station, the held messages move into its outbox folder and go out on that link.
When the link ends, anything moved in but not sent yet moves back -- it never waits in the outbox for
a later link that might be in the clear. A link in the clear leaves them held.

With ENCRYPTED ONLY Mercury itself refuses clear links, so nothing needs holding then; with encryption
OFF there's nothing to wait for (the operator can send it in the clear, or delete it).

What it guarantees: the link this message leaves on. Via home, home's link onward follows home's own
setting -- the message carries "encrypt: only" for home to honour when it can.
"""

import os
from pathlib import Path

import hf_mail

HEADER = "encrypt: only"


def held_root(mc):
    out = Path(mc["outgoing_dir"]).expanduser()
    return out.parent / (out.name + "-held")


def mark(content):
    """Add 'encrypt: only' to the header (for home, and so the sent copy says it)."""
    head, sep, body = content.partition("\n\n")
    if HEADER in head.splitlines():
        return content
    return head + "\n" + HEADER + (sep or "\n\n") + body


def unmark(content):
    """Take 'encrypt: only' off (the operator chose to send it in the clear)."""
    head, sep, body = content.partition("\n\n")
    keep = [l for l in head.splitlines() if l.strip().lower() != HEADER]
    return "\n".join(keep) + (sep or "\n\n") + body


def is_marked(msg):
    return (msg.get("encrypt") or "").lower() == "only"


def needs_hold(mode):
    """Encryption mode -> hold this message? MIXED only (see above)."""
    return mode == "optional"


def hold(mc, peer, content, sent_dir=None):
    """Write the message into the held folder for that station (the same naming as the outbox, so the
    sent copy keeps its name). -> path."""
    return hf_mail.queue_message(held_root(mc), peer, mark(content), sent_dir, tag="e")   # never an outbox name


def held(mc, peer=None):
    """{PEER: [paths]} waiting for an encrypted link (or just that station's list)."""
    root = held_root(mc)
    out = {}
    try:
        dirs = [d for d in root.iterdir() if d.is_dir()]
    except OSError:
        dirs = []
    for d in dirs:
        files = sorted(p for p in d.iterdir() if p.is_file() and not p.name.startswith("."))
        if files:
            out[d.name] = files
    if peer is not None:
        return out.get(hf_mail.normalize_callsign(peer), [])
    return out


def held_names(mc):
    return {p.name for ps in held(mc).values() for p in ps}


def same_station(a, b):
    """The link's call and a held folder's: exactly the same station. AG7JC (home) and AG7JC-2 are two
    stations -- an encrypted link with one never releases the other's."""
    a, b = (a or "").strip().upper(), (b or "").strip().upper()
    return bool(a) and a == b


def release(mc, link_peer):
    """Mercury said the link with link_peer is ENCRYPTED: move its held messages into its outbox folder
    (a rename: the connector sees them arrive). -> [names moved]."""
    moved = []
    for peer, files in held(mc).items():
        if not same_station(peer, link_peer):
            continue
        dest = Path(mc["outgoing_dir"]).expanduser() / peer
        dest.mkdir(parents=True, exist_ok=True)
        for p in files:
            target = dest / p.name
            if target.exists():
                continue
            os.replace(p, target)
            moved.append(p.name)
    return moved


def release_to_standin(mc, home, standin):
    """An ENCRYPTED link with the station standing in for home (Dec 21): what's held for home goes to it on
    this link -- into its outbox folder, since the session is with it, not with home's callsign.
    -> {name: home} (for take_back, so an unsent one goes back under home, not under the stand-in)."""
    moved = {}
    if not home or not standin or same_station(home, standin):
        return moved
    dest = Path(mc["outgoing_dir"]).expanduser() / standin.upper()
    for peer, files in held(mc).items():
        if not same_station(peer, home):
            continue
        dest.mkdir(parents=True, exist_ok=True)
        for p in files:
            target = dest / p.name
            if target.exists():
                continue
            os.replace(p, target)
            moved[p.name] = peer
    return moved


def take_back(mc, names, origins=None):
    """The encrypted link ended: anything released that's still in the outbox goes back to held, so it
    never waits there for a link that might be in the clear. origins: {name: held folder} for ones
    released to a stand-in (release_to_standin). -> [names taken back]."""
    origins = origins or {}
    names = set(names or ())
    back = []
    out = Path(mc["outgoing_dir"]).expanduser()
    try:
        dirs = [d for d in out.iterdir() if d.is_dir()]
    except OSError:
        dirs = []
    for d in dirs:
        for p in d.iterdir():
            if p.name in names and p.is_file():
                dest = held_root(mc) / origins.get(p.name, d.name)
                dest.mkdir(parents=True, exist_ok=True)
                os.replace(p, dest / p.name)
                back.append(p.name)
    return back


def lock_queued(mc, path, mode, sent_dir=None):
    """Make a message already in the outbox encrypted-only (Dec 20): mark it (and its sent copy) and,
    unless Mercury refuses clear links (ENCRYPTED ONLY), move it to held for its station.
    -> (new path, held)."""
    p = Path(path)
    peer = p.parent.name
    text = mark(p.read_text(errors="replace"))
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(text)
    os.replace(tmp, p)
    if sent_dir:
        s = Path(sent_dir).expanduser() / p.name
        if s.exists():
            s.write_text(mark(s.read_text(errors="replace")))
    if mode == "required":
        return p, False
    dest = held_root(mc) / peer
    dest.mkdir(parents=True, exist_ok=True)
    new = dest / p.name
    os.replace(p, new)
    if mode == "optional":
        call_for(mc, peer)
    return new, True


def secure_outbox(mc, keep=()):
    """Leaving ENCRYPTED ONLY (Dec 20): messages marked encrypted-only that sit in the outbox -- queued
    while Mercury refused clear links -- would go on the next link even in the clear once the mode is
    MIXED or OFF. Move them to held, except `keep` (released onto the encrypted link up now).
    -> [names moved]."""
    keep = set(keep or ())
    moved = []
    out = Path(mc["outgoing_dir"]).expanduser()
    try:
        dirs = [d for d in out.iterdir() if d.is_dir()]
    except OSError:
        return moved
    for d in dirs:
        for p in hf_mail._visible_files(d):
            if p.name in keep:
                continue
            try:
                if not is_marked(_head(p.read_text(errors="replace"))):
                    continue
                dest = held_root(mc) / d.name
                dest.mkdir(parents=True, exist_ok=True)
                os.replace(p, dest / p.name)
                moved.append(p.name)
            except OSError:
                pass
    return moved


def send_clear(mc, name):
    """The operator chose: send this held message without waiting for encryption. -> True if moved.
    The mark comes off (file and sent copy): it's a clear message now -- otherwise the outbox guard
    (secure_outbox) would put it straight back in held (Dec 20: Send in the clear did nothing)."""
    for peer, files in held(mc).items():
        for p in files:
            if p.name == name:
                dest = Path(mc["outgoing_dir"]).expanduser() / peer
                dest.mkdir(parents=True, exist_ok=True)
                p.write_text(unmark(p.read_text(errors="replace")))
                s = Path(mc.get("sent_dir") or "/nonexistent").expanduser() / p.name
                if s.exists():
                    s.write_text(unmark(s.read_text(errors="replace")))
                os.replace(p, dest / p.name)
                return True
    return False


# -- the flag (Dec 20): on a link in the clear, tell the other station something waits for it ----------

FLAG_TYPE = "held"


def build_flag(mycall, n):
    """One short plain message: how many are held for that station -- no senders, no subjects. Filed
    quietly at the other end (not a chat message), never relayed."""
    return (f"type: {FLAG_TYPE}\ncallsign: {hf_mail.normalize_callsign(mycall)}\nheld: {int(n)}\n\n"
            f"{int(n)} message{'s' if n != 1 else ''} here for you need an encrypted link.\n")


def is_flag(msg):
    return (msg.get("type") or "").lower() == FLAG_TYPE


def send_flag(mc, peer, n):
    """Queue the flag for peer (replacing one still waiting there). -> path."""
    d = Path(mc["outgoing_dir"]).expanduser() / hf_mail.normalize_callsign(peer)
    for p in hf_mail._visible_files(d):
        try:
            if is_flag(_head(p.read_text(errors="replace"))):
                p.unlink()
        except OSError:
            pass
    return hf_mail.queue_message(mc["outgoing_dir"], peer, build_flag(mc["mycall"], n))


def drop_flags(mc):
    """At link end: a flag that didn't go out is dropped -- left in the outbox it would make the connector
    call that station again and again just to say it. -> how many."""
    n = 0
    out = Path(mc["outgoing_dir"]).expanduser()
    try:
        dirs = [d for d in out.iterdir() if d.is_dir()]
    except OSError:
        return 0
    for d in dirs:
        for p in hf_mail._visible_files(d):
            try:
                if is_flag(_head(p.read_text(errors="replace"))):
                    p.unlink()
                    n += 1
            except OSError:
                pass
    return n


def flag_advice(mode, call, key_calls):
    """What to fix here, for 'CALL holds n messages for you that need an encrypted link'."""
    if mode == "off":
        return "Your encryption is OFF: turn it on (MIXED) in Radio settings > Encryption, then call back."
    if not any(same_station(c, call) for c in key_calls):
        return f"There's no key for {call} here: add its .pub (from a USB stick or a kit), then call back."
    return (f"Encryption is on and {call}'s key is here, so it's likely {call} doesn't have this station's "
            "key (or a key was made new). Compare fingerprints, then call back.")


def queue_onward(mc, to, text, mode):
    """A relay or a stand-in passing a message on (Dec 20): one marked 'encrypt: only' goes on only on
    an encrypted link too. Held unless this station is ENCRYPTED ONLY (Mercury refuses clear links then);
    with encryption OFF it stays held until the operator decides. -> (path, held)."""
    msg = _head(text)
    if is_marked(msg) and mode != "required":
        path = hold(mc, to, text)
        if mode == "optional":
            call_for(mc, to)
        return path, True
    return hf_mail.queue_message(mc["outgoing_dir"], to, text), False


def _head(text):
    out = {}
    for line in text.partition("\n\n")[0].splitlines():
        k, sep, v = line.partition(":")
        if sep:
            out.setdefault(k.strip().lower(), v.strip())
    return out


def call_for(mc, peer):
    """Make the connector call that station: a poll in its outbox folder, unless something's already
    there (that makes it call anyway). -> True if a poll was put in."""
    if hf_mail._visible_files(Path(mc["outgoing_dir"]).expanduser() / hf_mail.normalize_callsign(peer)):
        return False
    # kept clear of the sent copies' names: a held message keeps its name, and a poll with the same one
    # would stand in its way when it's released (Dec 20)
    hf_mail.queue_message(mc["outgoing_dir"], peer, hf_mail.build_poll(mc["mycall"]), mc.get("sent_dir"))
    return True
