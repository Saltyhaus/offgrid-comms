"""
Mercury's session encryption (Mercury 1.9.27, [crypto] in mercury.ini), off
by default and only ever on when you turn it on here.

Amateur rules forbid messages encoded to hide their meaning (97.113(a)(4));
97.403 allows any means in an emergency (immediate safety of life or
property, normal communications not available). It's also for testing with
no RF -- Mercury's loopback testbed (utils/loopsim) or a dummy load -- and
for people whose licence allows it. Callsigns and Mercury's frame headers
always go in the clear, so station identification still works.

The setting, cfg["mercury"]["crypto"]:
  mode   off | optional ("MIXED": encrypt when both stations hold each
         other's key, else clear) | required ("ENCRYPTED ONLY": never clear)
  hold   session (back to off by itself when HF stops -- the default) |
         always (stays on until you turn it off)

OffGrid writes [crypto] mode, key_file and peers_dir into the mercury.ini
Mercury reads (mercury_check.ini_files) every time it starts Mercury.

Keys: Mercury's own format, separate from the station's signing key.
  keys/mercury/station.key       32 raw bytes, X25519 private, mode 600
  keys/mercury/peers/<CALL>.pub  32 raw bytes, each station you trust
The public key goes to the other stations in the station kit, or as a
<CALL>.pub file (what mercury-keygen makes, so home's own Mercury can use
it as is). Compare the fingerprint (Mercury's: the first 8 bytes of
SHA-256 of the public key, in hex) by voice or in person before trusting a
key. The private key never leaves this computer -- except inside a
station backup, which is passphrase-locked like the signing key.
"""

import hashlib
import os
import re
import subprocess
import time
from pathlib import Path

import keys
import mercury_check

MODES = ("off", "optional", "required")
# MIXED: encrypted with stations you share keys with, in the clear with the rest (Mercury's
# "optional"); ENCRYPTED ONLY: never in the clear, refuses stations without keys ("required")
LABELS = {"off": "OFF", "optional": "MIXED", "required": "ENCRYPTED ONLY"}
# Dec 20: MIXED is best effort -- each link decides, and a message in the outbox goes on whatever comes up
MODE_NOTE = ("MIXED is best effort: each link is encrypted only if both stations have encryption on and hold "
             "each other's keys -- otherwise it's in the clear, and whatever is in the outbox goes on it. For a "
             "message that must never go in the clear, use the lock (ENC ONLY) beside Send: it waits for an "
             "encrypted link. ENCRYPTED ONLY refuses clear links for everything.")
MERCURY_NAMES = {"off": "off", "optional": "optional", "required": "required"}
HOLDS = ("session", "always")
HOLD_LABELS = {"session": "UNTIL HF STOPS", "always": "ANY TIME"}
# MIXED, how ordinary links go (Dec 21). "clear": links stay in the clear, and encryption comes on only
# while a locked message (or one another station holds for this one) needs it; "always": every link
# encrypts when the other station can (Mercury's optional, as MIXED was before).
LINKS = ("clear", "always")
LINK_LABELS = {"clear": "CLEAR UNLESS NEEDED", "always": "ENCRYPT WHEN POSSIBLE"}
LINK_NOTES = {
    "clear": "Links stay in the clear. Encryption comes on by itself only while a locked message needs it -- "
             "yours, or one another station holds for you -- and goes off once it's delivered (Mercury "
             "restarts each way, about 10 s).",
    "always": "Every link is encrypted when the other station can (it has encryption on and your key).",
}
KEYLEN = 32
CALL_RE = re.compile(r"^[A-Z0-9]{3,10}(-[0-9]{1,2})?$")

CONFIRM = ("Encrypted messages aren't allowed on amateur radio (47 CFR 97.113(a)(4)). The exceptions: an "
           "emergency, when it's needed for the immediate safety of life or property and normal communications "
           "aren't available (97.403); testing that puts nothing on the air (Mercury's loopback, a dummy load); "
           "or a licence that allows it. Callsigns stay in the clear.")


# one line, where a whole dialog would be too much (the held-flag dialog on the tablet, Dec 21)
CONFIRM_SHORT = "On the air only for testing (dummy load) or a 97.403 emergency -- 97.113."


class Bad(ValueError):
    pass


# ------------------------------------------------------------ the setting

def settings(cfg):
    c = (cfg.get("mercury") or {}).get("crypto") or {}
    mode = c.get("mode") if c.get("mode") in MODES else "off"
    hold = c.get("hold") if c.get("hold") in HOLDS else "session"
    links = c.get("links") if c.get("links") in LINKS else "clear"
    return {"mode": mode, "hold": hold, "since": c.get("since"), "links": links, "needed": bool(c.get("needed"))}


def run_mode(cfg):
    """The mode Mercury runs with: MIXED with links clear unless needed runs as off until a locked
    message needs encryption (Dec 21)."""
    s = settings(cfg)
    if s["mode"] == "optional" and s["links"] == "clear" and not s["needed"]:
        return "off"
    return s["mode"]


def on_demand(cfg):
    """MIXED with links clear unless a message needs it."""
    s = settings(cfg)
    return s["mode"] == "optional" and s["links"] == "clear"


def set_links(cfg, links):
    if links not in LINKS:
        raise Bad(f"not a choice: {links}")
    cfg.setdefault("mercury", {}).setdefault("crypto", {})["links"] = links


def set_needed(cfg, on):
    """Encryption wanted for now (MIXED, clear unless needed): a locked message waits. -> True if changed."""
    c = cfg.setdefault("mercury", {}).setdefault("crypto", {})
    if bool(c.get("needed")) == bool(on):
        return False
    c["needed"] = bool(on)
    return True


def armed(cfg):
    return settings(cfg)["mode"] != "off"


def set_mode(cfg, mode, now=None):
    if mode not in MODES:
        raise Bad(f"not a mode: {mode}")
    c = cfg.setdefault("mercury", {}).setdefault("crypto", {})
    if mode != c.get("mode"):
        c["since"] = int(now or time.time()) if mode != "off" else None
    c["mode"] = mode
    c.setdefault("hold", "session")


def pending(cfg, running):
    """The running Mercury started with another mode than the one set now (it reads it only at
    start): the setting isn't in force until Mercury restarts. running: the mode it started with,
    None when Mercury isn't running."""
    return running is not None and run_mode(cfg) != running


def pending_text(cfg, running):
    want = run_mode(cfg)
    if on_demand(cfg):
        # MIXED, clear unless needed: OffGrid restarts Mercury itself, never mid-link (Dec 21: -3 showed a red
        # RESTART and the operator restarted by hand, though it would have gone at the link's end)
        if want == "off":
            return ("Nothing locked is waiting: Mercury restarts in the clear by itself when this link ends "
                    "(MIXED, clear unless needed). Nothing to do.")
        return ("Locked mail is waiting: Mercury restarts with encryption on by itself when this link ends, "
                "then calls (MIXED, clear unless needed). Nothing to do.")
    return (f"Encryption is set to {LABELS[want]}, but Mercury is still running with {LABELS[running]} -- it "
            "reads the setting when it starts. Restart Mercury (HF off and on) to use it.")


def set_hold(cfg, hold):
    if hold not in HOLDS:
        raise Bad(f"not a choice: {hold}")
    cfg.setdefault("mercury", {}).setdefault("crypto", {})["hold"] = hold


def end_of_session(cfg):
    """HF stopped (or the app started, so it isn't running): with "until HF
    stops", encryption goes back to off. True if it changed."""
    s = settings(cfg)
    set_needed(cfg, False)               # a new session works out again whether anything locked waits
    if s["mode"] != "off" and s["hold"] == "session":
        set_mode(cfg, "off")
        return True
    return False


# ------------------------------------------------------------ keys

def key_dir(d=None):
    return Path(d) if d else keys.DIR / "mercury"


def key_path(d=None):
    return key_dir(d) / "station.key"


def peers_dir(d=None):
    return key_dir(d) / "peers"


def _pub_of(priv):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    k = X25519PrivateKey.from_private_bytes(priv)
    return k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def fingerprint(pub):
    """Mercury's fingerprint (mercury-keygen fp): 16 hex digits, shown in
    groups of four for reading aloud."""
    h = hashlib.sha256(bytes(pub)).hexdigest()[:16]
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


def station_pub(d=None):
    """This station's public key (32 bytes), or None if there's no key yet."""
    try:
        priv = key_path(d).read_bytes()
    except OSError:
        return None
    if len(priv) != KEYLEN:
        raise Bad(f"{key_path(d)} isn't a Mercury key (not {KEYLEN} bytes)")
    return _pub_of(priv)


def make_key(d=None, now=None):
    """A new station key (an old one is kept as station.key.old-<time>).
    Returns the public key."""
    p = key_path(d)
    p.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    if p.exists():
        os.replace(p, p.with_name(f"station.key.old-{int(now or time.time())}"))
    priv = os.urandom(KEYLEN)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(priv)
    return _pub_of(priv)


def pub_file_name(call):
    return f"{_call(call)}.pub"


def _call(c):
    c = str(c or "").strip().upper()
    if not CALL_RE.match(c):
        raise Bad(f"not a callsign: {c!r}")
    return c


def read_pub(path):
    """(call, pub) from a <CALL>.pub file: 32 raw bytes, named by the callsign."""
    p = Path(path)
    call = _call(p.name[:-4] if p.name.lower().endswith(".pub") else p.name)
    data = p.read_bytes()
    if len(data) != KEYLEN:
        raise Bad(f"{p.name} isn't a Mercury public key (it's {len(data)} bytes, not {KEYLEN}) -- "
                  "an OffGrid signing key (.pub text) won't do here")
    return call, data


def write_pub(call, pub, folder):
    """Save a <CALL>.pub (for USB, or for home's peers folder)."""
    out = Path(folder) / pub_file_name(call)
    out.write_bytes(bytes(pub))
    return out


def peers(d=None):
    """[(call, pub, fingerprint)] of the stations this one trusts, by call."""
    out = []
    try:
        files = sorted(peers_dir(d).glob("*.pub"))
    except OSError:
        return out
    for f in files:
        try:
            call, pub = read_pub(f)
        except (Bad, OSError):
            continue
        out.append((call, pub, fingerprint(pub)))
    return out


def add_peer(call, pub, d=None):
    if len(bytes(pub)) != KEYLEN:
        raise Bad("not a Mercury public key")
    pd = peers_dir(d)
    pd.mkdir(parents=True, exist_ok=True)
    out = write_pub(_call(call), pub, pd)
    import home_key                    # home's kept key follows a key added by hand (Dec 21)
    home_key.note_key_change(_call(call), pub, d)
    return out


def remove_peer(call, d=None):
    import home_key
    home_key.forget(call, d)
    try:
        (peers_dir(d) / pub_file_name(call)).unlink()
        return True
    except OSError:
        return False


# ------------------------------------------------------------ mercury.ini

def target_ini(cfg):
    """The mercury.ini Mercury will read (the first that exists, in Mercury's
    order), or the working folder's when there's none yet."""
    mc = cfg.get("mercury") or {}
    workdir = Path(mc.get("workdir") or "~/.config/offgrid-comms/mercury").expanduser()
    paths = mercury_check.ini_files(workdir, extra_args=mc.get("extra_args"))
    for p in paths:
        if os.path.isfile(p):
            return Path(p)
    return Path(paths[0])


def ini_values(cfg, d=None):
    vals = {"mode": run_mode(cfg)}
    if key_path(d).exists():
        vals["key_file"] = str(key_path(d))
        vals["peers_dir"] = str(peers_dir(d))
    return {"crypto": vals}


def apply_ini(cfg, d=None):
    """Write the setting into the mercury.ini Mercury reads. Returns its path."""
    import settings_share
    p = target_ini(cfg)
    if not p.exists() and run_mode(cfg) == "off":
        return p                       # no file and off: Mercury's default is off already
    settings_share._set_ini(p, ini_values(cfg, d), skip=False)
    return p


def has_crypto(binary):
    """Was this Mercury built with libsodium (can it encrypt at all)?
    True / False, or None when it can't be told."""
    try:
        r = subprocess.run(["ldd", os.path.expanduser(binary)], capture_output=True, text=True, timeout=5,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return "libsodium" in (r.stdout or "")


def check_start(cfg, binary, d=None):
    """Before Mercury starts: a reason not to, or None. Writes the setting
    into mercury.ini first."""
    s = dict(settings(cfg), mode=run_mode(cfg))      # MIXED, clear unless needed: runs as off till needed
    try:
        ini = apply_ini(cfg, d)
    except OSError as e:
        return f"Mercury isn't started: couldn't write the encryption setting into mercury.ini ({e})."
    mode, path = mercury_check.crypto_mode([str(ini)])
    if s["mode"] == "off":
        if mode != "off":
            return (f"Mercury isn't started: {path} has [crypto] mode = {mode}, but encryption is OFF here. "
                    "Set it in Radio settings > Encryption, or set mode = off in that file.")
        return None
    if mode != s["mode"]:
        return f"Mercury isn't started: {ini} didn't take the encryption setting ({mode}, not {s['mode']})."
    if station_pub(d) is None:
        return ("Mercury isn't started: encryption is on, but this station has no encryption key yet. "
                "Make one in Radio settings > Encryption.")
    if has_crypto(binary) is False:
        return ("Mercury isn't started: this Mercury was built without encryption (no libsodium). Update "
                "Mercury in Systems > Status and updates (it builds with it now), or set encryption OFF.")
    return None


# ------------------------------------------------------------ what Mercury says

def from_line(line):
    """Mercury's (or the connector's echo of its) encryption lines:
    "enc" / "clear" for a link, "ready" / "disabled" for the station."""
    if not line:
        return None
    u = line.upper()
    if "UNENCRYPTED LINK" in u:
        return "clear"
    if "ENCRYPTED LINK" in u:
        return "enc"
    if "ENCRYPTION READY" in u:
        return "ready"
    if "ENCRYPTION DISABLED" in u:
        return "disabled"
    return None


def status_text(cfg, link=None, fp=None, d=None):
    """One line for Radio settings and the HF tooltip."""
    s = settings(cfg)
    if s["mode"] == "off":
        return "Off: Mercury sends everything in the clear."
    hold = "back to OFF when HF stops" if s["hold"] == "session" else "stays on until you turn it off"
    now = {"enc": " This link is encrypted.", "clear": " This link is in the clear."}.get(link, "")
    if link == "enc" and fp:
        who = key_owner(fp, d)
        now += f" Key {fingerprint_text(fp)}" + (f" ({who}'s)." if who else ".")
    if s["mode"] == "optional" and s["links"] == "clear":
        state = "on now for a locked message" if s["needed"] else "links in the clear until a message needs it"
        return f"ON (MIXED, {state}): {hold}.{now}"
    return f"ON ({LABELS[s['mode']]}, Mercury's {MERCURY_NAMES[s['mode']]}): {hold}.{now}"


def fingerprint_text(fp):
    """Mercury logs fingerprints as 16 hex digits; shown in groups of four."""
    h = re.sub(r"[^0-9a-f]", "", str(fp).lower())
    return " ".join(h[i:i + 4] for i in range(0, len(h), 4))


def key_owner(fp, d=None):
    """Which trusted station a fingerprint (from Mercury's log) belongs to, or None."""
    want = fingerprint_text(fp)
    hits = [call for call, _pub, f in peers(d) if f == want]
    if len(hits) > 1:
        # home's peers file may hold a stand-in's key for now (home_key.py): name the stand-in
        import home_key
        hits = [c for c in hits if not (home_key.own_dir(d) / pub_file_name(c)).exists()
                or fingerprint(home_key._read(home_key.own_dir(d) / pub_file_name(c)) or b"") == want] or hits
    if not hits:
        import home_key                # home's own key, kept aside while a stand-in's is tried
        for f in sorted(home_key.own_dir(d).glob("*.pub")) if home_key.own_dir(d).is_dir() else []:
            pub = home_key._read(f)
            if pub and fingerprint(pub) == want:
                return f.name[:-4]
    return hits[0] if hits else None


# Mercury's own log lines about encryption (datalink_arq/arq.c, arq_crypto.c, 1.9.27)
_EVENTS = [
    ("refused_in", re.compile(r"Not answering (\S+): encryption is required and (.+)")),
    ("refused_out", re.compile(r"Not calling (\S+): (encryption is required.*)")),
    ("ended", re.compile(r"Ending the session: (encryption is required.*|the handshake could not start)")),
    ("badkey", re.compile(r"handshake failed: (wrong key.*)")),
    # 1.9.29+ adds ", its payload compressed" when both ends compress (on by default), Dec 25
    ("fp", re.compile(r"Session encrypted(?:, [^;]*)?; peer key fingerprint ([0-9a-fA-F]{16})")),
    # a CALL offering encryption answered in the clear (Mercury after 1.9.29, PR #893)
    ("clear_in", re.compile(r"(\S+)'s CALL offers encryption; answering in the clear")),
    # the handshake starting and the far end giving up during it (home_key.py, Dec 21)
    ("hs_start", re.compile(r"Connected to (\S+); encryption handshake started as (initiator|responder)")),
    ("hung_up", re.compile(r"The peer's application has hung up")),
    # which of our callsigns a call came in on: a stand-in answers on home's too (Dec 22)
    ("call_in", re.compile(r"Incoming connection from (\S+) on (\S+)")),
]


def event_from_line(line):
    """(kind, groups) for one of Mercury's encryption log lines, or None."""
    for kind, rx in _EVENTS:
        m = rx.search(line or "")
        if m:
            return kind, m.groups()
    return None


def event_text(kind, groups):
    """What to tell the operator, in plain words."""
    if kind == "refused_in":
        call, why = groups
        why = "there's no key for it here" if "no key" in why else "it didn't offer encryption"
        return f"{call} called and wasn't answered: ENCRYPTED ONLY, and {why}."
    if kind == "refused_out":
        return f"Not calling {groups[0]}: ENCRYPTED ONLY, and there's no key for it here."
    if kind == "ended":
        return ("Link ended: ENCRYPTED ONLY, and the other station didn't agree to encryption "
                "(its encryption is off, or it has no key for this station).")
    if kind == "clear_in":
        return (f"{groups[0]} called offering encryption; answered in the clear (encryption is off "
                f"here, or there's no key for it). If it's ENCRYPTED ONLY it hangs up -- turn "
                f"encryption on or add its key, then it can call again.")
    if kind == "badkey":
        return ("Encryption handshake failed: the keys don't match. Compare fingerprints with the "
                "other station -- one of you may have made a new key.")
    return None
