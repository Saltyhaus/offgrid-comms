# Back up, restore, reset (Systems > Station)

Four files, four jobs -- only a backup is *you*:

| | for | carries | identity? |
|---|---|---|---|
| Share settings (`.ogsettings`) | another station | radio profiles, setups, TNCs, APRS, Mercury | no -- never callsign, ports, keys |
| Station kit (`.ogkit`) | a new station | home's public key, stations, the locked plan | no -- public keys only |
| **Back up** (`.ogbackup`) | rebuilding *this* computer | settings (ports, sound cards, Bluetooth too), the station key, trusted keys, plans and levels, comm plans, PACE, outside-mail secret | **yes -- the private key** |
| **Reset** | retiring / starting over | -- | removes it |

- **Back up**: always locked with a passphrase (8+ characters, the same
  scrypt + AES-GCM lock as plan files). No messages, by choice. USB or disk
  only. The row shows "Last backup: never / N days ago".
- **Restore**: Systems > Station > Restore…, or the first-run setup's
  "Restore from a station backup…". It says whose backup it is and warns
  that this computer becomes that station. What's there now moves to a
  `before-restore-<time>` folder. OffGrid closes, restores, starts again.
- **Reset**: offers a backup first, then either
  - *Reset this station* (patch 70) -- start fresh: settings, radio
    DATA/VOICE setups and TNCs, plans, comm plans, notices, messages (the HF
    spool), APRS, signal history all move to `before-reset-<time>/` (nothing
    is lost); the station key and trusted keys stay, so home still knows it.
    OffGrid opens the first-run setup. Or
  - *Erase this station* -- all of that and the keys, deleted. Type the
    callsign to confirm. Home still trusts the key until it's removed there.
- Both run only once OffGrid has really exited (the helper waits for its
  process): before patch 70 the app could save its settings again on the way
  out, after the reset had moved them.

The work runs after OffGrid closes (`station_backup.py --apply <stage>`),
so nothing the app writes on its way out can undo it.

## For HBlinkX
- Lost or retired station: Plans > Keys needs a **Revoke** (not just remove)
  so stations learn to stop trusting that key too (it goes out with the
  next signed plan). Later, OffGrid's Erase can send a signed "retired"
  notice first when the radio is up.

## What a backup holds (patch 67)
Inside OffGrid's folder: settings, keys, plans and levels, comm plans, PACE,
the outside-mail secret, and Mercury's `mercury.ini` (audio levels, TX gain).
Outside it, identity and config only:
- radio DATA/VOICE setups: `~/.local/share/radio-profile/` (patch 70)
- Pat: `~/.config/pat/config.json` (the Winlink password)
- Reticulum: `~/.reticulum/config`, `interfaces/`, `storage/transport_identity`,
  `storage/identities/`, `storage/known_destinations`
- MeshChatX: `~/.local/share/meshchatx/identity`, `identities/` (never its
  `.db` message databases)

Not in it: messages; installed programs (Mercury, the connector, JS8Call, WS,
GridTracker, HF Contact); Bluetooth pairings and the TNC sudoers rule (TNCs >
Set up… redoes them); WS / JS8Call's own settings.

## Programs (patch 68)
First-run setup asks what you'll use (Basic / Field / Everything) *before*
checking this computer, so only the programs those parts need come up.
Systems > Status and updates > Programs > Check… shows the same list any
time. Each program: ✓ installed (version, where), or what it's for and how
to get it. Turned-off parts are listed apart as "not needed".

| program | needed for | how |
|---|---|---|
| Mercury | HF (always) | **Check for update… / Install…** (patch 76): builds the newest release from its git repo (your ~/mercury or ~/src/mercury clone, else a new one in ~/src/mercury) and installs it to /usr/bin/mercury, keeping the old binary as /usr/bin/mercury-<version>; says first whether the new version connects to this one and to home (the release notes' own table); "Go back to …" when a kept one exists |
| mercury-connector | HF (always) | **Install…**: tools/install-connector.sh builds it into ~/mercury-connector from `mercury.connector_repo` / `connector_branch` (default the GitHub fork, multi-peer); needs git, build-essential, libhamlib-dev (asked for first) |
| Rig control | HF (always) | libhamlib-utils (Install missing packages) |
| Pat | optional | link: la5nta/pat releases |
| Reticulum, MeshChatX | Mesh | **Install…**: tools/install-reticulum.sh -- rns, lxmf, reticulum-meshchatx into ~/reticulum-venv |
| WS, JS8Call, GridTracker | Other apps | AppImages into ~/Applications |

## Optional (patch 69)
Only worth it with the hardware, so offered, never warned about (in the
Programs list and the first-run "This computer" page):
- **GPS support** -- gpsd, gpsd-clients, chrony via `tools/install-gps.sh`
  (as root, through pkexec): gpsd finds a USB GPS by itself (`USBAUTO`,
  `-n`), chrony takes the time from it (`/etc/chrony/conf.d/offgrid-gps.conf`,
  `refclock SHM 0`), left alone if chrony already has a GPS refclock.
- **Bluetooth LE TNCs** -- python3-bleak (no longer a "missing package"
  warning; classic Bluetooth TNCs don't need it).

## Radios, coverage, erase (patch 72)

- No made-up radios. A new or reset station has none; Radio profiles > Add a radio (and the
  first-run Radio page) starts from FT-991A, KX3 or TX-500 (`radio_devices.RADIO_PRESETS`:
  the proven rig control) or any Hamlib rig. Radios still pointing at `CHANGE_ME_*` (never
  set up) are removed at start. Real ones stay.
- `~/.config/radio-profile` (radio_profile's `<radio>.ini` and labels) is now in the backup,
  set aside by Reset and removed by Erase, like `~/.local/share/radio-profile`.
- `test_backup_coverage.py`: every file that keeps something under home must be listed as
  in the backup or out (with why) -- a new one fails the test until decided. And a round
  trip: back up, reset, restore -> every file back byte for byte (radios, TNCs, APRS call,
  plans and levels, comm plans, radio setups, Pat, Reticulum, MeshChatX).
- Erase confirms in its own pop-up: "Erase <CALL> for good?" with the callsign box, the
  Erase button greyed out until it matches.

## Radios start blank (patch 73)

Add a radio (Radio profiles and the first-run Radio page) is a search of Hamlib's whole rig
list (`rigctl -l`) -- nothing pre-filled with anyone's radios. The name defaults to the rig's
model. Rig control proven on the air is applied quietly by model (`radio_devices.TUNING`:
FT-991 hardware handshake, KX3, TX-500), and never over settings you set yourself.

## Mercury updates and the connector going forward only (patch 76)

- Programs > Mercury > **Check for update…** (needs the internet): the newest release
  tag, and whether it connects to the installed version and to home, read from that
  release's `docs/RELEASE-<version>.md` table ("Which versions talk to each other").
  Same family: "safe to update this one on its own". A break: a warning and
  **Update anyway** (home and every station must move together). Never automatic.
- tools/update-mercury.sh: build (as you; local changes stop it; the binary must say the
  tag's version) -> install (pkexec; keeps the old one as /usr/bin/mercury-<old>) -> check.
  mercury.ini is never touched. Running Mercury keeps the old version until HF is turned
  off and on.
- The connector's Update… only moves forward: a clone with commits the source doesn't
  have (e.g. built from Forgejo) is left as it is, with the commits named.

## TX-500 preset speed (patch 77)

radio_devices.TUNING for Hamlib 2050 (Lab599 TX-500) now starts at 9600 baud: the TX-500's
CAT port is 9600 8N1 (Lab599 manual, firmware 1.2). The old 38400 came from the made-up
template. Only a radio added after this update gets it; one already set up keeps its speed.

## Share settings shows what it changes; a check after restoring (patch 81)

- Export starts with nothing ticked: only the parts you tick go.
- Import starts with nothing ticked, and each part lists exactly what it would change here
  ("KX3 rigctld_port: 4534 → 4536", "mercury.ini [audio] tx_gain_db: -4 → -5"); a part
  that's the same as yours says so and can't be ticked. What's taken goes in the log first.
- TX-500 DATA/VOICE setups now travel too (settings_share knew only the 991 and KX3).
- After a restore, the next start shows **After the restore**: what a backup can't carry,
  as it stands here -- each TNC paired or not, each radio's port and sound card, the needed
  programs, Reticulum still on /dev/rfcommN -- with the button to fix each. Any time:
  Systems > Station > Check….
