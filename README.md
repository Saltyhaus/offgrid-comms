# OffGrid Comms

A field-station app for amateur radio, for when there's no internet or cell service. One
window runs the station: HF mail over [Mercury](https://github.com/Rhizomatica/mercury), APRS
and Reticulum mesh over a VHF TNC, the radio itself (frequency, mode, DATA and VOICE setups),
nets and comm plans, a security plan with alert levels, and EMCON, which sets how much the
station transmits.

It runs on Linux (Ubuntu / Debian, GNOME) on a laptop or a touchscreen tablet. Everything is
open source and runs on your own computers. There is no cloud service and no account.

![The HF radio screen: a TX-500 on 20 m, Mercury listening](docs/screenshots/hf.png)

## What it does

- **HF mail.** Mail to your home station and your other field stations over Mercury,
  read like a chat. Mail goes to home, through home to another station, straight to a station
  (Direct), or through another field station when home doesn't answer (Relay). Photos and small
  files go as attachments, with the airtime shown before anything is sent.
- **The radio.** A screen like the radio's own: frequency, mode, S-meter, band, filters, RIT and
  XIT. It works with any radio Hamlib supports, plus detailed control of the Lab599 TX-500 and
  TX-500MP. One tap switches the radio between its saved DATA and VOICE setups.
- **HF USE.** Only one program has the HF radio at a time: Mercury (mail), Reticulum, or
  *Other apps*. *Other apps* lends the radio to WS/WSJT-X, JS8Call and GridTracker through rig
  control and takes it back when you're done.
- **VHF.** A Bluetooth or USB KISS TNC, such as a Mobilinkd TNC4, a BTECH UV-PRO or a Kenwood
  TH-D74/D75, carries APRS chat, positions and an optional receive-only iGate, or the Reticulum
  mesh. With a UV-PRO, OffGrid reads and tunes the radio too, and edits its channels.
- **Plan & Nets.** Comm plans with net schedules and reminders, a countdown to the next net,
  and **Tune to it**. A PACE list (Primary, Alternate, Contingency, Emergency) whose steps open
  the right conversation or app.
- **Security plan.** Your group's alert levels (MARSEC, ARES-style, or names of your own):
  what each level means, where to go, what to bring, and the EMCON that fits. Level changes and
  check-ins go between stations as signed notices.
- **EMCON.** Four levels, from Routine to Blackout. The higher the level, the less the station
  transmits by itself, and at Blackout it transmits nothing. Receiving is never blocked.
- **The Net.** Mercury's broadcast chat on the frequency. It's readable by anyone running stock
  Mercury, and nothing in it is sent automatically.
- **Map.** Stations heard over HF and APRS, and markers you share (a meeting point, a camp).
  Street maps can be downloaded ahead of time for use offline.
- **Station tools.** Backup and restore, station kits for setting up a new station, settings
  you can share between stations, a one-step updater, and installers for the programs it
  works with.

| VHF: a UV-PRO on APRS | Messages |
|---|---|
| ![VHF screen](docs/screenshots/vhf.png) | ![Messages](docs/screenshots/messages.png) |

| Plan & Nets | Systems |
|---|---|
| ![Plan & Nets](docs/screenshots/plan.png) | ![Systems setup](docs/screenshots/systems-setup.png) |

## On the air

Everything OffGrid puts on amateur frequencies is plain, readable text: mail, notices, shared
plans, positions and The Net. Nothing is coded or hidden. Mercury's optional encryption is
**off by default**. Under 47 CFR 97.113 it's only for testing that puts nothing on the air
(a dummy load) and for emergencies under §97.403, and OffGrid says so every time you turn it
on. Other licences may allow more, so check yours. [On the air](docs/manual/09-on-the-air.md)
covers the rules OffGrid follows.

## What you need

- **A computer** running Ubuntu or Debian with GNOME. It's built for a 1280×800 touchscreen
  tablet and works the same on a laptop.
- **An HF radio** with CAT control (Hamlib) and a sound-card interface such as a Digirig, or a
  radio with a built-in USB codec.
- **[Mercury](https://github.com/Rhizomatica/mercury)**, the open-source HF modem, and
  **mercury-connector**, which moves mail between Mercury and folders. OffGrid uses the
  `multi-peer` branch of [mercury-connector-fork](https://github.com/Saltyhaus/mercury-connector-fork).
  OffGrid builds and installs both for you.
- **Optional:** a VHF KISS TNC, a USB GPS, Reticulum and MeshChatX, Pat (Winlink), WS / JS8Call /
  GridTracker. OffGrid installs these too, from Systems → Status and updates → Programs.

You don't need all of it. Parts you don't use can be switched off in Systems → Features, and
programs that aren't installed show as stopped.

## Install

```
git clone https://github.com/Saltyhaus/offgrid-comms.git ~/offgrid-comms-repo
cd ~/offgrid-comms-repo
./install.sh
```

`install.sh` installs the system packages, makes the Python environment the app runs in
(`~/reticulum-venv`), copies the app to `~/offgrid-comms` and adds it to the app grid. It also
adds you to the `dialout` group so you can use the radio's serial port. Log out and back in
once afterwards. It never writes your settings: the first start opens **Set up OffGrid**.

Then start **OffGrid Comms** from the app grid, and follow
[Getting started](docs/manual/01-getting-started.md).

To update later, run this from the same folder:

```
./update.sh            # pull, install, run the tests, show versions
./update.sh --check    # only say whether an update is waiting
./update.sh --to v1.0  # go back to a release; a plain ./update.sh brings it up to date again
```

## Manual

The full manual is in [docs/manual](docs/manual/README.md):

1. [Getting started](docs/manual/01-getting-started.md): install, the setup window, callsigns,
   home and field stations, station kits
2. [Messages](docs/manual/02-messages.md): HF mail, delivery marks, attachments, Direct and
   Relay, email and text through home, APRS chat, The Net
3. [The HF radio](docs/manual/03-hf-radio.md): the radio screen, DATA and VOICE, HF USE,
   transmit audio, other apps, the TX-500
4. [VHF, TNCs and the UV-PRO](docs/manual/04-vhf-and-tncs.md): APRS, positions, the iGate,
   mesh, the UV-PRO
5. [Plan & Nets](docs/manual/05-plan-and-nets.md): comm plans, nets, PACE, the security plan,
   notices, EMCON
6. [Map](docs/manual/06-map.md)
7. [Systems](docs/manual/07-systems.md): every setting, section by section
8. [Backups, kits and updates](docs/manual/08-backup-kits-updates.md)
9. [On the air](docs/manual/09-on-the-air.md): what goes out, and the rules it follows
10. [Troubleshooting](docs/manual/10-troubleshooting.md)

The other files in [docs](docs) are the technical notes behind each feature: file formats,
what goes on the air byte by byte, and how the parts fit together.

## Thanks

- [Mercury](https://github.com/Rhizomatica/mercury) by Rhizomatica, the HF modem all of this
  rides on.
- [Hamlib](https://hamlib.github.io/) for rig control, [Reticulum](https://reticulum.network/)
  and MeshChatX for the mesh, and [Pat](https://getpat.io/) for Winlink.
- The UV-PRO's command protocol as published by the
  [benlink](https://github.com/khusmann/benlink) project and HTCommander (both Apache-2.0).
- Lab599 for the TX-500's CAT specification.
- The Share Tech Mono font (SIL Open Font License, in `assets/fonts`).

## License

GPL-3.0. See [LICENSE](LICENSE). You may use, study, change and share OffGrid Comms, and
anything you build from it stays open under the same license.

73, AG7JC
