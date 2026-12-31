# TNCs (patch 45)

Systems > Radios and TNCs > **TNCs** (also Radio tab > VHF / UHF > TNCs). One TNC at a
time is "in use"; the **VHF switch** (OFF | APRS | MESH, on the Radio tab
tabs) gives it to APRS chat or Reticulum. EMCON 3+ still turns it off.

**Test PTT** sends one short APRS status packet as your APRS callsign
(`AG7JC-2>APZOGC:>OffGrid TX test`) so the radio keys up for about a second --
watch its TX light. Asks first; refused at EMCON 4.

**Set up…** (the easy way, Bluetooth): turn the TNC on, keep it close, no phone
connected to it. OffGrid scans, recognises it by name and services
(Mobilinkd TNC4, Anytone, any Bluetooth serial or LE KISS TNC), pairs it
(answering the passkey question itself), finds its serial channel, picks
the next free rfcommN, saves the sudoers rule through your system's
password box (`/etc/sudoers.d/offgrid-tnc-<name>`, checked by visudo
first, mode 440), connects, and offers a Test. Setting up a TNC that's
already in the list sets that one up again.

**Add a TNC by hand** from a preset:

| preset | kind | what to fill in |
|---|---|---|
| Anytone AT-D890UV (Bluetooth) | Bluetooth Classic, `rfcomm bind` | device (Scan), channel 2, rfcomm0; **Pair**; the sudoers line shown (Copy) |
| Mobilinkd TNC4 (Bluetooth) | Bluetooth Classic, `rfcomm bind` | device (Scan), **Pair**, channel 1, next free rfcommN; its own sudoers line. The TNC4 offers both Classic serial and LE -- Classic is the one BlueZ picks |
| Mobilinkd TNC4 (USB) | serial | the port (by-id name), 38400 |
| Mobilinkd TNC4 (Bluetooth LE) | BLE KISS | device (Scan); needs `sudo apt install python3-bleak` |
| Direwolf (KISS over TCP) | TCP | host, port (8001) |
| Other USB / serial TNC, Other KISS over TCP | | |

Your existing Anytone settings become the first TNC, "Anytone D890UV".

**Bluetooth LE**: `tnc_ble.py` connects to the TNC's BLE KISS service and
gives it a pseudo-terminal, so anything that wants a serial port (Reticulum,
APRS chat) can use it. It starts on Connect and stops on Disconnect or when
OffGrid quits. Its log: `~/.local/share/offgrid-comms/tnc/ble-bridge.log`.

**One path for Reticulum**: whichever TNC is connected,
`~/.local/share/offgrid-comms/tnc/kiss` points at its device. Set the
KISSInterface `port` in `~/.reticulum/config` to that path and Reticulum
follows the TNC you pick. Leaving it at `/dev/rfcomm0` keeps the Anytone
working exactly as before. (A TCP TNC has no device: use a
TCPClientInterface with `kiss_framing = yes` for it.)

**Forget** removes a Bluetooth TNC from this computer's Bluetooth (unpairs
it); the TNC stays in the list.

**Test** listens on the TNC in use for 30 s and counts the packets it hears,
with the callsigns ("4 packets in 30 s -- heard N6CALL-9, ..."). Stop rnsd
first or it gets the packets instead.

TNCs (without Bluetooth addresses or ports) are part of Share settings >
Mesh and TNCs.

## Packages

`./update.sh` ends with a package check (`deps.py`) and offers to install
what's missing with apt (asks your password, only if you say yes):
python3-cryptography, bluez (bluetoothctl, rfcomm, sdptool), python3-bleak
(Bluetooth LE TNCs), pkexec (Set up's password box), rsync. Systems >
Status > Packages shows the same.

## Radios with a built-in TNC (patch 58)

| preset | how | on the radio |
|---|---|---|
| Kenwood TH-D74 / D75 (Bluetooth) | Bluetooth serial, Set up finds the channel | TNC in KISS mode -- the radio's own APRS steps aside, everything heard comes through |
| Kenwood TH-D74 / D75 (USB) | /dev/ttyACM0 or similar | TNC in KISS mode |
| BTECH UV-PRO / Vero VR-N76 (Bluetooth) | Bluetooth serial | KISS TNC on (radio or BTECH app); if it only shows up as Bluetooth LE it needs adding |
| Other Bluetooth KISS radio or TNC | Bluetooth serial | -- |
| Anytone AT-D890UV | Bluetooth serial | not for APRS chat: its Bluetooth KISS link drops packets both ways (tested Nov 2026); fine for the mesh and as its own APRS radio |

Set up recognises them by name. Each new Bluetooth one gets the next free rfcommN.

**APRS callsign with this TNC**: blank = Systems > APRS > Callsign, else this
station's callsign. Set it for a radio that runs its own APRS station (the
Anytone as AG7JC-9), and APRS chat uses that callsign whenever that TNC is in
use, on any computer -- the TNC4 stations keep their own.

## Bluetooth without a password rule (patch 80)

Classic Bluetooth TNCs (the Anytone's KISS port, a TNC4, a TH-D74/D75, a UV-PRO) now connect
straight over an RFCOMM socket, as you: tnc_rfcomm.py bridges it to a pseudo-terminal and
points OffGrid's KISS link (~/.local/share/offgrid-comms/tnc/kiss) at it, like Bluetooth LE.
No `rfcomm bind`, no /etc/sudoers.d rule, no password -- the TNC only has to be paired.
"bind": true in a TNC profile keeps the old way (and its rule).

- There is no /dev/rfcommN any more. Reticulum's KISSInterface port must be OffGrid's link;
  the TNCs window says so when ~/.reticulum/config still points at /dev/rfcommN, and **Fix**
  changes it (keeping config.before-offgrid).
- **Remove** works on the TNC in use too: APRS stops, the next TNC takes over (or "No TNC
  yet"), and an old 'anytone' block with that address is cleared so it can't come back.
- Scans run 15 s (a Classic device can take ~10 s to answer). A radio already connected to
  another computer or phone usually won't show up -- disconnect it there first.
- Old rules in /etc/sudoers.d/offgrid-tnc-* do nothing now; delete them whenever you like.
