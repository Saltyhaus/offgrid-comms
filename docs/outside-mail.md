# Outside mail: email and SMS from the field over HF

A field station (OffGrid Comms, AG7JC-2/-3/-4…) can send an email or a text
message to someone off the radio network. The request goes over HF to home
like any other HF mail, home checks it, sends it on, and answers over HF
with what happened.

```
OffGrid (field)                       home (hamshack: hf_sync -> outside_mail)
---------------                       ----------------------------------------
compose: to "sam", text      HF       check tag + message number
sign with the station key  ------->   look "sam" up in the address book
                                      send: SMTP email / SMS gateway phone
show sent/held/refused     <-------   status reply: "outside: 2954131 sent"
```

## Rules

- **Per-message tag, not a password.** Each station has its own secret,
  made once at home and pasted into OffGrid once. Each request carries a
  message number and a 10-character tag computed from the station, number,
  kind, recipient, subject and text. Copying it off the air gets you
  nothing: it can't be reused (home refuses a number it has seen) or changed
  (any edit breaks the tag). Nothing is hidden; the text stays readable.
- **Address book only.** `to:` is a contact *name* (`sam`), never an
  address, so addresses and phone numbers never go over the air. A name
  that isn't in the address book, or a station not allowed to use that
  contact, is **held** for the owner to approve, never sent.
- **Real addresses from owner stations.** A station listed in
  `owner_stations` may put a real address in `to:` (`someone@example.com`,
  `+16195550100`), like a Winlink alias -- for an emergency or someone you
  just met. Home sends it at once and emails the owner a copy; at most
  `new_address_per_day` (3) new addresses a day per station, more are held.
  The address goes over the air. An optional `save-as: <name>` header (not
  part of the tag) adds it to the address book as a new contact; it never
  changes a contact that exists. A reply from that exact address is relayed
  back like any contact's.
- **Limits.** Per-station rate limit (default 10 an hour), body length
  (2000), and home sends at most 6 status replies an hour to one station
  (replies key the transmitter).
- **Asking again is safe.** If a station never hears home's answer, it can
  send the very same request again (same number, same tag; OffGrid's "Ask
  home again", offered after 30 minutes with no answer). Home recognises
  the number and repeats its earlier answer -- it never sends the email or
  text twice. A request home *failed* to send is simply tried again. These
  repeats count toward the 6 replies an hour, so a recording played back
  over and over can't key home's radio more than that. Stations without a
  key get no reply.

## Request (field -> home)

A normal HF mail file in the outbox to home:

```
type: email                 (or sms)
to: sam
subject: Arrived            (email only, optional)
seq: 2954131
auth: AG7JC-3 2954131 K7QF2MX9AB

Made camp at the lake, all good.
```

Tag: `base32(HMAC-SHA256(key, canonical))[:10]` where `canonical` is these
lines joined with `\n`:

```
OUTSIDE1
<STATION, uppercase>
<seq>
<email|sms>
<to, whitespace collapsed, lowercase>
<subject, whitespace collapsed; empty for sms>
<body: CRLF->LF, trailing spaces trimmed per line, blank lines trimmed at both ends>
```

The key is 20 random bytes, written as base32 (32 characters, shown in
groups of 4; dashes, spaces and case are ignored when pasted).

Message numbers only have to go up. A new install starts at "minutes since
1970", so a reinstall never reuses an old number.

`outside_auth.py` implements all of this and is shared, unchanged, by both
ends.

## Status reply (home -> field)

```
type: reply
callsign: AG7JC-3
outside: 2954131 sent         (sent | held | refused | failed)

Email to sam "Arrived" sent.
```

OffGrid marks the message with the status and shows the text in the chat
with home.

## Email replies (outside -> field)

Emails go out from home's reply mailbox (`hf@example.org`) with that as
Reply-To, and a Message-ID like `<hf.ag7jc-3.2954131.<token>@example.org>`.
The token is an HMAC of station and message number with a secret that
never leaves home (`/var/lib/outside-mail/reply.key`) and never goes over
the air. A timer at home reads the mailbox every 2 minutes (read-only) and
relays a reply to the station only if:

1. its In-Reply-To/References carry a valid token (that also names the station),
2. the sender's address is an address-book contact the station may use,
3. the top `Authentication-Results` (home's mail server) says DMARC, or
   DKIM/SPF aligned with the From domain, passed (`replies.require_auth`),
4. the station has had fewer than `replies.per_hour` (4) this hour,
5. it isn't an auto-reply, bounce or list mail.

2-4 failing = held for the owner (`approve in-<n>`); 1 or 5 = logged only.
Quoted text and signatures are cut; at most `replies.max_chars` (500) go.
Only the contact's name goes over the air, never the address.

```
type: reply
callsign: AG7JC-3
outside-from: sam
outside-kind: email
outside-re: 2954131
outside-subject: Re: [AG7JC-3 via HF] Arrived

Glad you made it! Call when you're back.
```

OffGrid shows it in the chat with home as "✉ sam · email via AG7JC";
long-press / right-click offers "Reply to sam" (a new signed request, as
usual).

## Home configuration (what a dashboard edits)

All under `/etc/outside-mail/`, readable only by the user hf_sync runs as:

| file | holds |
|---|---|
| `config.json` | `enabled`; `email` {`enabled`, `smtp_host`, `smtp_port` (465 TLS / 587 STARTTLS), `smtp_user`, `from`, `reply_to`, `subject_prefix`, `footer`, `footer_replies`}; `replies` {`enabled`, `address`, `imap_host`, `imap_port`, `imap_user`, `folder`, `max_chars`, `per_hour`, `require_auth`, `auth_server`}; `outbox_dir`; `sms` {`enabled`, `provider` (`android-sms-gateway`), `url`, `user`, `max_chars`, `footer`}; `owner_stations`; `new_address_per_day`; `copy_direct_to_owner`; `rate_per_hour`; `notify_email`; `max_body` |
| `secrets.env` | `SMTP_PASSWORD=` (also used for IMAP), `IMAP_PASSWORD=` (optional), `SMS_PASSWORD=` |
| `keys.json` | `{"AG7JC-3": "<base32 key>", …}` |
| `addressbook.json` | `{"contacts": {"sam": {"email": "…", "sms": "+1619…"}}, "stations": {"AG7JC-4": ["alex"]}}` (a station not listed may use every contact) |

State in `/var/lib/outside-mail/`: `state.json` (last message number per
station, rate-limit windows, the last 200 answers per station for repeats,
the last mailbox message looked at), `reply.key`,
`log.jsonl` (one line per request), `held/`.

Command line: `outside_mail.py key new AG7JC-3`, `key list`, `held`,
`approve <id>`, `drop <id>`, `test-email <contact> [--station CALL]`,
`replies [--check]` (the timer runs `replies`).

## Field configuration

`~/.config/offgrid-comms/outside.json` (mode 600): the station key, the next
message number, and the contact names this station shows in its picker
(names only; the addresses live at home).

## Not yet

- Replies to SMS (needs the gateway phone).
- SMS: waiting on the gateway phone; the sender is written for the Android
  "SMS Gateway" app's local server and must be checked against its API.
