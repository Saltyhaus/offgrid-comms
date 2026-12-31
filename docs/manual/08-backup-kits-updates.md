# 8. Backups, kits and updates

Four kinds of file move a station's settings around. Only a backup holds the station's identity:

| | for | carries | identity? |
|---|---|---|---|
| **Share settings** (`.ogsettings`) | another station | radio profiles, setups, TNCs, APRS, Mercury settings | no: never the callsign, ports or keys |
| **Station kit** (`.ogkit`) | a new station | home's public key, the stations, the locked plan | no: public keys only |
| **Backup** (`.ogbackup`) | rebuilding *this* computer | everything, including the station key | **yes: the private key** |
| **Reset** | starting over or retiring a computer | | removes it |

## Back up and restore

*Systems → Setup → Station → Back up or restore this station*.

**Back up…** writes one file, always locked with a passphrase of 8 or more characters. The row
shows when the last backup was made. It holds:

- OffGrid's settings, including ports, sound cards and Bluetooth addresses;
- the station key and the keys it trusts;
- plans, levels, comm plans and PACE;
- the outside-mail secret;
- the `mercury.ini` Mercury actually reads, with your audio levels;
- the radios' DATA and VOICE setups;
- Pat's config, Reticulum's identity and config, and MeshChatX's identity;
- JS8Call's and WS's settings.

Not in it: messages, installed programs, and Bluetooth pairings (TNCs → **Set up…** redoes
them).

A backup holds the private key, so keep it on **USB or disk only**, never online and never on
the air.

**Restore…** (here, or **Restore a backup** in the setup window) says whose backup it is and
warns that this computer becomes that station. What's there now is moved to a
`before-restore-<time>` folder, so nothing is lost. OffGrid closes, restores, and starts again.

After a restore, **Check or reset → Check…** lists what a backup can't carry and whether this
computer has it:
- the radios plugged in, and their ports;
- sound cards;
- the serial-port group (`dialout`);
- the programs;
- the station key against the plan.

A radio that isn't plugged in right now is shown as a pause, not a warning.

**Reset** offers a backup first, then:
- **Reset this station**: settings, setups, plans, messages and APRS all move to a
  `before-reset-<time>` folder. The station key stays, so home still knows it, and OffGrid opens
  the setup window.
- **Erase this station**: all of that and the keys are deleted. Type the callsign to confirm.

## Station kits

A kit sets up a new station in one step ([chapter 1](01-getting-started.md#a-station-kit)).
Make one in *Systems → Setup → Station → Make a kit…*. It holds:
- this station as home;
- its field stations;
- the active plan, locked with a passphrase you type;
- comm plans;
- the settings parts you tick.

It never holds ports, sound cards, Bluetooth addresses, the callsign, passwords, private keys or
audio levels.

## Share settings

**Export…** opens a box where you tick what goes in:
- radio profiles;
- DATA and VOICE setups;
- Mercury and mail settings;
- stations;
- mesh and TNC settings;
- Pat's page settings.

Never in the file: serial ports, sound cards, Bluetooth addresses, this station's callsign, the
Winlink password, station keys, or the encryption setting.

Save it to a file (it opens on a USB drive if one is plugged in), or **Send over HF** as an
attachment. Nothing in it is private, so the air is fine.

**Import** lists what's in the file, marks what would replace yours, and you tick what to take.
A radio this computer already has keeps its own port and sound card. Check the TX level
afterwards, because each sound card is different.

## Updates

OffGrid updates from the git checkout you installed from:

```
cd ~/offgrid-comms-repo
./update.sh             # pull, back up the installed copy, install, run the tests, show versions
./update.sh --check     # only say whether an update is waiting
./update.sh --versions  # what's installed: OffGrid (as v1.0, or v1.0-3-g… three changes past it), Mercury, the connector, Pat
./update.sh --to v1.0   # go back to a release; a plain ./update.sh brings it up to date again
```

- The installed copy is backed up before each update. The last two backups are kept.
- Your settings in `~/.config/offgrid-comms/` are never touched.
- Away from the server (offline), `update.sh` installs the checkout as it is.
- Restart OffGrid afterwards: menu → **Stop everything and quit**, then open it again.

OffGrid also shows when an update is waiting, in *Systems → Setup → Status and updates*.

## Programs

*Systems → Setup → Status and updates → Programs* lists everything OffGrid works with, and
installs and updates each one the same way every time:

| program | for | |
|---|---|---|
| Mercury | HF (always) | **Check for update… / Install…** builds the release from its source. It first says whether the new version connects to this station's Mercury and to home's, and keeps the old one so you can go back |
| mercury-connector | HF (always) | **Install…** builds it from the `multi-peer` branch |
| Hamlib (rig control) | HF (always) | from Ubuntu's packages |
| Pat | Winlink (optional) | the pinned release from Pat's GitHub |
| Reticulum, MeshChatX | Mesh | into OffGrid's Python environment |
| WS, JS8Call, GridTracker | Other apps | the pinned release, checked against its fingerprint, with its icon in the app grid |

Where OffGrid knows a download's fingerprint (sha256), the file is checked against it before
anything is installed. **Check for update…** uses the fingerprint the release itself publishes.
**Install from a file…** takes a copy from a USB stick when you're offline.

The same from a terminal, for example over SSH:

```
offgrid-programs list
offgrid-programs install --missing          # everything this station needs that isn't here
offgrid-programs install js8call --file /media/usb/JS8Call.AppImage
offgrid-programs check                      # newer releases online
offgrid-programs update pat
```

**Optional hardware**, offered only when it's useful:
- **GPS support** (gpsd and chrony, so the clock can come from the GPS);
- **Bluetooth LE TNCs**.
