"""
Shack in a box: a field station answering as home while home is down.

"Take over as AG7JC" (Systems > Relay) is a deliberate switch, for when the
shack is off the air and someone has to be the hub:

  * the connector also answers to home's callsign (-A AG7JC, which Mercury
    takes as a MYCALL secondary), so stations calling home reach this one
    without changing anything on their side; calls this station makes still
    go out under its own callsign;
  * mail a station sends to another station "via home" is passed on, as home
    would (the relay rules still apply: one hop, relayed_by added);
  * mail for home itself -- reports, notice copies for HF Desk, email/text
    for the outside -- is held, in the outbox for home, with relayed_by
    added; home is left off the connector's call list while this station
    stands in, so it waits there until "Hand back";
  * this station's own messages to other stations go direct.

It never stops the home repeater or touches anything at the shack. Hand back
and home is called again; what was held goes out the next time mail runs.

Only one station should stand in at a time: a signed "home" notice tells the
others who is answering as home, and the take-over warns if home was heard
from recently.

Seen from the other stations (home_state, Dec 2026): a stand-in's claim counts
only when it's signed by a trusted key and comes from a station allowed to
stand in (the Stations list, or mercury.standin_ok). Anything heard from home
itself after the claim -- not passed on by anyone -- means home is back.
Anything heard from the stand-in (its own mail or mail it relayed) renews the
claim; nothing for 6 hours and it has lapsed: shown as "not confirmed", and the
next exchange with home's callsign settles it. A station that was off and
missed the notices comes right on its first exchange.

The stand-in itself hands back on its own when it hears home: two stations
answering as home split the mail between them.

With encryption on (Dec 21): a stand-in can't answer with home's Mercury key --
that never leaves home -- so the other stations accept, for home's callsign, the
key of any station allowed to stand in, trying the next when a handshake fails
(home_key.py). Seamless, no notice needed; the fingerprint shows who answered.

Home's mail can carry a signature (mail_sig.py; HBlinkX's hf_sync signs with
home's station key). A signed message from home's callsign counts only if the
signature is home's; an unsigned one counts by callsign until you set
mercury.home_must_sign -- then only signed ones do. Forging an unsigned one can
only make a stand-in hand back early; claims, which could divert mail, are
always signed.
"""

import shutil
from pathlib import Path

import hf_mail
import relay


def acting(mc):
    """Home's callsign while this station stands in for it, else ''."""
    return (mc.get("acting_home") or "").upper()


def home_call(mc):
    return (mc["peers"][0] if mc.get("peers") else "HOME").upper()


def connector_peers(mc):
    """Who the connector may call: everyone but home while standing in."""
    peers = hf_mail.all_peers(mc)
    h = acting(mc)
    return [p for p in peers if p != h] if h else peers


def connector_args(mc):
    h = acting(mc)
    return ["-A", h] if h else []


def holds_for_home(msg, me, home):
    """True for an incoming message meant for home itself."""
    me, home = (me or "").upper(), (home or "").upper()
    sender = (msg.get("callsign") or "").upper()
    to = (msg.get("to") or "").upper()
    if not sender or sender in (me, home):
        return False
    if msg.get("type") in ("poll", "reply", "held"):
        return False                    # a poll is answered by this session; replies come from home
    if msg.get("type") in ("email", "sms", "contact"):
        return True                     # email/text for the outside: only home can send it on -- its
        #                                 'to' is the address, not home, so it must not fall through
    return to in ("", home)


def sweep_root(mc):
    """Files sitting in the outbox root go to the connector's first peer:
    while standing in that isn't home, so move them into home's folder."""
    h = acting(mc)
    if not h:
        return 0
    out = Path(mc["outgoing_dir"]).expanduser()
    n = 0
    try:
        files = [p for p in out.iterdir() if p.is_file() and not p.name.startswith(".")]
    except OSError:
        return 0
    if files:
        d = out / h
        d.mkdir(parents=True, exist_ok=True)
        for p in files:
            shutil.move(str(p), str(d / p.name))
            n += 1
    return n


def pass_on(msgs, me, mc, log, now=None, crypto_mode=None):
    """While standing in: relay station-to-station mail and hold home's.
    Returns [(msg, to, queued_path, held)]. log is relay's relayed.json."""
    import time
    h = acting(mc)
    if not h:
        return []
    inc = Path(mc["incoming_dir"]).expanduser()
    done = []
    for m in msgs:
        name = m.get("file")
        if not name or name in log:
            continue
        to = relay.wants_relay(m, me)
        held = False
        if not to or to == h:
            if not holds_for_home(m, me, h):
                continue
            to, held = h, True
        try:
            text = (inc / name).read_text(errors="replace")
        except OSError:
            continue
        if crypto_mode is None:
            path, enc = hf_mail.queue_message(mc["outgoing_dir"], to, relay.forwarded(text, me)), False
        else:                               # Dec 20: 'encrypt: only' waits for an encrypted link, home's too
            import enc_hold
            path, enc = enc_hold.queue_onward(mc, to, relay.forwarded(text, me), crypto_mode)
        log[name] = {"to": to, "from": (m.get("callsign") or "").upper(), "queued": path.name,
                     "at": now or time.time(), **({"held": True} if held else {}),
                     **({"enc_only": True} if enc else {})}
        done.append((m, to, path, held))
    return done


def held(mc):
    """Messages waiting in home's outbox folder (what goes on Hand back)."""
    d = Path(mc["outgoing_dir"]).expanduser() / home_call(mc)
    try:
        return sorted(p for p in d.iterdir() if p.is_file() and not p.name.startswith("."))
    except OSError:
        return []


def last_from_home(msgs, home):
    """When home was last heard from (newest incoming message), or None."""
    home = (home or "").upper()
    ts = [m["time"] for m in msgs
          if m.get("time") and (m.get("type") == "reply" or (m.get("callsign") or "").upper() == home)]
    return max(ts) if ts else None


def who_label(msg, home, standing=None):
    """Who a message is from and how it came, for the message list:
    'AG7JC-2 · relayed by AG7JC-4 (standing in for AG7JC)', 'AG7JC-4 (answering as AG7JC)',
    'AG7JC-2 · direct'. standing: {HOME: CALL} -- who is answering as home now."""
    stand_for = {c.upper(): h.upper() for h, c in (standing or {}).items()}
    sender = (msg.get("callsign") or "?").upper()
    rb = (msg.get("relayed_by") or "").upper()
    s = sender
    if sender in stand_for:
        s += f" (answering as {stand_for[sender]})"
    if rb:
        s += f" · relayed by {rb}"
        if rb in stand_for:
            s += f" (standing in for {stand_for[rb]})"
        elif rb == (home or "").upper():
            s += " (home)"
    elif (msg.get("route") or "").strip().lower() == "direct":
        s += " · direct"
    return s


def who_short(msg, home, standing=None):
    """who_label, short (Console bubbles, Dec 21): 'AG7JC-2 · via AG7JC-4', 'AG7JC-4 (as AG7JC)',
    'AG7JC-2 · direct'. Who stands in for home is on the banner and in the tooltip."""
    stand_for = {c.upper(): h.upper() for h, c in (standing or {}).items()}
    sender = (msg.get("callsign") or "?").upper()
    rb = (msg.get("relayed_by") or "").upper()
    s = sender + (f" (as {stand_for[sender]})" if sender in stand_for else "")
    if rb:
        s += f" · via {rb}"
    elif (msg.get("route") or "").strip().lower() == "direct":
        s += " · direct"
    return s


def home_heard(msgs, home, since, pub=None, must_sign=False):
    """A message from home itself (not passed on by anyone) that arrived after the
    stand-in began: the shack is back on the air. -> that message, or None.
    Signed: only home's own signature counts (mail_sig)."""
    import mail_sig
    home = (home or "").upper()
    pub = pub if pub is not None else home_pub(home)
    for m in msgs:
        if (m.get("callsign") or "").upper() != home or m.get("relayed_by"):
            continue
        ok = mail_sig.check(m, pub)
        if ok is False or (ok is None and must_sign):
            continue
        t = m.get("time")
        ts = t.timestamp() if hasattr(t, "timestamp") else (t or 0)
        if ts >= (since or 0):
            return m
    return None


# ------------------------------------------------------------ who is answering as home, seen from here

LEASE_S = 6 * 3600          # a stand-in's claim lapses after this long with nothing new from it


def _ts(t):
    return t.timestamp() if hasattr(t, "timestamp") else float(t or 0)


def may_stand_in(mc, call):
    """Stations this one believes when they say they're answering as home: the field
    stations in the Stations list, narrowed by mercury.standin_ok if that's set."""
    call = (call or "").upper()
    ok = mc.get("standin_ok")
    if ok is not None:
        return call in {c.upper() for c in ok}
    return call in {c.upper() for c in mc.get("field_stations") or []}


def set_may_stand_in(mc, call, ok):
    """Tick or untick a station as allowed to stand in for home (Radio settings > Encryption,
    Dec 21). The first change turns the default -- every field station -- into an explicit
    mercury.standin_ok list, so nothing else changes."""
    call = (call or "").upper()
    cur = mc.get("standin_ok")
    if cur is None:
        cur = mc.get("field_stations") or []
    keep = {c.upper() for c in cur if c and c.upper() != call}
    if ok:
        keep.add(call)
    mc["standin_ok"] = sorted(keep)


def last_heard(msgs, call, unrelayed=False, or_relayed_by=False):
    """Newest message that arrived from this callsign (epoch), or 0. or_relayed_by: mail
    it passed on counts too (a stand-in relaying is a stand-in heard)."""
    call = (call or "").upper()
    best = 0.0
    for m in msgs or []:
        if m.get("direction") == "out":
            continue
        frm = (m.get("callsign") or "").upper() == call
        via = or_relayed_by and (m.get("relayed_by") or "").upper() == call
        if not (frm or via):
            continue
        if unrelayed and m.get("relayed_by"):
            continue
        best = max(best, _ts(m.get("time")))
    return best


def home_heard_at(msgs, home, pub=None, must_sign=False):
    """When home itself was last heard (epoch), 0 if not. A message from home's callsign
    with a signature counts only if it's home's (its own 'sent' time then); one with no
    signature counts by callsign unless must_sign (mercury.home_must_sign) -- see mail_sig."""
    import mail_sig
    home = (home or "").upper()
    best = 0.0
    for m in msgs or []:
        if m.get("direction") == "out" or m.get("relayed_by") or (m.get("callsign") or "").upper() != home:
            continue
        ok = mail_sig.check(m, pub)
        if ok is False or (ok is None and must_sign):
            continue
        t = (mail_sig.sent_at(m) if ok else None) or _ts(m.get("time"))
        best = max(best, float(t))
    return best


def home_pub(home):
    try:
        import keys
        t = keys.trusted().get((home or "").upper())
        return t["pub"] if t else None
    except Exception:          # noqa: BLE001 -- no keys yet: nothing verifies
        return None


def home_state(mc, claims, msgs, now=None, lease=LEASE_S, pub=None):
    """Who answers as home, from this station's point of view.

    claims: notices.standing_in(..., with_time=True) -> {HOME: (CALL, trust, drill, t)}
    msgs:   the inbox (hf_mail.inbox), for what was actually heard and when.

    Rules: a claim counts only when it's signed by a key we trust and comes from a
    station allowed to stand in. Anything heard from home itself (not passed on by
    anyone) after the claim means home is back. Anything heard from the stand-in
    renews its claim; nothing for LEASE_S and the claim has lapsed -- shown, not
    believed. -> {"home", "state": self|standin|lapsed|home|unknown, "who", "claimed",
    "renewed", "home_heard", "drill"}"""
    import time as _time
    now = now or _time.time()
    home = home_call(mc)
    heard = home_heard_at(msgs, home, pub if pub is not None else home_pub(home), bool(mc.get("home_must_sign")))
    out = {"home": home, "who": None, "claimed": None, "renewed": None, "home_heard": heard or None,
           "drill": False}
    if acting(mc):
        return dict(out, state="self", who=(mc.get("mycall") or "").upper(),
                    claimed=mc.get("acting_since"))
    c = (claims or {}).get(home)
    if c:
        call, trust, drill, t = c
        import notices
        if notices.trusted_enough(trust) and may_stand_in(mc, call) and not (heard and heard >= t):
            renewed = max(t, last_heard(msgs, call, or_relayed_by=True))
            state = "standin" if now - renewed <= lease else "lapsed"
            return dict(out, state=state, who=call, claimed=t, renewed=renewed, drill=bool(drill))
    return dict(out, state="home" if heard else "unknown")


def state_text(st, now=None):
    """One line for the status bar and the station screen."""
    import time as _time
    now = now or _time.time()

    def hm(t):
        return _time.strftime("%H:%M", _time.localtime(t)) if t else "?"

    def heard():
        return f"home last heard {hm(st['home_heard'])}" if st.get("home_heard") else "home not heard yet"
    s = st["state"]
    if s == "self":
        return f"You're answering as {st['home']}"
    if s == "standin":
        return f"{st['who']} standing in (claimed {hm(st['claimed'])}) · {heard()}"
    if s == "lapsed":
        return (f"Not confirmed since {hm(st['renewed'])} ({st['who']} was standing in) · {heard()} -- "
                f"the next exchange with {st['home']} settles it")
    if s == "home":
        return f"{st['home']} itself · {heard()}"
    return f"{st['home']}: not heard yet"
