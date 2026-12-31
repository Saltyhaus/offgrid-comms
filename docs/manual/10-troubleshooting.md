# 10. Troubleshooting

Start with the **Log** (*Systems → Station → Log*). It shows everything OffGrid and the radio
programs say, newest last. **Save** writes it to `~/offgrid-comms-log.txt` so you can share it.

Then **Check…** (*Systems → Setup → Station → Check or reset*) lists what this computer has and
what's missing: radios, ports, sound cards, programs, the serial port group, the station key.

## The radio isn't read

The radio screen says **NOT READING THE RADIO**, or the log shows rig control errors.

- **"Permission denied" on the serial port.** Your user isn't in `dialout`. `install.sh` adds
  you, and you have to **log out and back in** once. Check with `groups`: `dialout` should be
  in the list.
- **The cable isn't found.** Use the port's `/dev/serial/by-id/...` name in Radio profiles. It
  stays the same between reboots and USB sockets.
- **brltty takes the port.** On some Ubuntu installs the braille-display service grabs CP210x
  USB serial chips, which many CAT cables use. If you don't use a braille display:
  `sudo apt remove brltty`.
- **ModemManager probes the port.** On a computer with no cell modem:
  `sudo systemctl disable --now ModemManager`.
- **Wrong rig or speed.** **Test CAT** in Radio profiles reads the dial frequency. The KX3 is
  Hamlib model 2045 at 38400, the FT-991A model 1035, the TX-500 9600 baud.
- **Two programs on one radio.** Only one rig control program can hold a serial port. OffGrid
  stops a leftover one of its own before it starts, but another program (fldigi, a second
  rigctld) has to be closed by you.

## The radio keys up but nobody answers

Look at the **TX audio** light ([chapter 3](03-hf-radio.md#transmit-audio)).

- **Red `TX audio OFF`**: the sound card's output is muted. GNOME often makes a newly plugged
  USB card the default output, and then the volume keys turn it down. Pick the computer's own
  speakers in *Settings → Sound → Output*, then tap the light and **Set to N%**.
- **Amber, power-saver**: switch the computer to **Balanced**.
- **The level is wrong for this radio**: use **TONE** (Set drive) and watch the ALC.

## Mail doesn't go out

- **HF USE** has to be on **MERCURY**, and the status line should say **MERCURY LISTENING**.
- At **EMCON 3**, mail waits for **Send now**. At **EMCON 4** nothing goes out.
- **Pause mail** is on: resume it from the Mail menu.
- Both ends need a Mercury version that connects. **VERSIONS** on *Systems → Station* says
  whether yours connects to home's.
- The connector must be the `multi-peer` build. *Programs → mercury-connector → Install…*
  builds it.

## PTT on a CM108 sound card or AIOC doesn't key

OffGrid's rule `/etc/udev/rules.d/60-offgrid-cm108.rules` lets your user key the sound card's
PTT. When you pick CM108 PTT and the rule is missing, OffGrid offers to install it. It asks for
your password and adds you to the `audio` group. To check it by hand:

```
sudo udevadm verify /etc/udev/rules.d/60-offgrid-cm108.rules
ls -l /dev/hidraw*        # the radio's should be group audio
```

## A Bluetooth TNC won't connect

- Turn the TNC off and on, and make sure no phone is connected to it.
- **TNCs → Set up…** again: it pairs again and redoes the system rule.
- A UV-PRO in dual watch or scan misses packets. OffGrid shows **DUAL!** or **SCAN!**.

## FT8 or JS8 doesn't decode

The clock is more than a second off. *Systems → Setup → GPS and clock* says how far. With a USB
GPS, **GPS support** in Programs sets up gpsd and chrony, so the clock comes from the GPS
when there's no internet.

## After restoring a backup

- Run **Check…**: it lists what a backup can't carry.
- Pair Bluetooth TNCs again (**TNCs → Set up…**).
- Connect each radio once, so its port is found.
- Programs aren't in a backup: **Programs → Install…**, or `offgrid-programs install --missing`.

## Reporting a problem

Open an issue on GitHub. Include the saved log, what you did, and what you expected. Before you
post it, read the log for anything private: addresses, phone numbers, contact names.
