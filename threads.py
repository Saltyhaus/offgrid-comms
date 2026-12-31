"""
Conversations on the Messages tab: home, each field station, and each
outside contact (sam, Casey, an address you wrote to) -- the way a
phone's messages app lists them.

A station thread holds what we sent "to:" it (relayed by home) and what
it sent us via home. A contact thread holds our emails/texts to that
contact, home's answers about them ("outside: <seq> sent") and the
contact's replies. Everything else is in home's thread.
"""

CONTACT = "@"          # contact thread keys: "@sam", "@desk@example.org"
OUTSIDE_TYPES = ("email", "sms", "contact")     # our requests to home about a contact


_ALIASES = {}          # address (lower) -> the name you saved it as (outside_field.Store.aliases)


def set_aliases(aliases):
    """Addresses you saved as contacts: their conversation is the name's, old messages included."""
    _ALIASES.clear()
    _ALIASES.update({" ".join(str(k).split()).lower(): " ".join(str(v).split())
                     for k, v in (aliases or {}).items() if str(v).strip()})


def contact_key(name):
    n = " ".join(str(name or "").split()).lower()
    for _ in range(6):                   # an address or old name, through renames, to the name now
        nxt = _ALIASES.get(n, n).lower()
        if nxt == n:
            break
        n = nxt
    return CONTACT + n


def is_contact(key):
    return str(key).startswith(CONTACT)


def out_name(x):
    """Who our email/text is for, as its conversation knows it: the name it was saved
    as (a new address written to with "Save as contact"), else the address/contact."""
    return " ".join(str(x.get("save-as") or "").split()) or x.get("to")


def outside_seqs(chat):
    """{seq: contact key} for our email/text requests."""
    out = {}
    for x in chat:
        if x.get("direction") == "out" and x.get("type") in OUTSIDE_TYPES and x.get("to"):
            try:
                out[int(x.get("seq") or 0)] = contact_key(out_name(x))
            except ValueError:
                pass
    return out


def thread_key(x, home, stations, seqs=None):
    """Which conversation a message belongs to (upper-case call, or '@name')."""
    home = home.upper()
    calls = {c.upper() for c in stations} | {home}
    if x.get("direction") == "out":
        if x.get("type") in OUTSIDE_TYPES and x.get("to"):
            return contact_key(out_name(x))
        key = (x.get("to") or home).upper()
        return key if key in calls else home
    if x.get("outside-from"):
        return contact_key(x["outside-from"])
    v = (x.get("outside") or "").split()
    if seqs and len(v) == 2 and v[0].isdigit() and int(v[0]) in seqs:
        return seqs[int(v[0])]
    if x.get("type") != "reply":
        # from one of our stations, relayed by home or straight to us
        key = (x.get("callsign") or home).upper()
        return key if key in calls else home
    return home


def preview(x, limit=70):
    raw = str(x.get("body") or "")
    if "OFFGRID-FILE 1" in raw:
        import attachments
        raw = attachments.summary(raw)
    for mark, icon in (("OFFGRID-NOTICE 1", "📣 "), ("OFFGRID-PLAN 1", ""), ("OFFGRID-PACE 1", "")):
        i = raw.find(mark)
        if i > 0:
            raw = icon + raw[:i].strip()
            break
    body = " ".join(raw.split())
    if x.get("direction") == "out":
        body = "You: " + body
    return body[:limit - 1] + "…" if len(body) > limit else body


def build(chat, home, stations, contacts=(), names=None):
    """[{key, title, kind, note, last}] -- home first, then stations, then
    contacts; within stations and contacts, most recent first. A thread
    with no messages still shows (so you can start one). names: your own
    names for stations ({"AG7JC-2": "MSI"}) -- shown, callsign underneath."""
    nick = {str(k).upper(): v for k, v in (names or {}).items() if str(v).strip()}
    home_u = home.upper()
    seqs = outside_seqs(chat)
    last = {}
    for x in chat:
        k = thread_key(x, home, stations, seqs)
        if k not in last or x["time"] >= last[k]["time"]:
            last[k] = x
    rows = [{"key": home_u, "title": "HOME", "kind": "home",
             "note": home_u if home_u != "HOME" else "not set up -- Systems > Station > Set up…",
             "last": last.get(home_u)}]
    st = []
    for s in stations:
        k = s.upper()
        if k != home_u:
            st.append({"key": k, "title": nick.get(k, k), "kind": "station",
                       "note": k if k in nick else "Station", "last": last.get(k)})
    names = {contact_key(c): " ".join(str(c).split()) for c in contacts}
    for k, x in last.items():
        if is_contact(k) and k not in names:
            names[k] = (out_name(x) if x.get("direction") == "out" else x.get("outside-from")) or k[1:]
    ct = []
    for k, title in names.items():
        x = last.get(k)
        kinds = "Text" if x and x.get("type") == "sms" else "Email"
        ct.append({"key": k, "title": title, "kind": "contact", "note": kinds, "last": x})

    def recent(r):
        return (r["last"] is None, -(r["last"]["time"].timestamp() if r["last"] else 0))
    return rows + sorted(st, key=recent) + sorted(ct, key=recent)
