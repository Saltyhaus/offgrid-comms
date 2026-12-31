"""
Who may answer as home on an encrypted link (Dec 21).

A stand-in answers calls to home's callsign (standin.py, connector -A), but
it can only answer with its OWN Mercury key: home's private key never leaves
home. Mercury's Noise_KK needs the caller to name the answering station's key
before it calls, so a station calling AG7JC with home's key gets "wrong key"
from a stand-in, and the link dies -- encrypted-only mail stays held, and in
MIXED nothing at all gets through.

Mercury reads peers/<CALL>.pub afresh for every call, so the fix lives here,
with no change to Mercury and no notice needed:

  * home's callsign may be answered by home's own key, or by the key of a
    station allowed to stand in (standin.may_stand_in) -- keys this station
    already trusts under their own callsigns;
  * when a link with home's callsign fails its handshake (the far end hung up
    during it, or Mercury says the key was wrong), peers/<HOME>.pub becomes
    the next of those keys, and the connector's next call tries it;
  * when a link with home's callsign comes up encrypted, the fingerprint says
    who really answered: home itself, or "AG7JC-4 answering as AG7JC".

Both ways it heals itself: home back on the air and the next failed handshake
turns the key back to home's. Nothing ever falls back to the clear, and only
a station holding one of the accepted private keys can pass.

Home's own key is kept at keys/mercury/home/<HOME>.pub (a copy taken the
first time the key is changed here), so it's never lost to a rotation.
"""

import os
import time
from pathlib import Path

import mercury_crypto as mcr
import standin


def own_dir(d=None):
    return mcr.key_dir(d) / "home"


def _read(path):
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return data if len(data) == mcr.KEYLEN else None


def _write(path, pub):
    """Atomically: Mercury may read peers/ at any moment."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(bytes(pub))
    os.replace(tmp, p)


def _standins(mc, d=None):
    """[(call, pub)]: stations allowed to stand in, with a key here, never this one or home."""
    me = (mc.get("mycall") or "").upper()
    home = standin.home_call(mc)
    out = []
    for call, pub, _fp in mcr.peers(d):
        if call in (me, home) or not standin.may_stand_in(mc, call):
            continue
        out.append((call, pub))
    return out


def home_own(mc, d=None):
    """Home's own key: the kept copy, else what peers/<HOME>.pub holds now (copied
    to keep) -- unless that's a stand-in's key, when home's isn't known here."""
    home = standin.home_call(mc)
    kept = own_dir(d) / mcr.pub_file_name(home)
    pub = _read(kept)
    if pub:
        return pub
    cur = _read(mcr.peers_dir(d) / mcr.pub_file_name(home))
    if not cur or any(cur == p for _c, p in _standins(mc, d)):
        return None
    _write(kept, cur)
    return cur


def candidates(mc, d=None):
    """[(call, pub)] that may answer as home, home's own key first."""
    home = standin.home_call(mc)
    out = []
    own = home_own(mc, d)
    if own:
        out.append((home, own))
    out += [(c, p) for c, p in _standins(mc, d) if not own or p != own]
    return out


def applies(mc, cfg=None):
    """Only on a field station, with encryption on, that isn't itself answering as home."""
    if standin.acting(mc):
        return False
    me = (mc.get("mycall") or "").upper()
    if not me or me == standin.home_call(mc):
        return False
    if cfg is not None and mcr.settings(cfg)["mode"] == "off":
        return False
    return True


def current(mc, d=None):
    """Whose key peers/<HOME>.pub holds now (a call from candidates), or None."""
    cur = _read(mcr.peers_dir(d) / mcr.pub_file_name(standin.home_call(mc)))
    for call, pub in candidates(mc, d):
        if pub == cur:
            return call
    return None


def _state_path(d=None):
    return own_dir(d) / "search.json"


def _state(d=None):
    import json
    try:
        st = json.loads(_state_path(d).read_text())
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(st, d=None):
    import json
    p = _state_path(d)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(st))
    os.replace(tmp, p)


def last_answered(d=None):
    """The stand-in that last answered as home here (kept across restarts), or None."""
    return _state(d).get("last") or None


def order(mc, prefer=(), d=None):
    """[(call, pub)] in the order to try: home's own key, then the stand-ins most
    likely to be answering -- the one that answered last, then PREFER (a signed
    claim, a station seen passing mail on lately) -- then the rest."""
    cands = candidates(mc, d)
    home = standin.home_call(mc)
    by = dict(cands)
    first = [c for c, _p in cands if c == home]
    want = []
    for c in [last_answered(d)] + [x.upper() for x in prefer or () if x]:
        if c and c in by and c != home and c not in want:
            want.append(c)
    rest = [c for c, _p in cands if c != home and c not in want]
    return [(c, by[c]) for c in first + want + rest]


def try_next(mc, d=None, prefer=()):
    """The handshake with home's callsign failed: put the next accepted key in
    peers/<HOME>.pub for the next call. Keys tried since the last good link are
    remembered, so a search goes through each once -- home's key first, then the
    likeliest stand-in (order). -> the call whose key it is, or None when there's
    nothing else to try."""
    cands = order(mc, prefer, d)
    if len(cands) < 2:
        return None
    now = current(mc, d)
    st = _state(d)
    tried = [c for c in st.get("tried") or [] if c in dict(cands)]
    if now and now not in tried:
        tried.append(now)
    left = [(c, p) for c, p in cands if c not in tried]
    if not left:                              # every key tried: start the round again
        tried = [now] if now else []
        left = [(c, p) for c, p in cands if c not in tried]
    call, pub = left[0]
    _write(mcr.peers_dir(d) / mcr.pub_file_name(standin.home_call(mc)), pub)
    st["tried"] = tried
    st["tried_at"] = time.time()
    _save_state(st, d)
    return call


def recently_tried(d=None, now=None):
    """Keys whose handshake with home's callsign failed in the search still going (since the last good
    link, within a stand-in's lease): a restart mid-search mustn't go back to one of them."""
    st = _state(d)
    if (now or time.time()) - (st.get("tried_at") or 0) > standin.LEASE_S:
        return []
    return [c for c in st.get("tried") or [] if c]


def use_likeliest(mc, prefer=(), d=None):
    """Before an encrypted call to home's callsign (MIXED, clear unless needed): a station that said it is
    answering as home (PREFER: a signed claim, a station passing mail on lately) gets its key put in
    peers/<HOME>.pub first, so the call works the first time. -> the call whose key is there now, or
    None. With no such station, nothing changes."""
    by = dict(candidates(mc, d))
    home = standin.home_call(mc)
    tried = recently_tried(d)                 # Dec 22: HF restarted mid-search went back to -4's failed key
    for c in [x.upper() for x in prefer or () if x]:
        if c in by and c != home and c not in tried:
            if current(mc, d) != c:
                _write(mcr.peers_dir(d) / mcr.pub_file_name(home), by[c])
            return c
    return current(mc, d)


def answered(mc, call, d=None):
    """A link with home's callsign came up encrypted with CALL's key: the search is
    over, and a stand-in is remembered to try first next time."""
    st = _state(d)
    st["tried"] = []
    if call and call != standin.home_call(mc):
        st["last"] = call
    elif call:
        st["home_at"] = time.time()           # home itself, on its own key: on the air (Dec 22)
    _save_state(st, d)


def home_answered_at(d=None):
    """When home's callsign last came up encrypted with home's OWN key (epoch, 0 if never): proof
    that home itself is on the air, as good as a message from it -- a stand-in can't make that key.
    Dec 22: home answered -2 and -3 that way after -4 handed back unannounced, and both still
    showed -4 standing in (and called with its key first) for the rest of the day."""
    try:
        return float(_state(d).get("home_at") or 0)
    except (TypeError, ValueError):
        return 0.0


def restore(mc, d=None):
    """Home's own key back in peers/<HOME>.pub (hand back, home heard). -> True if it changed."""
    own = home_own(mc, d)
    path = mcr.peers_dir(d) / mcr.pub_file_name(standin.home_call(mc))
    if not own or _read(path) == own:
        return False
    _write(path, own)
    return True


def answered_by(mc, fp, d=None):
    """Who answered as home, from the link's fingerprint (Mercury's log): a call
    from candidates, or None for a key that isn't one of them."""
    want = mcr.fingerprint_text(fp)
    for call, pub in candidates(mc, d):
        if mcr.fingerprint(pub) == want:
            return call
    return None


def note_key_change(call, pub, d=None):
    """A key for CALL was added by hand: if it's home's, the kept copy follows."""
    kept = own_dir(d) / mcr.pub_file_name(call)
    if kept.exists():
        _write(kept, pub)


def forget(call, d=None):
    try:
        (own_dir(d) / mcr.pub_file_name(call)).unlink()
    except OSError:
        pass
