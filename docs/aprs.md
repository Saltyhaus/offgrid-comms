# APRS chat (patches 47-48)

Radio tab > **VHF / UHF**: the switch **OFF | APRS | MESH** says who has the
TNC in use. APRS opens it for APRS chat; MESH leaves it to Reticulum. The
radio has to be on that one's frequency, so it's one at a time.

- **Settings**: Systems > APRS -- callsign (blank = mercury.mycall, e.g.
  AG7JC-2), frequency (144.390 by default; only a reminder, the TNC can't
  tune the radio), path (WIDE1-1,WIDE2-1; blank = direct only). Share
  settings carries the frequency and path.
- **APRS chat** lives in **Messages > VHF** (the HF | VHF switch above the
  conversation list; a dot on the other side shows unread there). "Turn on
  APRS" sits at the top while APRS is off; a message arriving while you're
  elsewhere shows a toast with **Open**. Radio tab > VHF / UHF > APRS chat
  goes to the same place. Conversations by callsign. Messages are 67 characters; longer ones go in parts. Each is
  sent, then retried after 30 s, 1, 2 and 4 min until the other end acks:
  ⏳ sending → ↻ heard by a digipeater → ✓ received, or ✗ no ack (Retry).
  Messages to you are acked automatically and shown once even if repeated.
  Works with any APRS client (APRSdroid, Kenwood/Yaesu radios, aprs.fi).
- **Heard** (the first row on the VHF side): every station heard in the last week -- when, how often, the
  path or iGate it came through, and distance/direction from your GPS when
  it sent a position (plain, compressed or Mic-E). Tap ✉ to message it.
- **Reticulum on the same TNC**: if rnsd is set to use that device, APRS
  asks to stop rnsd while it has the TNC and starts it again when you
  switch away. A TNC rnsd doesn't use (the TNC4 on rfcomm1) needs nothing.
- **EMCON**: the VHF switch follows the TNC rule (off at EMCON 3+). Acks to
  messages you receive go out while APRS is on.
- Everything on APRS is public and gated to aprs.fi by other stations'
  iGates: no addresses, rally points or plan details in APRS messages.
- Stored in `~/.local/share/offgrid-comms/aprs/` (messages.json, heard.json).

## Position reports and the RX iGate (patch 49)

Systems > APRS:

- **Position reports**: Off / By hand only / every 10, 20, 30 or 60 min.
  By hand = **Send my position** at the top of Messages > VHF. Needs a GPS
  fix. **Symbol** (person, car, tent, house, truck, boat) and **Grid square
  only** (sends `[DM12xx]` instead of coordinates).
- **Follow the plan** (on by default): automatic positions and the public
  iGate only at EMCON 1 with the family level and your own status at 1. A
  position you send by hand above that asks first. EMCON 4 sends nothing.
- **RX iGate**: what this station hears goes up to APRS-IS with
  `,qAR,<your call>` -- receive only, nothing from the internet is
  transmitted. **Public APRS-IS** (rotate.aprs2.net, shows on aprs.fi) or a
  **Custom server** (host:port: your aprsc at home, the Zima board -- it
  keeps getting packets whatever the plan says). Never gated: packets that
  came from the internet (TCPIP/TCPXX), NOGATE/RFONLY, queries, our own.
  Runs while VHF is on APRS; the iGate row shows "connected · N gated".
- **Passcode**: worked out from your callsign (the public APRS-IS formula);
  only fill it in if your own server wants something else. Not a secret,
  and never put in Share settings.

## iGate login and a link that keeps dropping (patch 74)

- The iGate logs in to APRS-IS / your aprsc as **this station** (Systems > APRS callsign,
  else the station's callsign), never as the TNC's own APRS call: AG7JC-9 is the Anytone's
  station, and a server allows one login per callsign. Its "OffGrid RX iGate" position goes
  out under that same login.
- The server login stays while APRS comes back after a drop; it ends when you turn APRS off
  or OffGrid gives up.
- A link that drops again within 2 minutes of coming back backs off (5, 15, 30 s … 5 min) and
  gives up after about 15 minutes, instead of reconnecting every 5 s for ever. A link that
  stayed up 2 minutes or more starts the count again.
- (patch 75) If the server cuts the iGate off less than a minute after it logs in -- usually
  another login with the same callsign, which aprsc drops -- it waits longer each time
  (10, 20, 40 s … 5 min) instead of logging in again every 5 s, and the status says
  "is <CALL> logged in elsewhere?".
