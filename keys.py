"""
Station keys and signed files.

Every station has its own Ed25519 key pair, made on that computer the first
time it's needed. The private key never leaves it (~/.config/offgrid-comms/
keys/station.key, mode 600). The public key goes into the security plan's
key list, with a role:

    master / alternate  -- may sign the plan (and, later, level notices)
    station             -- may send notices; its plan signature isn't enough

A signature proves who made a file and that nobody changed it. It hides
nothing: on the air (phase 3) the text stays plain and readable (97.113).
The passphrase on an exported file is different -- it protects a USB stick
that gets lost, and that file never goes on the air.

Trust: a station trusts a key because
  * you compared its fingerprint words by eye and said yes (first time), or
  * a plan signed by a key you already trust lists it.
A key that changes for a callsign you trust is never trusted by itself.

Needs python3-cryptography (it comes with Ubuntu).

File formats (JSON):
  signed:  {"format": "offgrid-signed/1", "kind": "fsp", "call": "AG7JC-2",
            "key": "<public key, base64>", "sig": "<base64>", "data": {...}}
           sig = Ed25519 over the canonical JSON of data (sorted keys,
           no spaces) prefixed with "offgrid-signed/1|<kind>|".
  sealed:  {"format": "offgrid-sealed/1", "kdf": "scrypt", "n": 32768,
            "r": 8, "p": 1, "salt": "<b64>", "nonce": "<b64>", "ct": "<b64>"}
           ct = AES-256-GCM of the signed (or plain) file's bytes.
"""

import base64
import hashlib
import json
import os
import time
from pathlib import Path

import comm_plans as cp

DIR = cp.DIR / "keys"
SIGNED = "offgrid-signed/1"
SEALED = "offgrid-sealed/1"
ROLES = ("master", "alternate", "station")
SIGNERS = ("master", "alternate")          # who may sign a plan

# 256 short, distinct words (one per byte) for reading a fingerprint out loud or by eye
WORDS = """
able aged also anchor apple arch army aunt baby back ball band bank barn base bath beach beam bean
bear bell belt bench bird blue boat body bolt bone book boot bowl brain brass brick bridge brush
buck bulb cabin cable calm camp cane cape card cart cash cave cell chain chalk chart chin chip city
clay cliff clock cloud coal coast coat code coin cold cone cook cord corn cove crab crane crew crow
cube cup dawn deck deer desk dial disk dock door dove drum duck dune dust eagle earth east echo edge
eel egg elk elm engine face farm fern ferry field fig film fire fish flag flame flint foam fog fork
fort fox frog fuel gate gear glass glove goat gold grain grape grass gull hand harbor hat hawk hill
hive hook horn horse house ice inch iron island ivy jacket jet kayak kettle key king knot lake lamp
lane leaf lemon lens lime lock log loop map maple mast meadow mesa mint moon moose moss mule nail
navy nest net north nut oak oar ocean olive orbit otter owl paddle palm panel park path peak pearl
pine pipe plain plum pond port pump quail radio raft rail rain ranch raven reef ridge river road
robin rock roof rope rose sail salt sand seal shell ship shore silk sled slope smoke snow solar
south spark spoon spruce star stone storm sun swan table tide tool torch tower trail tree trout tug
valley vine wagon wave west whale wheat wind wolf wood yard
""".split()


class KeyError_(Exception):
    """A readable problem with a key or a signed/sealed file."""


def _crypto():
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
        from cryptography.exceptions import InvalidSignature, InvalidTag
    except ImportError:
        raise KeyError_("signing needs python3-cryptography: sudo apt install python3-cryptography")
    return ed25519, serialization, AESGCM, Scrypt, InvalidSignature, InvalidTag


def b64(b):
    return base64.b64encode(b).decode()


def unb64(s, size=None):
    try:
        b = base64.b64decode(str(s or ""), validate=True)
    except (ValueError, TypeError):
        raise KeyError_("not a key (bad base64)")
    if size and len(b) != size:
        raise KeyError_(f"not a key (should be {size} bytes, got {len(b)})")
    return b


def clean_pub(s):
    """A public key as pasted/read: base64 of 32 bytes. Returns it tidy."""
    s = "".join(str(s or "").split())
    if s.startswith("offgrid-key:"):              # "offgrid-key:<CALL>:<b64>" from a .pub file
        s = s.rsplit(":", 1)[-1]
    unb64(s, 32)
    return s


# ------------------------------------------------------------ fingerprints

def fingerprint(pub):
    """Six words (and the hex they come from) to compare by eye."""
    h = hashlib.sha256(unb64(clean_pub(pub), 32)).digest()
    return " ".join(WORDS[b] for b in h[:6])


def fingerprint_hex(pub):
    h = hashlib.sha256(unb64(clean_pub(pub), 32)).hexdigest()[:16]
    return " ".join(h[i:i + 4] for i in range(0, 16, 4))


# ------------------------------------------------------------ this station's key

def _private_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name("." + path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _key_path(d=None):
    return Path(d or DIR) / "station.key"


def have_key(d=None):
    return _key_path(d).exists()


def station_key(d=None, create=True):
    """This station's private key (made the first time)."""
    ed25519, serialization, *_ = _crypto()
    p = _key_path(d)
    if p.exists():
        raw = p.read_bytes()
        if len(raw) != 32:
            raise KeyError_(f"{p} isn't a station key")
        return ed25519.Ed25519PrivateKey.from_private_bytes(raw)
    if not create:
        return None
    k = ed25519.Ed25519PrivateKey.generate()
    _private_write(p, k.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                      serialization.NoEncryption()))
    return k


def public_of(priv):
    _ed, serialization, *_ = _crypto()
    return b64(priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def station_pub(d=None, create=True):
    k = station_key(d, create=create)
    return public_of(k) if k else ""


def new_key(d=None):
    """Replace this station's key (lost/compromised). The old one is kept as
    station.key.old-<time> so nothing is lost by accident."""
    p = _key_path(d)
    if p.exists():
        os.replace(p, p.with_name(f"station.key.old-{int(time.time())}"))
    return station_pub(d)


def pub_file_text(call, pub):
    return f"offgrid-key:{call.upper()}:{clean_pub(pub)}\n"


def read_pub_file(text):
    """(call, pub) from a .pub file's text or a pasted line."""
    t = "".join(str(text or "").split())
    if t.startswith("offgrid-key:"):
        parts = t.split(":")
        if len(parts) == 3:
            return parts[1].upper(), clean_pub(parts[2])
    return "", clean_pub(t)


# ------------------------------------------------------------ signing

def _canon(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _msg(kind, data):
    return f"{SIGNED}|{kind}|".encode() + _canon(data)


def sign(kind, data, call, d=None):
    """A signed envelope (dict) for data, by this station."""
    k = station_key(d)
    return {"format": SIGNED, "kind": kind, "call": call.upper(), "key": public_of(k),
            "sig": b64(k.sign(_msg(kind, data))), "data": data}


def check(env):
    """The envelope's signature is good (says nothing about whether you
    trust the key). Raises KeyError_ if not."""
    ed25519, _s, _a, _k, InvalidSignature, _t = _crypto()
    if not isinstance(env, dict) or env.get("format") != SIGNED:
        raise KeyError_("not a signed file")
    pub = ed25519.Ed25519PublicKey.from_public_bytes(unb64(env.get("key"), 32))
    try:
        pub.verify(unb64(env.get("sig"), 64), _msg(str(env.get("kind")), env.get("data")))
    except InvalidSignature:
        raise KeyError_("the signature doesn't match -- the file was changed after it was signed, or it's damaged")
    return True


def sign_detached(kind, data, d=None):
    """Just the signature (base64), for text that travels on its own (notices)."""
    return b64(station_key(d).sign(_msg(kind, data)))


def verify_detached(pub, kind, data, sig):
    ed25519, _s, _a, _k, InvalidSignature, _t = _crypto()
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(unb64(pub, 32)).verify(unb64(sig, 64), _msg(kind, data))
        return True
    except (InvalidSignature, KeyError_):
        return False


# ------------------------------------------------------------ passphrase (files at rest only)

def _kdf(passphrase, salt, n=2 ** 15, r=8, p=1):
    *_x, Scrypt, _i, _t = _crypto()
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(passphrase.encode())


def seal(data_bytes, passphrase):
    _e, _s, AESGCM, *_ = _crypto()
    if len(passphrase or "") < 8:
        raise KeyError_("use a passphrase of at least 8 characters")
    salt, nonce = os.urandom(16), os.urandom(12)
    ct = AESGCM(_kdf(passphrase, salt)).encrypt(nonce, data_bytes, SEALED.encode())
    return {"format": SEALED, "kdf": "scrypt", "n": 2 ** 15, "r": 8, "p": 1,
            "salt": b64(salt), "nonce": b64(nonce), "ct": b64(ct)}


def unseal(obj, passphrase):
    _e, _s, AESGCM, _k, _i, InvalidTag = _crypto()
    try:
        n, r, p = int(obj["n"]), int(obj["r"]), int(obj["p"])
        if not (2 ** 10 <= n <= 2 ** 20 and r <= 32 and p <= 16):
            raise KeyError_("this file asks for odd unlock settings -- not opened")
        key = _kdf(passphrase or "", unb64(obj["salt"]), n, r, p)
        return AESGCM(key).decrypt(unb64(obj["nonce"], 12), unb64(obj["ct"]), SEALED.encode())
    except InvalidTag:
        raise KeyError_("wrong passphrase (or the file is damaged)")
    except (KeyError, TypeError, ValueError):
        raise KeyError_("not a sealed file")


def is_sealed(obj):
    return isinstance(obj, dict) and obj.get("format") == SEALED


def is_signed(obj):
    return isinstance(obj, dict) and obj.get("format") == SIGNED


# ------------------------------------------------------------ trust

def _trust_path(d=None):
    return Path(d or DIR) / "trusted.json"


def trusted(d=None):
    """{CALL: {pub, role, how, at}}"""
    try:
        t = json.loads(_trust_path(d).read_text())
        return t if isinstance(t, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_trust(t, d=None):
    _private_write(_trust_path(d), json.dumps(t, indent=1))


def trust(call, pub, role, how, d=None):
    t = trusted(d)
    t[call.upper()] = {"pub": clean_pub(pub), "role": role if role in ROLES else "station", "how": how,
                       "at": int(time.time())}
    _save_trust(t, d)


def forget(call, d=None):
    t = trusted(d)
    t.pop(call.upper(), None)
    _save_trust(t, d)


def standing(call, pub, d=None, my_call="", my_pub=""):
    """How a key stands here:
       ('mine', role) this station's own key
       ('trusted', role) known for that callsign
       ('changed', old_role) that callsign is known with a DIFFERENT key
       ('unknown', None)"""
    call = (call or "").upper()
    if my_pub and clean_pub(pub) == my_pub:
        return "mine", None
    t = trusted(d).get(call)
    if not t:
        return "unknown", None
    if t["pub"] == clean_pub(pub):
        return "trusted", t["role"]
    return "changed", t["role"]


def trust_from_plan(plan, signer_call, d=None):
    """After you Use a plan signed by a trusted master/alternate: take its
    key list. Keys already trusted by fingerprint keep that; a callsign whose
    key the plan changes is updated (the signer vouches for it).
    Returns the calls added or changed."""
    t = trusted(d)
    how = f"plan {plan['name']} v{plan['version']} signed by {signer_call}"
    changed = []
    for k in plan.get("keys") or []:
        c, pub, role = k["call"].upper(), k["pub"], k["role"]
        cur = t.get(c)
        if cur and cur["pub"] == pub and cur["role"] == role:
            continue
        t[c] = {"pub": pub, "role": role, "how": how, "at": int(time.time())}
        changed.append(c)
    _save_trust(t, d)
    return changed


def role_in_plan(plan, call, pub):
    """The role the plan gives this callsign + key, or None."""
    for k in (plan or {}).get("keys") or []:
        if k["call"].upper() == (call or "").upper() and k["pub"] == clean_pub(pub):
            return k["role"]
    return None
