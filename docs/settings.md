# Share settings (patch 44)

Systems > Station > **Share settings**: Export… / Import…

**Export** opens a box: tick what goes in, pick where it goes.

| part | what's in it |
|---|---|
| Radio profiles | Hamlib rig, speed, rig control port, extra rigctld arguments -- pick which radios |
| DATA / VOICE setups | the setups saved with ⋯ > Save setup (radio_profile.py), for the radios picked |
| Mercury and mail | ports, extra args, resume time, quick messages, and mercury.ini values such as `[audio] tx_gain_db` |
| Stations | home, field stations, your names for them, Direct, relay |
| Mesh and TNC | modem73 modes and ports, the Anytone's RFCOMM channel |
| Pat | OffGrid's Pat settings (page address, listen) |

Never in the file: serial ports, sound cards, Bluetooth addresses, this
station's callsign, the Winlink password (Pat's own config is never read),
station keys.

Where: **Save to a file** (opens on the USB drive if one is plugged in;
`<CALL>-settings.ogsettings`, plain JSON) or **Send over HF** to home or a
station -- it goes as an attachment (same 50 KB limit, EMCON asks above 1).
Nothing in it is private, so the air is fine.

**Import**: Import… on Systems, or **Import…** on a received
`.ogsettings` attachment. The box lists what's in the file, marks what
would replace yours, and you tick what to take. A radio this computer
already has keeps its own port and sound card; a new radio comes in with
none and OffGrid offers Radio profiles to pick them. TX gain is set for
the sender's sound card: check it with Level check afterwards.
