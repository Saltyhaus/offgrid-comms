# The TX audio light

In the status line while HF runs (Mercury or Reticulum): is the radio's sound
card actually sending transmit audio?

| Light | Means |
|---|---|
| Green `TX audio 70%` | Output level normal |
| Amber | The computer is in **power-saver** mode; Mercury just lost its audio input for a moment ("capture stalled"); or the level is low and none is saved for this radio yet |
| Red `TX audio OFF` | Output **muted or near 0%**: the radio keys over CAT and sends **nothing**. PTT looks normal; the other end just never answers |
| Red `No sound card` | The card Mercury uses **isn't plugged in** here: the radio keys but sends and hears nothing. Pick the radio's card in Radio profiles |
| Red `RX audio OFF` | The card's **input** is muted or near 0%: Mercury can't hear the radio, so nobody gets answered |
| Grey | Can't read the card (that's not an error by itself) |

Tap it: the level with a slider, **Save as this radio's level**, **Set to N%**
(the saved level), and **Switch to Balanced** when power-saver is on.

**The right level depends on the sound card and the radio's input**, so there
is no right number for everyone: the Surface sends fine at 16% into the KX3,
the tablet at 70%. Set it once by the radio's ALC while it sends data (KX3:
about 4 bars), press **Save as this radio's level**, and that level is green
from then on. Each station keeps its own. Until one is saved, a low level is
amber with "check the ALC", and the 70% starting level is only offered when the
output is dead (0% or muted) -- not over a low level that may well be right.

When Mercury starts with the output dead, it asks once to fix it. If it drops
while you're on the air, the light goes red, the log says so and a note pops up.

## Why it happens

Mercury opens the card directly, but the desktop (WirePlumber) also manages it.
When a USB sound card is plugged in, GNOME often makes it the default output --
then the tablet's volume buttons, a slider or a restored level turn the
**radio's** card down. Found on AG7JC-3, Dec 2 2026: the KX3's card at 0%,
calls going out with no audio.

To stop it for good:

1. Settings > Sound > Output: pick the computer's own speakers.
2. Better: `pavucontrol` > Configuration > the radio's card (e.g. "USB PnP Sound
   Device") > **Off**. Mercury still uses it; the desktop leaves it alone.
3. Once the level is right: `sudo alsactl store` (it comes back after a reboot).

Set the level by the radio's ALC while it sends data (KX3: about 4 bars).

## Power-saver

GNOME's power-saver profile holds the CPU back; a low-power tablet (the FZ-M1's
Core m5) may then not keep up with Mercury's fast modes. Switch to Balanced
while on the air (the light's button asks the system the way Quick Settings
does, so a password prompt may appear), and turn off Automatic Power Saver in
Settings > Power so a low battery doesn't switch it back mid-session.

If it won't stay on Balanced even from Quick Settings, something is putting
power-saver back: `powerprofilesctl list-holds` names a program holding it;
`gsettings get org.gnome.settings-daemon.plugins.power power-saver-profile-on-low-battery`
says whether GNOME does it on low battery; TLP, tuned or auto-cpufreq running
alongside power-profiles-daemon will fight it.

## Give every radio its own sound card

Found on the Surface, Dec 2: the FT-991A had no sound card of its own in Radio
profiles, so Mercury used the station's default -- the KX3's card, which had
gone to the tablet with the KX3. The 991 keyed and nothing went out or came in.
When radios move between computers, set each radio's card in **Radio profiles**
(the light says when a radio is on the station default).

## Check radio

Radio tab > the Rig row > **Check**: for the radio picked, one list --
CAT port here, the radio answering (frequency and mode, and whether it's a
data mode), its sound card here with output and input levels, whether the
running Mercury uses that card, and the power mode. Red is what to fix.
