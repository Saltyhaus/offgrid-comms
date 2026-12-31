# 5. Plan & Nets

![Plan & Nets: the next net with its countdown, today's nets and the plans that are on](../screenshots/plan.png)

Plan & Nets is the station's schedule and its plan for when things go wrong: the next net,
the nets coming up today, your comm plans, the PACE list, and the security plan with its
alert levels.

## The next net

The top card counts down to the next net of the plans that are on: its name, frequency, mode,
and when it starts.

- **TUNE TO IT**: sets the radio's frequency and mode. JS8 and FT8 nets open JS8Call or
  WSJT-X through *Other apps*. A VHF net tunes the UV-PRO.
- **REMIND ME**: a reminder before it starts (the plan says how long before, 15 minutes by
  default). The reminder stays on screen with **Later** and **Go now**.
- **CHECK IN**: a check-in to home.

**TODAY** lists the day's nets: the next one, the ones later, and what's on now. The next net
also shows in the status strip, with a bell.

## Comm plans

A comm plan is a list of nets with their times, plus message templates. *Plans…* (on the NETS
card) opens them:

- **Import…** reads a plan file, from someone else or a regional net schedule. It keeps its
  author and license. Plans come in **switched off**, so nothing changes until you turn one on.
- **Export…** writes a plan to share. **New** makes your own.
- **Edit**: the nets (name, frequency, mode, days and times in UTC, groups) and templates. A
  net can be set to count only from a raised level up ("2 only at a raised level").
- **Share…**: **Send over HF** to the stations you pick (relayed by home, plain readable text),
  or **File…**.

A shared plan arrives in Messages as **📋 Comm plan … v2** with **Look…**, and waits under
**Received** in the Plans window. Nothing is used by itself. **Look** shows how it compares with
yours (new, newer, same or older), then **Use**, **Ignore** or **Later**.

## PACE

Your ordered list of how to get a message through:

- **P**rimary, e.g. HF mail to home.
- **A**lternate, e.g. email or text through home.
- **C**ontingency, e.g. JS8Call or Winlink P2P.
- **E**mergency, e.g. a personal locator beacon.

Each step can have a button that opens a conversation, opens an app on a frequency
(`js8call 7.078`), or goes to a plan's next net. Share it like a plan.

## The security plan

A security plan says ahead of time what each alert level means for your group: what's
happening, where to go, what to bring, when to check in, and which EMCON fits. It's for a family
plan, a club or an ARES group. Switch it on or off with *Systems → Setup → Features →
Security plan*.

### Levels

There are always three levels. What they're called comes from the plan:

| preset | 1 | 2 | 3 |
|---|---|---|---|
| MARSEC | MARSEC 1 | MARSEC 2 | MARSEC 3 |
| ARES-style | Standby | Alert | Activated |
| Plain | Normal | Elevated | High |
| Custom | your names and colours | | |

Each station has two of them:
- **the level**: the plan's, for the whole group;
- **my status**: this station's own situation on the same scale. 3 means *in a hot zone*.

A change **suggests** an EMCON: the tighter of what the level and your status call for. Nothing
switches by itself. The banner under the status strip shows while the level or your status is
above 1, or during a drill. Tap it for what that level means.

**Drill** marks everything as practice: notices say **DRILL** instead of **REAL**.

### Making or getting a plan

- **Start my own** in the setup window, or *Plans → New*: MARSEC, ARES-style, Plain, or three
  names of your own. Then fill in what each level means, the rally points, contacts and nets.
- **From home**: in a station kit, or home's `.fsp` file on a USB stick.

A plan file holds private details (places, people, phone numbers). OffGrid keeps it readable
only by you (mode 600). An exported `.fsp` is **signed** by your station key and **locked**
with a passphrase. Locked files go by USB or disk only, **never over the air**.

### Keys

Each station has its own key pair, made on that computer the first time it's needed. The
private part never leaves it.

- *Systems → Setup → Station → Station key* shows its **six words**, copies the public key, or
  saves `CALL.pub` for a USB stick.
- The plan carries the public keys of the stations on it: the **master** (the station that
  signs the plan), **alternates** and **stations**.
- Importing a plan:
  - *Verified*: it's signed by a key you trust.
  - *Doesn't know this key yet*: **Check the key…** and compare the six words, once.
  - *Key changed*: that callsign's key isn't the one you trusted, so check the words before
    anything else.
  - A plan changed after signing is refused.

At every start, OffGrid checks that this station's key is still the one in the plan, and warns
if it isn't (after a restore, for example).

### Notices

Level changes, station status and check-ins go between stations as **notices**: ordinary HF
mail, plain and readable, with a signature that proves who sent it.

```
REAL: Neighborhood MARSEC 2 (Heightened) -- set by N0CALL-2. Red flag warning
```

- Changing the level or your status by hand offers **Tell others…**. You pick the stations and
  add a note.
- The receiver answers each notice: **Accept** / **Hold** for a level, **Seen** /
  **Go to level N** for a status, or **Not now**. The answer goes back signed.
- A notice from a key you don't know shows as **UNVERIFIED**. You can still accept it, but it
  gets no reply.
- Never in a notice: addresses or places. A grid square goes in only when you choose it.

## EMCON

EMCON sets how much this station transmits. It's separate from the alert level: the plan
suggests one, and you set it. The level shows in the status strip; tap it to change it.

| | | what it stops |
|---|---|---|
| 1 | **Routine** | nothing: as normal |
| 2 | **Essential** | nothing goes on the air by itself: no automatic mail resume, no Reticulum on HF, no automatic mesh announces |
| 3 | **Silence** | only on a tap: mail waits in the outbox, **Send now** sends it in one session, then quiet. The VHF TNC is off |
| 4 | **Blackout** | OffGrid transmits nothing: HF, Pat, other apps and the TNC are off; mail waits |

**Receiving is never blocked.** EMCON only stops what OffGrid itself would send. A plan may
rename the levels; what each one stops stays the same.
