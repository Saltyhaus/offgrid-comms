# Relay (one hop)

A field station can hold mail for another field station and pass it on.

**Sending.** Systems > Relay > *My relay station* (e.g. AG7JC-4). A message
to another station that isn't delivered after 10 minutes offers
"No answer? Send via AG7JC" and "Send via AG7JC-4" -- whichever it isn't
already going through. Via a relay it reads "✓ delivered to AG7JC-4 ·
relaying to AG7JC-3".

**Relaying.** On the relay: Systems > Relay > *Relay for other stations*.
Anything that arrives addressed to another station (header `relay: <me>`)
is queued for that station, unchanged, with `relayed_by: <me>` added; the
connector calls it. The relay's message list shows "↪ relaying to X", then
"✓ relayed to X". With the switch off, such a message shows a
"relay it" button instead.

**Encrypted only.** A message marked "encrypt: only" is relayed only on an
encrypted link: with MIXED it waits beside the outbox until Mercury reports
the link with that station ENCRYPTED (as your own locked messages do); with
encryption OFF it stays held. Standing in, the same goes for mail held for
home. Home holds such mail the same way.

**One hop, on purpose.** Never relayed twice (`relayed_by` present), never
to the relay itself or back to the sender, and only to another station --
never on to home. Mail for home goes to home.

## Shack in a box: answering as home

When the shack is off the air, one field station can stand in for it:
Systems > Relay > **Take over as AG7JC…**. It is a deliberate switch, one
station at a time, and it never touches the home repeater.

- **Calls to home reach it.** The connector is started with `-A AG7JC`
  (needs the connector patch); Mercury 1.9.25 takes that as a MYCALL
  secondary. Nobody else changes anything. Calls the stand-in makes still go
  out as its own callsign.
- **Station mail is passed on** as home would: anything "to: AG7JC-4" that
  came "via home" is queued for AG7JC-4 with `relayed_by` added.
- **Mail for home is held**, with `relayed_by` added, in the outbox for home
  (reports, HF Desk copies, email/text for the outside). Home is left off the
  connector's call list meanwhile, so it waits there.
- **Its own messages** to stations go direct (there is no home to go via).
- **You pick who is told**: the take-over dialog lists the field stations,
  all ticked, and has a note box ("shack has no power, back by 18:00"). A
  signed `home` notice with the note goes to each one ticked, direct; their
  banner shows it. Untick everyone and nobody is told.
- **The take-over warns** when home was heard from in the last 6 hours, or
  another station said it is already standing in.
- **Hand back**: home is on the call list again, the held mail goes the next
  time mail runs, and a "handed back" notice goes to the stations and home --
  the same picker and note, with home's copy (for HF Desk) as one of the ticks.
- **Home back on the air?** If a message from home itself arrives while this
  station stands in, it asks once whether to hand back: two stations
  answering as home step on each other.
- **Take over and Hand back take effect at once** (patch 89): the connector
  restarts with the new callsigns without restarting the app.

### Who a message is from, and how it came

The message list says it under the sender:

- `AG7JC-2 · direct` -- sent straight to this station
- `AG7JC-2 · relayed by AG7JC (home)` -- passed on by home
- `AG7JC-2 · relayed by AG7JC-4 (standing in for AG7JC)` -- passed on by a stand-in
- `AG7JC-4 (answering as AG7JC)` -- from the station standing in for home

(Who is standing in comes from the signed `home` notices.)

Feature switch: Systems > Features > Relay.
