# Other apps, GPS clock and radio profiles

## OTHER APPS (WSJT-X, JS8Call, GridTracker)

The HF switch has a fourth position, **OTHER APPS**. It stops Mercury,
the connector and modem73 (they hold the sound card) and keeps **rig
control (rigctld)** running for the radio, so the other apps share the
radio through it. Mail waits in the outbox; mesh over the internet and the
Anytone TNC keeps running (Reticulum on HF pauses: it needs the same radio).

One-time setup in WSJT-X and in JS8Call: **File > Settings > Radio**

- Rig: **Hamlib NET rigctl**
- Network Server: **127.0.0.1:4534** for the KX3 (the radio's
  `rigctld_port`; Radio profiles shows it)
- PTT method: **CAT**
- Audio (Audio tab): the radio's sound card (the Digirig)

OffGrid reads their settings and tells you if one still talks to the
radio on its own. **Open** on the Radio tab lends the radio and starts the
app; GridTracker opens with it (switch on the Radio tab). When the radio
app closes, OffGrid asks "Back to mail?" -- it never takes the radio back
by itself. Programs not on the PATH (an AppImage): put the path in
config.json, `other_apps.wsjtx` / `js8call` / `gridtracker`.

## GPS and clock

Systems shows **GPS** (grid square) and **Clock** (where the time comes
from, and how far off it is). No GPS is grey and quiet -- never a warning.
The only warning is the clock more than a second off while the radio is
lent (FT8/JS8 stop decoding).

Check on a machine with a GPS:

```
gpspipe -w -n 5 | grep -m1 TPV        # gpsd has a fix
chronyc sources                       # a GPS / NMEA / SHM line, marked * when used
chronyc tracking | grep -E "Reference|System time"
```

If chrony doesn't list GPS (the tablet is set up already; this is for a
GPS dongle on another computer):

```
sudo apt install gpsd chrony
echo 'GPSD_OPTIONS="-n"' | sudo tee -a /etc/default/gpsd
printf 'refclock SHM 0 refid GPS offset 0.2 delay 0.2\n' | sudo tee /etc/chrony/conf.d/gps.conf
sudo systemctl restart gpsd chrony
```

(chrony uses internet time when there is some and the GPS when there
isn't. NMEA time is good to about a tenth of a second, plenty for FT8.)

## Radio profiles

Systems > Station > **Radio profiles**: each radio's rig (from Hamlib's
own list), serial port (by its /dev/serial/by-id name), speed, sound card
for Mercury and rig control port, with **Test CAT** (reads the frequency)
and **Test tone** (Level check). **Use** makes it the radio OffGrid uses;
**Add a radio** for the TX-500 or anything else.
