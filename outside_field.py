"""
Outside mail, field side: email or text someone off the radio network
through home (see docs/outside-mail.md).

The station key (made at home with `outside_mail.py key new <CALL>`) is
pasted in once and kept in ~/.config/offgrid-comms/outside.json, readable
only by you, with the next message number and the contact names to offer.
Addresses and phone numbers stay at home; only names go over the air.
"""

import json
import os
import re
from pathlib import Path

import outside_auth as oa

PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "offgrid-comms" / "outside.json"
SMS_MAX = 420            # home's max (459) less its "-AG7JC-3 via HF" footer, with room to spare

STATUS_TEXT = {
    "queued": "⏳ queued",
    "sent": "✓ delivered to home -- waiting for its answer",
    "done": "✓✓ delivered",
    "held": "⏸ held at home for approval",
    "waiting": "⏳ waiting at home for the internet -- goes out by itself",
    "refused": "✗ refused by home",
    "changed": "✓✓ changed at home",
    "failed": "✗ home couldn't send it",
    "noanswer": "⚠ no answer from home yet",
}
NO_ANSWER_AFTER = 30 * 60      # seconds after it went out over HF


class Store:
    def __init__(self, path=None):
        self.path = Path(path or PATH)
        try:
            self.d = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.d = {}
        self.d.setdefault("contacts", [])

    @property
    def has_key(self):
        return bool(self.d.get("key"))

    def set_key(self, text):
        k = oa.clean_secret(text)
        oa._key(k)                          # raises ValueError if it's not a whole key
        self.d["key"] = k
        self.d["next_seq"] = max(int(self.d.get("next_seq") or 0), oa.first_seq())
        self.save()

    def forget_key(self):
        self.d.pop("key", None)
        self.save()

    @property
    def contacts(self):
        return list(self.d.get("contacts") or [])

    def set_contacts(self, names):
        seen, out = set(), []
        for n in names:
            n = " ".join(str(n).split())
            if n and n.lower() not in seen:
                seen.add(n.lower())
                out.append(n)
        self.d["contacts"] = out
        self.save()

    # -- your names for people (Dec 20): kept here; the address book itself is at home

    def has_contact(self, name):
        n = " ".join(str(name or "").split()).lower()
        return any(c.lower() == n for c in self.contacts)

    def forget_contact(self, name):
        """Off this station's list (home's address book keeps it; ask home to remove it there)."""
        n = " ".join(str(name or "").split()).lower()
        self.d.get("pending_save_as", {}).pop(n, None)
        self.d.get("home_names", {}).pop(n, None)
        self.d.get("contact_addr", {}).pop(n, None)
        self.d["aliases"] = {a: v for a, v in self.aliases.items() if v.lower() != n}
        self.set_contacts([c for c in self.contacts if c.lower() != n])

    def save_alias(self, name, address, kind):
        """Save an address you've written to as a contact. Home learns a new contact only from a
        message ('save-as' -- it never changes one it has): the next email/text to this name goes to
        the address with save-as, then the name works on its own."""
        name = " ".join(str(name or "").split())
        if not name:
            raise ValueError("give it a name")
        if not is_address(kind, address):
            raise ValueError("that isn't an address this station can save")
        if self.has_contact(name) and name.lower() not in self.d.get("pending_save_as", {}):
            raise ValueError(f"there's already a contact called {name}")
        self.d.setdefault("pending_save_as", {})[name.lower()] = {"to": str(address).strip(), "kind": kind}
        self.d.setdefault("aliases", {})[str(address).strip().lower()] = name
        self.d.setdefault("contact_addr", {}).setdefault(name.lower(), {})[kind] = str(address).strip()
        self.set_contacts(self.contacts + [name])

    def home_name(self, name):
        """What home calls a contact you named differently here (a rename, or home saved it under its own
        name), else None: mail to the name goes to home as this."""
        return (self.d.get("home_names") or {}).get(" ".join(str(name or "").split()).lower())

    def addresses(self, name):
        """{'email': ..., 'sms': ...} this station knows for NAME (None where it doesn't): set when you
        saved or changed it here, or home approved a change. A contact home already had keeps its
        address at home -- it doesn't come over the air."""
        n = " ".join(str(name or "").split()).lower()
        out = {"email": None, "sms": None}
        for a, v in self.aliases.items():               # oldest knowledge first ...
            if v.lower() == n:
                for k in out:
                    if is_address(k, a):
                        out[k] = a
        p = self.d.get("pending_save_as", {}).get(n)
        if p and p.get("kind") in out:
            out[p["kind"]] = p["to"]
        for k, v in (self.d.get("contact_addr", {}).get(n) or {}).items():   # ... the current one wins
            if k in out and v:
                out[k] = v
        return out

    def set_address(self, name, kind, value):
        n = " ".join(str(name or "").split()).lower()
        self.d.setdefault("contact_addr", {}).setdefault(n, {})[kind] = value
        self.save()

    def address_of(self, name):
        """The address you saved under NAME on this station, if it was saved here."""
        a = self.addresses(name)
        return a["email"] or a["sms"]

    def rename_contact(self, old, new):
        """Your name for a contact, on this station (Dec 23). Home's address book keeps its own name -- it
        never changes a contact it has -- so mail to the new name still goes to home under the old one,
        and the conversation keeps its messages."""
        old = " ".join(str(old or "").split())
        new = " ".join(str(new or "").split())
        if not new:
            raise ValueError("give it a name")
        if not self.has_contact(old):
            raise ValueError(f"{old} isn't a contact here")
        if new.lower() == old.lower():
            if new != old:                                   # only the capitals
                self.set_contacts([new if c.lower() == old.lower() else c for c in self.contacts])
            return
        if self.has_contact(new):
            raise ValueError(f"there's already a contact called {new}")
        o, n = old.lower(), new.lower()
        pend = self.d.setdefault("pending_save_as", {})
        hn = self.d.setdefault("home_names", {})
        if o in pend:                                        # home hasn't learnt it yet: it'll learn the new name
            pend[n] = pend.pop(o)
        else:
            hn[n] = hn.pop(o, None) or old                   # home knows it as the old name
        hn.pop(o, None)
        al = self.d.setdefault("aliases", {})
        for a, v in list(al.items()):
            if v.lower() == o:
                al[a] = new
        al[o] = new                                          # old messages and replies under the old name
        ca = self.d.setdefault("contact_addr", {})
        if o in ca:
            ca[n] = ca.pop(o)
        for a, v in list(al.items()):
            if a == n:                                       # never map the new name onto something else
                al.pop(a)
        self.set_contacts([new if c.lower() == o else c for c in self.contacts])

    @property
    def aliases(self):
        """{address: name} for addresses saved as contacts here (kept after home learns them, so the old
        messages to the address stay in the name's conversation)."""
        return dict(self.d.get("aliases") or {})

    def pending(self, name):
        """(address, kind) still to be taught to home for this name, or None."""
        p = self.d.get("pending_save_as", {}).get(" ".join(str(name or "").split()).lower())
        return (p["to"], p["kind"]) if p else None

    def taught(self, name):
        self.d.get("pending_save_as", {}).pop(" ".join(str(name or "").split()).lower(), None)
        self.save()

    def take_seq(self):
        """The next message number, saved as used before it's handed out."""
        seq = max(int(self.d.get("next_seq") or 0), oa.first_seq())
        self.d["next_seq"] = seq + 1
        self.save()
        return seq

    def save(self):
        oa.save_private(str(self.path), json.dumps(self.d, indent=1))

    def build(self, station, kind, to, body, subject="", save_as="", change=""):
        if not self.has_key:
            raise ValueError("no outside-mail key yet")
        if not station:
            raise ValueError("this station has no callsign yet (mercury.mycall in config.json)")
        if not str(to).strip():
            raise ValueError("pick who it's for")
        if not oa.norm_body(body):
            raise ValueError("the message is empty")
        if kind == "sms" and len(oa.norm_body(body)) > SMS_MAX:
            raise ValueError(f"a text can be {SMS_MAX} characters at most")
        seq = self.take_seq()
        text = oa.build(self.d["key"], station, seq, kind, to, body, subject=subject, change=change)
        # callsign (and save-as) headers: not part of the tag. save-as only ever
        # adds a NEW contact at home, so changing it on the way can't redirect mail
        extra = f"callsign: {station.upper()}\n"
        save_as = " ".join(str(save_as or "").split())
        if save_as and is_address(kind, to):
            extra += f"save-as: {save_as}\n"
            if save_as.lower() not in (c.lower() for c in self.contacts):
                self.set_contacts(self.contacts + [save_as])
        return text.replace(f"type: {kind}\n", f"type: {kind}\n" + extra, 1), seq


_HOME_NAME = re.compile(r'^(?:Email|Text) to (.+?)(?: "[^"]*")? sent\b')
_SAVED_AS = re.compile(r'saved as contact "([^"]+)"')


def _current_name(store, name):
    """The name a contact goes by here now: an old save-as name followed through later renames."""
    al, n, seen = store.aliases, " ".join(str(name).split()), set()
    while n.lower() in al and n.lower() not in seen:
        seen.add(n.lower())
        if al[n.lower()].lower() == n.lower():
            break
        n = al[n.lower()]
    return n


def learn_home_names(chat, store):
    """Home can save a new contact under another name than the one you typed (Dec 23: 'test outlook'
    came back as 'outlook': home already had the address), and its replies then carry home's name.
    Home's 'sent' answer names the contact as home has it -- or, for a new one, 'saved as contact "x"'
    -- so remember that name for yours: replies land in the conversation you started, and mail to
    your name goes to home as its name. An old save-as name is followed through later renames here
    (Dec 23: renaming 'test 2 outlook' split the conversation in two). -> [(home's name, yours)]
    newly learned."""
    mine = {}
    for x in chat:
        if x.get("direction") == "out" and x.get("type") in ("email", "sms") and x.get("save-as"):
            try:
                mine[int(x.get("seq") or 0)] = " ".join(str(x["save-as"]).split())
            except ValueError:
                pass
    learned = []
    hn = store.d.setdefault("home_names", {})
    changed = False
    ca = store.d.setdefault("contact_addr", {})
    for x in chat:              # an address you sent to with save-as is that contact's (Dec 24)
        if x.get("direction") == "out" and x.get("type") in ("email", "sms") and x.get("save-as"):
            kind, to = x["type"], str(x.get("to") or "").strip()
            name = _current_name(store, x["save-as"])
            if is_address(kind, to) and store.has_contact(name) and not (ca.get(name.lower()) or {}).get(kind):
                ca.setdefault(name.lower(), {})[kind] = to
                changed = True
    latest = {}                 # home's name -> (time, home's name, yours): the newest answer wins
    for x in chat:
        v = (x.get("outside") or "").split()
        if x.get("direction") == "out" or len(v) != 2 or v[1] != "sent" or not v[0].isdigit():
            continue
        name = mine.get(int(v[0]))
        body = " ".join(str(x.get("body") or "").split())
        m = _HOME_NAME.match(body)
        if not name or not m:
            continue
        saved = _SAVED_AS.search(body)
        theirs = " ".join((saved.group(1) if saved else m.group(1)).split())
        if not saved and (is_address("email", theirs) or is_address("sms", theirs)):
            continue                                    # home only echoed the address: no name in it
        t = x.get("time")
        old = latest.get(theirs.lower())
        if old is None or (t and old[0] and t >= old[0]):
            latest[theirs.lower()] = (t, theirs, name)
    renames = {}                # seq of a 'change: name=' request -> the contact it renames
    for x in chat:
        if x.get("direction") == "out" and x.get("type") == "contact" and \
                str(x.get("change") or "").startswith("name="):
            try:
                renames[int(x.get("seq") or 0)] = x.get("to") or ""
            except ValueError:
                pass
    renamed_at = {}             # contact -> when home said it renamed it
    for x in chat:
        v = (x.get("outside") or "").split()
        if x.get("direction") != "out" and len(v) == 2 and v[1] == "changed" and v[0].isdigit() \
                and int(v[0]) in renames and x.get("time"):
            k = _current_name(store, renames[int(v[0])]).lower()
            if k not in renamed_at or x["time"] > renamed_at[k]:
                renamed_at[k] = x["time"]
    for key, (_t, theirs, name0) in latest.items():
        name = _current_name(store, name0)
        if not store.has_contact(name):
            continue                                    # taken off this station: leave it off
        if _t and renamed_at.get(name.lower()) and _t <= renamed_at[name.lower()]:
            continue        # home renamed it since that answer (Dec 24: the old name kept coming back)
        if theirs.lower() == name.lower():
            if hn.pop(name.lower(), None) is not None:  # same name at home: nothing to translate
                changed = True
            continue
        if store.aliases.get(key) != name:
            store.d.setdefault("aliases", {})[key] = name
            learned.append((theirs, name))
            changed = True
        if hn.get(name.lower()) != theirs:              # mail to your name goes to home as its name
            for k in [k for k, v in hn.items() if v.lower() == key and k != name.lower()]:
                hn.pop(k)
            hn[name.lower()] = theirs
            changed = True
    have = {c.lower() for c in store.contacts}
    for k in [k for k in hn if k not in have]:          # names no longer on this station
        hn.pop(k)
        changed = True
    if changed:
        store.save()
    return learned


def apply_contact_changes(chat, store, statuses_by_seq):
    """A contact change home has approved ('outside: <seq> changed'): put the new address on this
    station's contact, so its conversation keeps mail to and from it. -> [(name, address)] applied."""
    done = []
    for x in chat:
        if x.get("direction") != "out" or x.get("type") != "contact":
            continue
        try:
            seq = int(x.get("seq") or 0)
        except ValueError:
            continue
        field, _, value = str(x.get("change") or "").partition("=")
        if statuses_by_seq.get(seq) != "changed" or field not in ("email", "sms", "name") or not value:
            continue
        name = _current_name(store, x.get("to") or "")
        if not store.has_contact(name):
            continue
        if field == "name":
            # home renamed it: mail goes to home under the new name, and its replies carry it
            hn = store.d.setdefault("home_names", {})
            want = None if value.lower() == name.lower() else value
            al = store.d.setdefault("aliases", {})
            if hn.get(name.lower()) != want or (want and al.get(value.lower()) != name):
                if want:
                    hn[name.lower()] = want
                    al[value.lower()] = name
                else:
                    hn.pop(name.lower(), None)
                done.append((name, f"'{value}' at home"))
        elif store.aliases.get(value.lower()) != name or \
                (store.d.get("contact_addr", {}).get(name.lower()) or {}).get(field) != value:
            store.d.setdefault("aliases", {})[value.lower()] = name
            store.d.setdefault("contact_addr", {}).setdefault(name.lower(), {})[field] = value
            done.append((name, value))
    if done:
        store.save()
    return done


def is_address(kind, to):
    """A real email address / +phone number rather than a contact name.
    Only owner stations may use one; home holds it for anyone else."""
    to = str(to or "").strip()
    if kind == "email":
        return bool(re.match(r"^[^@\s<>,;:\"]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$", to))
    return bool(re.match(r"^\+[1-9]\d{6,14}$", re.sub(r"[\s().-]", "", to)))


def reply_subject(subject):
    """Subject for answering an email reply: 'Re: [AG7JC-3 via HF] Arrived'
    -> 'Re: Arrived'."""
    s = " ".join(str(subject or "").split())
    while True:
        t = re.sub(r"^(re|aw|sv|fw|fwd)\s*:\s*", "", s, flags=re.I)
        t = re.sub(r"^\[[^\]]*via HF\]\s*", "", t, flags=re.I)
        if t == s:
            break
        s = t
    return f"Re: {s}" if s else ""


def from_outside(msg):
    """The contact name on an email reply home relayed over HF, else None."""
    return (msg.get("outside-from") or "").strip() or None


def statuses(messages):
    """{seq: status} from home's replies ('outside: 2954131 sent'), newest wins."""
    out = {}
    for m in sorted(messages, key=lambda m: m.get("time") or 0):
        v = (m.get("outside") or "").split()
        if len(v) == 2 and v[0].isdigit():
            out[int(v[0])] = v[1]
    return out


def status_of(msg, home_status, now=None):
    """What to show on a sent request: queued -> over HF -> home's answer,
    or 'noanswer' once it has been out NO_ANSWER_AFTER with nothing back."""
    try:
        seq = int(msg.get("seq") or 0)
    except ValueError:
        seq = 0
    st = home_status.get(seq)
    if st:
        return "done" if st == "sent" else st
    if msg.get("status") != "sent":
        return "queued"
    t = msg.get("time")
    if t is not None:
        from datetime import datetime
        age = (now or datetime.now()) - t
        if age.total_seconds() >= NO_ANSWER_AFTER:
            return "noanswer"
    return "sent"
