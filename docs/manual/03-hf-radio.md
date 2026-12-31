# 3. The HF radio

![The HF screen: a TX-500 on 20 m in DATA, Mercury listening](../screenshots/hf.png)

**Radios** has a tab per radio: **HF · TX-500** (the HF rig) and **VHF** (the TNC,
[chapter 4](04-vhf-and-tncs.md)). Each tab's light shows that radio's state, even while you're
looking at the other one. The arrow beside the HF tab picks which HF radio this station uses
and opens **Radio profiles…**.

## The radio screen

The screen shows what the radio says through rig control (Hamlib's rigctld):

- **RX / TX**: receiving or transmitting.
- **BW**: the filter width, plus **DATA** or **VOICE** when the radio matches a setup you saved.
- **The band** (20M) and the **S-meter**. On a TX-500MP the meter shows output power while it
  transmits.
- **VFO**, **mode** (PKTUSB, USB…), and **RIT**, **XIT** and **SPLIT** on radios that have them.
- **The frequency.** Tap a digit and scroll, or drag, to tune.
- **ATT, PRE, NB, NR, AGC**: lit when on, dim when off. A control the radio doesn't have isn't
  shown at all, so every radio gets a screen that fits it.
- **The status line**: what HF is doing. **MERCURY LISTENING**, **MERCURY CALLING N0CALL**,
  **MERCURY LINK N0CALL** with SNR and speed, or **HF OFF**.

With HF off, OffGrid can still follow the radio's frequency. That's a switch in the radio's
**SETTINGS**.

## DATA and VOICE

A **setup** is the radio's own menu settings for one job: mode, filters, DATA input, and so on.
Save one for data and one for voice, and **DATA** / **VOICE** put the radio in it with one tap.

1. Set the radio up for data by hand, the way that works for Mercury.
2. *Systems → Setup → Radios and TNCs → DATA/VOICE setups*: the **⋯** menu beside the radio
   → **Save TX-500 setup as DATA…**.
3. Do the same for voice.

For a TX-500, the same menu has **Load Lab599's starting DATA and VOICE…** as a place to begin.

**CHECK** reads the radio and lists, with a light for each: whether the radio answers, the
CAT port, the sound card, Mercury, and the computer's power mode. When the radio's menus
already match a saved setup it says so.

Some radios, such as the KX3, read their menus slowly, one by one, and you can watch them
change on the radio's screen. That's normal: give it a minute.

## HF USE

Only one program can use the HF radio at a time. The **HF USE** switch says which:

| | what runs | for |
|---|---|---|
| **OFF** | nothing | the radio is yours, by hand |
| **MERCURY** | Mercury and the mail connector | HF mail, The Net |
| **RETICULUM** | Reticulum over HF | the mesh on HF |
| **OTHER APPS** | rig control only | lending the radio to WS/WSJT-X, JS8Call, GridTracker |

**PAT** starts Pat (Winlink) on Mercury. Mail pauses while Pat has it.

Switching stops the old program before the new one starts. Mail waits in the outbox
meanwhile, so nothing is lost. At EMCON 4 everything that would transmit is off.

### Other apps

**OTHER APPS** stops Mercury and keeps rig control running, so other programs share the
radio through it. Set this up once in each program (*File → Settings → Radio*):

- Rig: **Hamlib NET rigctl**
- Network server: **127.0.0.1:** and the radio's rig control port (Radio profiles shows it,
  e.g. 4536)
- PTT: **CAT**
- Audio: the radio's sound card

OffGrid reads their settings and tells you if one still talks to the radio by itself. When
the program closes, OffGrid asks **Back to mail?**. It never takes the radio back on its own.

The programs themselves install from *Systems → Status and updates → Programs*.

## Radio SETTINGS

**SETTINGS** on the radio screen opens the radio's own settings:

- **CONNECTION**: serial port, speed, rig control port, **Test CAT**.
- **AUDIO**: the sound card Mercury uses. **LEVEL** checks the transmit and receive level, and
  **TONE** opens Set drive (below).
- **SETUPS**: the saved DATA and VOICE setups.
- **HOME AND RELAY**: **TAKE OVER AS N0CALL…** and **HAND BACK** ([chapter 7](07-systems.md#home-and-relay)).
- **ENCRYPTION · MERCURY**: off by default ([chapter 9](09-on-the-air.md#encryption)).
- **WHAT THIS RADIO CAN DO**: what Hamlib says the radio supports.
- **RADIO CHECK**: the same check as **CHECK**.

## Transmit audio

The **TX audio** light in the status strip says whether the radio's sound card is really
sending audio while HF runs:

| light | means |
|---|---|
| green `TX audio 70%` | the output level is normal |
| amber | the computer is in power-saver mode, Mercury lost its input for a moment, or the level is low and none is saved for this radio yet |
| red `TX audio OFF` | the output is muted or near 0%: the radio keys up and sends nothing |
| red `No sound card` | the card Mercury uses isn't plugged in |
| red `RX audio OFF` | the input is muted: Mercury can't hear anyone |

Tap the light to set the level, and **Save as this radio's level**. The right level depends on
the sound card and the radio, so set it once by the radio's ALC while it sends data, and save
it. Each station keeps its own.

A common trap: GNOME makes a USB sound card the default output, and then the computer's volume
keys turn the radio down. In *Settings → Sound → Output*, pick the computer's own speakers.

### Set drive

**TONE** opens **Set drive**. Mercury holds a 1000 Hz tone at a level you pick while you watch
the radio's ALC, and OffGrid suggests the TX gain that puts Mercury's data peaks there. Mail
pauses while the window is open. The tone stops by itself after 60 seconds, and closing the
window always stops it.

On a TX-500MP the window also reads power, SWR and battery while the tone runs, and says
whether the output is steady.

## The Lab599 TX-500 and TX-500MP

OffGrid uses Lab599's documented CAT protocol (MENU 35 CAT PROTOCOL = **LAB599**, 9600 baud).
On top of the radio screen it adds:

- **Battery**: the voltage at rest. It warns early where the radio may drop out under
  transmit.
- **The radio's clock**: set it from this computer, which matters for FT8 and JS8.
- **Antennas**: name your antennas. Tune and SWR readings are kept per antenna and band. A
  high SWR holds mail until the antenna is checked, and changing antennas offers a TUNE.
- **TX-500 controls**, in *Systems → Setup → Radios and TNCs*: DIG gain, power, tune power, RF
  gain, AGC, squelch, filter, NR, NB, notch, preamp, attenuator, VOX, compressor.
- **Memory channels**: save the VFO, read all 100, keep a copy with the station backup, and
  **Put the comm plan in**, which writes the HF nets of your comm plans into free channels.
- **Radio info** (*Systems → Setup → Radio info*): tunes, SWR and power on transmit, per radio,
  band and antenna.

More detail is in [tx500.md](../tx500.md).
