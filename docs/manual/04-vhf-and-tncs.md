# 4. VHF, TNCs and the UV-PRO

![The VHF screen: a UV-PRO on APRS, 21 packets in the last 10 minutes](../screenshots/vhf.png)

The **VHF** tab on Radios is the TNC: a KISS packet modem in or beside a VHF/UHF radio. One TNC
at a time is in use, and the **VHF USE** switch gives it to one thing:

| | |
|---|---|
| **OFF** | the TNC is free |
| **APRS** | APRS chat, positions and the iGate |
| **MESH** | Reticulum (MeshChatX) over the TNC |

The radio has to be on the right frequency for each: 144.390 MHz for APRS in North America, and
your mesh frequency for MESH. VHF is off at EMCON 3 and above.

## TNCs

*Systems → Setup → Radios and TNCs → TNCs*, or **TNC** on the VHF screen.

**Set up…** is the easy way for Bluetooth. Turn the TNC on, keep it close, and make sure no
phone is connected to it. OffGrid then:
1. scans and recognizes the TNC: Mobilinkd TNC4, BTECH UV-PRO, Anytone, or any Bluetooth serial
   or LE KISS TNC;
2. pairs it;
3. finds its serial channel;
4. saves the one system rule `rfcomm` needs, through your system's password box, and checks
   it first;
5. connects and offers a test.

**Add a TNC by hand** has presets for:
- a USB TNC4;
- Bluetooth LE;
- Direwolf (KISS over TCP);
- any other serial or TCP KISS TNC.

**Test PTT** sends one short APRS status packet so the radio keys up for about a second. Watch
its TX light. It asks first, and is refused at EMCON 4.

## The VHF screen

- **The link tag** (UV-PRO LINK): green while OffGrid has the TNC, amber while it's connecting.
- **1200 BD** and **APRS** / **MESH**.
- **The packet meter**: packets heard in the last 10 minutes.
- **The beacon**: how often your position goes out (**BEACON 30 MIN**), **BY HAND**, or **OFF**.
- **Last position** sent and when the next one is due, and the **last station heard** and the
  digipeater it came through.
- **The frequency.** With a UV-PRO it's read from the radio itself
  (**RADIO ON 144.390 · READ FROM THE RADIO**). With other TNCs it's a reminder of what the
  radio should be on. If you haven't heard anything for a while, OffGrid asks whether the
  radio is really on that frequency.
- **GPS FIX**, the **PATH**, **IGATE**, and **CAT** (OffGrid can tune the radio).
- **BEACON NOW** and **SEND MSG**, then **RECONNECT** and **TNC**.

## APRS settings

*Systems → Setup → APRS*:

- **Callsign**: blank uses this station's callsign. **Frequency** defaults to 144.390.
  **Path** defaults to WIDE1-1,WIDE2-1; blank means direct only.
- **Position reports**: off, by hand only, or every 10, 20, 30 or 60 minutes.
  - They need a GPS fix.
  - **Symbol**: person, car, tent, house, truck or boat.
  - **Grid square only** sends the square instead of your exact position.
- **Follow the plan** (on by default): automatic positions and the public iGate run only at
  EMCON 1 with the plan's level and your status at 1. A position you send by hand above that
  asks first. EMCON 4 sends nothing.
- **RX iGate**: what this station hears goes up to APRS-IS. It's receive only: nothing from the
  internet is ever transmitted. Send it to the public servers (aprs.fi) or your own server.
  Packets that came from the internet, or are marked NOGATE / RFONLY, are never gated.

## The BTECH UV-PRO

With a UV-PRO, OffGrid talks to the radio itself over the same Bluetooth link the TNC uses. It
uses the protocol the radio's own app uses, as published by the benlink project. Through it,
OffGrid:

- **reads the radio**: frequency, power, battery and its GPS (**PWR HIGH**, **BAT 82%**,
  **GPS**);
- **tunes the radio** to the APRS or mesh frequency when VHF is switched on, so you don't have
  to;
- **tunes to a net**: a VHF net from your comm plans can be tuned from Plan & Nets. APRS waits
  while the radio is on the net, and **BACK TO APRS** returns it;
- **holds the radio's own position beacon** (**LOC OFF** / **LOC HELD**), so the radio doesn't
  send your position behind OffGrid's back above EMCON 1;
- **warns** when the radio is in dual watch or scan, which would make it miss packets.

![The UV-PRO tuned to a net from the plan, APRS paused](../screenshots/vhf-net.png)

### Channels

The **UV-PRO channel editor** (*Systems → Setup → Radios and TNCs → TNCs*, on the UV-PRO's row)
reads and writes the radio's six channel groups:

- edit a channel: name, frequencies, tones, power, bandwidth;
- **From a plan…**: put a comm plan's VHF/UHF nets into a group;
- **Lists…** and **Save as list…**: keep sets of channels on the computer;
- **Import CSV…** and **Export CSV…**;
- **Restore…**: put back the channels as they were before a write;
- **Write to radio**.

APRS and mesh wait while the editor has the radio. A channel outside the ham bands gets a
warning, because an amateur licence doesn't cover transmitting there.

## Mesh (Reticulum)

**MESH** gives the TNC to Reticulum. MeshChatX is the chat program. Start it from Radios, and
set what starts with OffGrid in *Systems → Setup → Mesh (Reticulum)*.

- Reticulum and MeshChatX install from *Systems → Status and updates → Programs*.
- OffGrid points Reticulum at whichever TNC is connected: one path,
  `~/.local/share/offgrid-comms/tnc/kiss`. Set your KISS interface's `port` to that once.
- At EMCON 2 there are no automatic announces; at EMCON 3 and above the TNC is off.

Reticulum encrypts its traffic. On amateur frequencies that's only allowed into a dummy load, or
in an emergency under §97.403, so use the mesh on amateur bands that way. Use it freely where
your licence or service allows encryption ([chapter 9](09-on-the-air.md)).
