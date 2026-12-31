# 7. Systems

![Systems → Setup: every section](../screenshots/systems-setup.png)

Systems has two tabs:

- **Station**: how the station is running now.
- **Setup**: things you set once.

## Station

- **SERVICES**: Mercury, the connector, rig control, the TNC and Reticulum. Each one says
  **RUNNING**, **STOPPED**, or what's wrong. **Log** shows everything OffGrid and the radio
  programs say; **Save** writes it to `~/offgrid-comms-log.txt` to share.
  **Status and updates** opens that section.
- **VERSIONS**: OffGrid's version and Mercury's, and whether this Mercury connects to home's.
- **STANDING IN FOR HOME**: whether home has been heard lately, with **TAKE OVER** and
  **HAND BACK** ([Home and relay](#home-and-relay)).
- **POWER**: the battery on a laptop or tablet.
- **SIGNAL TO HOME**: the link and when home was last heard.

## Setup

### Station

- **Setup and station kits**:
  - **Set up…** runs the first-run setup again. Nothing changes until **Finish**.
  - **Make a kit…** makes a station kit for new stations ([chapter 8](08-backup-kits-updates.md)).
- **Stations**: this station's field stations and your names for them ("Truck", "Laptop").
- **Station key**: the six fingerprint words, the public key, and **Save the public key**.
- **Security plan, comm plans and PACE**: the Plans window.
- **Share settings**: export or import radio profiles, setups, Mercury settings and more
  ([chapter 8](08-backup-kits-updates.md#share-settings)).
- **Back up or restore this station**: back up, restore, reset or erase.
- **Check or reset**: **Check…** compares this computer with what a backup can't carry:
  pairings, ports, sound cards, programs, the serial port group, the station key.

### Radios and TNCs

- **Radio profiles**: each radio's rig (from Hamlib's list), serial port, speed, sound card and
  rig control port, with **Test CAT** and a test tone. **Use** makes it the radio OffGrid uses.
- **Interfaces**: Digirigs, CAT cables and the LiNK500, set up once by name and picked per
  radio.
- **DATA/VOICE setups**: save and load each radio's setups ([chapter 3](03-hf-radio.md#data-and-voice)).
- **TNCs**: set up, test and **Test PTT** ([chapter 4](04-vhf-and-tncs.md#tncs)).
- **Level check**: the sound card's level and a tone for Mercury. Run it with HF stopped.
- **TX-500 controls**, on a station with a TX-500.

### APRS

Callsign, frequency, path, position reports, symbol, grid square only, **Follow the plan**, the
RX iGate and its server ([chapter 4](04-vhf-and-tncs.md#aprs-settings)).

### Radio info

Per radio, band and antenna: tunes, SWR and power on transmit, and the S-meter and power tables.

### The Net

Whether OffGrid listens to Mercury's open chat (receiving never transmits), when The Net
starts, how long lines are kept, ignored callsigns, and **I'm here**, which is sent only by hand.

### Mesh (Reticulum)

What starts when OffGrid opens, MeshChatX, a propagation node, and network status.

### Home and relay

- **Relay for other stations**: pass on messages other field stations send through this one.
- **My relay station**: offered as **Send via …** on unanswered messages.
- **Take over as N0CALL…**: this field station answers as home while the shack is off the air.
  It's a deliberate switch, one station at a time.
  - Calls to home reach this station.
  - Station mail is passed on the way home would.
  - Mail for home is held until you **Hand back**.
  - You pick which stations are told, with a note ("shack has no power, back by 18:00").
  - If home itself is heard while you stand in, OffGrid asks once whether to hand back, because
    two stations answering as home step on each other.

### GPS and clock

- **GPS**: the grid square, and whether it shows in the status line. A UV-PRO's GPS can be used
  when the computer has none.
- **Location in HF mail**: off, grid square or exact.
- **Location in email and texts**: off, grid square, or exact with a map link.
- **Send the grid square to WS and JS8Call**.
- **Clock**: where the time comes from, and how far off it is. FT8 and JS8 stop decoding when
  the clock is more than a second off, so OffGrid warns while the radio is lent to them.

### Maps

Street maps for the Map page: pick areas, download them while you have internet, or copy them
from a USB stick.

### Look

The theme and the text size.

- **Console (graphite)**, the default, is the look in this manual: the radios as front panels, and
  the icon status strip.
- **Amber**: amber on charcoal.
- **Dark** and **Light**.
- **Night (red)**: all red on black, to keep your night vision.
- **Follow the system**: light or dark, as the desktop is set.
- **Classic (teal)**.

The radio screens shown in this manual are the Console theme's. The other themes show the same
controls as plain rows.

### Features

A **Preset** (Basic, Field, Everything), then one switch per part:
- the security plan;
- comm plans and PACE;
- attachments;
- Direct calling;
- relay;
- email and text;
- other apps;
- VHF / APRS;
- mesh;
- the UV-PRO channel editor.

Turning a part off hides it. Nothing already received or saved is deleted, and turning it back
on brings it all back.

### Status and updates

What's running, missing packages, versions, the OffGrid update, and **Programs**
([chapter 8](08-backup-kits-updates.md#programs)).
