# 2. Messages

![Messages: stations, email and text, and a conversation with a field station](../screenshots/messages.png)

Messages works like a chat app. On the left are the conversations, on the right the one you
have open, with the message box at the bottom.

The tabs above the list choose what you see:

| tab | what's in it |
|---|---|
| **HF** | home, your field stations, and email and text contacts, all over Mercury |
| **VHF** | APRS chat, by callsign, and **Heard** (every station heard in the last week) |
| **NET** | The Net: Mercury's open chat on the frequency |
| **ALL** | everything, newest first |

A dot on a tab means something unread is waiting there. **NEW** marks an unread conversation.

## HF mail

Pick a conversation, type a message and press **SEND**. Mail goes out the next time Mercury
has a link, so the radio has to be on **HF USE → MERCURY** (see [chapter 3](03-hf-radio.md)).
Messages wait safely in the outbox until then.

Under each message you send:

| mark | means |
|---|---|
| ⏳ queued · next link | waiting in the outbox |
| ⏳ calling N0CALL-2 direct | a Direct call is being made |
| ✓ delivered to N0CALL · relaying to N0CALL-2 | home has it and is passing it on |
| ✓✓ delivered | it reached the station it was for |
| ⏳ queued -- goes on the next encrypted link | it's marked encrypted-only and waits for an encrypted link ([chapter 9](09-on-the-air.md)) |

The conversation's header shows how it's reached (**HF**, **VIA HOME** or **DIRECT**) and how
long ago that station was last heard.

### Via home, Direct, and Relay

- **Via home** (the default): home receives it and passes it on. Both stations only need to
  reach home.
- **Direct**: you call the other field station yourself. Use it when you can hear each other
  better than either of you can hear home. The **Direct** button beside **SEND** switches it
  for that conversation. This needs the *Direct calling* feature.
- **Relay**: when a message isn't delivered after 10 minutes, OffGrid offers
  **No answer? Send via N0CALL-4 instead**, through the field station you picked as your relay
  in *Systems → Setup → Home and relay*. A relay passes a message on once, never twice, and
  only to another field station. This needs the *Relay* feature.

### Pause mail

**Pause mail** (on the Mail menu) lets go of Mercury, so another program such as HF Contact
or Pat can use it. Mail keeps waiting in the outbox. Resume picks up where it stopped. At
EMCON 2 and above, mail never resumes by itself.

### Quick messages and templates

The **+** beside the message box opens:
- **Attach a photo or file** (below);
- **QUICK** messages, one tap each;
- **TEMPLATES**: Check-in, POSREP, 5 W's, 2-minute drill, and the templates of the comm plans
  that are on. `{call} {time} {date} {grid} {latlon} {battery}` are filled in for you.

The pin beside the message box adds your location to one message: a grid square or the exact
position, as set in *Systems → Setup → GPS and clock*. It's greyed out without a GPS fix.
Above EMCON 1, OffGrid asks before adding a position.

### Attachments

**Attach a photo or file** sends a photo or a small file. Whatever is in the message box becomes
its caption.

- Photos are made smaller before they go: Small (480 px) or Medium (800 px). The original stays
  on the computer.
- Other files go as they are, compressed when that helps (text, GPX, CSV, JSON).
- You see the size and the airtime at the current link speed before anything is queued.
  The limit is 50 KB on the air.
- Above EMCON 1 it asks first.
- Received files are kept in `~/.local/share/offgrid-comms/files/<station>/`. Pictures show in
  the conversation, and every file has **Save…**. **Open** is only offered for documents and
  pictures, never for programs or scripts.

## Email and text through home

If home runs an outside-mail gateway, a field station can email or text someone who isn't on
the radio. Contacts show under **EMAIL & TEXT**.

- You write to a **contact name** (`sam`), never an address. Home looks the name up in its
  address book, so addresses and phone numbers never go over the air.
- Each request is signed with this station's own tag, made once at home and pasted into
  OffGrid once. Home refuses a request that was changed or sent twice. The text itself stays
  readable on the air.
- Home answers over HF with what happened: **sent**, **held** (home's owner has to approve it,
  for example a name home doesn't know) or **refused**.
- Replies by email come back to the same conversation.
- A contact's details can be changed from the field. Home holds the change until its owner
  says OK.

The gateway itself runs at home (HBlinkX's outside mail). [outside-mail.md](../outside-mail.md)
describes the request format.

## APRS chat (VHF)

The **VHF** tab is APRS: conversations by callsign, with any APRS station (APRSdroid, Kenwood
and Yaesu radios, aprs.fi users). VHF has to be on **APRS** ([chapter 4](04-vhf-and-tncs.md)).

- Messages are 67 characters. Longer ones go in parts.
- Each one is retried until the other end acknowledges it. The mark under it goes from
  ⏳ sending, to ↻ heard by a digipeater, to ✓ received, or ✗ no ack (**Retry**).
- **Heard** lists every station heard in the last week: when, how often, the path, and the
  distance and direction when it sent a position. Tap ✉ to message it.
- **Send my position** is at the top when position reports are set to *by hand*.

**APRS is public.** Other stations' iGates put it on aprs.fi. Never put addresses, meeting
places or plan details in APRS messages.

## The Net

**NET** is Mercury's open chat: short lines sent to everyone on the frequency. Stock Mercury
users can read and answer them too.

- Every line is in the clear, and anyone can claim any callsign. A Net line "says it's from"
  someone; it's never mail and never private.
- **I'm here** sends a short station ID. It's only ever sent when you tap it: OffGrid never
  beacons on its own.
- The Net is off at EMCON 4, and while a mail link is up (one program uses the modem at a
  time).
- Set it up in *Systems → Setup → The Net*.
