# 9. On the air

OffGrid is built so that everything it sends on amateur frequencies follows the US rules
(47 CFR Part 97). Other countries and other licences differ, and you're responsible for what
your station sends.

## Plain, readable text

Everything OffGrid sends is meant to be read by anyone listening:
- mail and replies;
- notices, check-ins and level changes;
- shared plans and PACE lists;
- positions and markers;
- The Net.

Nothing is coded or compressed to hide it. Attachments go as base64 between clear markers, with
a sentence saying what they are. Signatures prove who sent a notice; they don't hide what it
says.

**Your callsign goes out with everything.** Mercury sends it in its frame headers, always, even
when encryption is on.

## What never goes on the air

- **Locked files**: security plans (`.fsp`), backups and kits travel by USB or disk only.
- **Addresses and phone numbers** for email and text. The field station uses contact names, and
  home looks them up.
- **Rally points** and the security plan's private details.
- **Private keys.** Only public keys are shared, and those by USB or in a kit.

## Encryption

Mercury 1.9.27 and later can encrypt a session. In OffGrid it is **off by default**, and every
time you turn it on, OffGrid shows the rules first.

- **On amateur frequencies**, messages encoded to hide their meaning aren't allowed
  (§97.113(a)(4)), with two exceptions:
  - **testing that puts nothing on the air**: a dummy load;
  - **an emergency**, when it's needed for the immediate safety of life or property and normal
    communications aren't available (§97.403).
- **Other licences** may allow it. Check yours.
- Callsigns and Mercury's frame headers always stay in the clear.

The setting is in the radio's **SETTINGS → ENCRYPTION · MERCURY**:

| | |
|---|---|
| **OFF** (default) | nothing changes |
| **MIXED** | encrypted with stations you share keys with, in the clear with the rest |
| **ENCRYPTED ONLY** | never in the clear: a station without keys can't reach you |

By default it switches itself back **OFF** when HF stops, and when OffGrid starts. If a link
comes up encrypted while the setting is OFF, OffGrid stops HF and says why.

The same goes for Reticulum, which encrypts everything it sends. On amateur frequencies, use it
only into a dummy load or in an emergency.

## Nothing automatic you didn't ask for

- **No beacons on HF.** The Net's **I'm here** is sent only when you tap it.
- **Position reports** on APRS run only if you set them, and by default only at EMCON 1 with the
  plan's level at 1.
- **EMCON 2** stops everything that would go out by itself. **EMCON 3** sends only when you tap.
  **EMCON 4** sends nothing at all.
- **Receiving is never blocked.**

## APRS is public

Everything on APRS is gated to the internet by other stations' iGates and shows on aprs.fi.
OffGrid's own iGate is receive only: it never transmits anything that came from the internet.
Keep APRS messages to what anyone may read.

## Bands and power

- OffGrid warns when a UV-PRO channel is outside the ham bands.
- A TX-500 with a high SWR holds mail until the antenna is checked.
- Keep to your licence class's privileges and the band plan. OffGrid doesn't know your licence.
