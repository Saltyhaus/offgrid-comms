# OffGrid Comms manual

OffGrid Comms runs a field station: a computer, an HF radio and maybe a VHF TNC, used where
there's no internet. This manual is for the person running the station. The other files in
`docs/` are technical notes: file formats, what goes on the air byte by byte, and how the parts
work inside.

| | |
|---|---|
| [1. Getting started](01-getting-started.md) | Install, the setup window, callsigns, home and field stations, station kits |
| [2. Messages](02-messages.md) | HF mail, delivery marks, attachments, Direct and Relay, email and text, APRS chat, The Net |
| [3. The HF radio](03-hf-radio.md) | The radio screen, DATA and VOICE, HF USE, transmit audio, other apps, the TX-500 |
| [4. VHF, TNCs and the UV-PRO](04-vhf-and-tncs.md) | TNCs, APRS, positions, the iGate, mesh, the UV-PRO |
| [5. Plan & Nets](05-plan-and-nets.md) | Comm plans, nets, PACE, the security plan, notices, EMCON |
| [6. Map](06-map.md) | Stations, markers, street maps |
| [7. Systems](07-systems.md) | Every setting, section by section |
| [8. Backups, kits and updates](08-backup-kits-updates.md) | Back up, restore, reset, station kits, share settings, updates, programs |
| [9. On the air](09-on-the-air.md) | What goes out, and the rules OffGrid follows |
| [10. Troubleshooting](10-troubleshooting.md) | When something doesn't work |

## The window at a glance

- **Title bar:** the station's callsign (`N0CALL-3`), the quick settings, the menu and the
  window buttons.
- **Status strip** (under the title): the HF, VHF, mail, home and GPS lights on the left. On
  the right are the next net (when one is coming), the **EMCON** level, the local and UTC
  clocks, and the TX/RX light. Tap any of them to go where it's set.
- **Pages** (down the left side, or along the bottom on a narrow screen):
  **Messages**, **Radios**, **Map**, **Plan & Nets**, **Systems**.

Words in **bold** are buttons and labels as they appear in the app. A path like
*Systems → Setup → Station* means: open Systems, pick the Setup tab, then the Station section.

The examples use made-up callsigns: `N0CALL` is home, `N0CALL-2`, `-3` and `-4` are field
stations, and contacts are Sam and Casey. Your own station shows your own callsign wherever
the examples say N0CALL.
