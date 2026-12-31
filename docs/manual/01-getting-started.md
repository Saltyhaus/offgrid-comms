# 1. Getting started

## How a station network fits together

- **Home** is the station your mail goes through, usually the shack, with a big antenna and
  power. It holds mail for field stations that are off the air, passes messages from one field
  station to another, and can send email and text messages for them. Home can be a station
  running the HBlinkX dashboard, or another OffGrid station.
- **Field stations** run OffGrid: a tablet in the truck, a laptop in a go-kit. Each has its own
  callsign with an SSID: `N0CALL-2`, `N0CALL-3`, and so on.
- Messages go **to home**, **through home** to another field station, **straight** to a field
  station (Direct), or through another field station (Relay) when home can't be reached.
- When the shack is off the air, one field station can **stand in for home**
  (*Systems → Setup → Home and relay → Take over as N0CALL…*).

You can start small with HF mail to home only, and turn more on later
(*Systems → Setup → Features*).

## Install

On Ubuntu or Debian with GNOME:

```
git clone https://github.com/Saltyhaus/offgrid-comms.git ~/offgrid-comms-repo
cd ~/offgrid-comms-repo
./install.sh
```

The installer:

1. installs the system packages: GTK 4 and libadwaita for the window, Python, git and a
   compiler (OffGrid builds the mail connector itself), and Hamlib;
2. adds you to `dialout`, the group allowed to use serial ports. Without it a radio's CAT
   cable says "Permission denied". **Log out and back in once.**
3. makes `~/reticulum-venv`, the Python environment the app runs in;
4. copies the app to `~/offgrid-comms` and adds **OffGrid Comms** to the app grid.

It needs the internet for the packages (a phone hotspot is fine). It never touches your
settings. Run it again any time; it only adds what's missing.

## Set up OffGrid

The first start opens **Set up OffGrid**. Nothing is saved until **Finish**, and you can run it
again later from *Systems → Setup → Station → Set up…*.

1. **Welcome.** Pick how you're setting up this computer:
   - **A new station**: walks you through it by hand.
   - **From a station kit**: one file from home fills in most of it (below).
   - **Restore a backup**: this computer becomes a station you backed up before
     ([chapter 8](08-backup-kits-updates.md)).
2. **What you'll use.** A starting point:
   - **Basic**: HF mail only.
   - **Field**: adds the security plan, comm plans, attachments, Direct, Relay, email and
     text, and VHF.
   - **Everything**: all of it.

   You can change single parts later in *Systems → Setup → Features*.
3. **This computer.** What's installed and what's missing, for the parts you picked only.
   **Install missing packages…** asks for your password once. Programs such as Mercury and the
   connector are installed from *Systems → Status and updates → Programs* (see
   [Programs](08-backup-kits-updates.md#programs)).
4. **This station's callsign.** Your callsign with an SSID for this computer: every station
   needs its own (`N0CALL-2`, `N0CALL-3`…). It's who this station is on HF mail and APRS.
5. **Home.** Home's callsign, without an SSID, and a name for it if you like ("Home",
   "Shack").
6. **Radio.**
   - **Pick your rig…**: search Hamlib's list, then **Add this radio**.
   - **Radio profiles…**: set the serial port and the sound card.
   - **Test CAT**: reads the dial frequency, to show the cable works.
   - **VHF (optional)**: **Set up a TNC…** finds and pairs a Bluetooth TNC.
7. **Security plan.** Use home's plan (from the kit, or home's `.fsp` file), **Start my own**,
   or none. See [chapter 5](05-plan-and-nets.md).
8. **Almost done.** A summary, and this station's key as six words. **Save the .pub file…**
   writes the public key for home to add. Give it to home by USB stick.

**Finish** saves everything and restarts OffGrid.

## A station kit

A kit is one file (`.ogkit`) that home makes. It carries:
- home's callsign and public key;
- the list of field stations and their names;
- optionally the security plan, locked with a passphrase;
- comm plans and shared settings.

Home makes one in HBlinkX (**Export station kit**), or in OffGrid with
*Systems → Setup → Station → Make a kit…*.

When you import it, OffGrid shows **home's key as six words**. Compare them with the words on
home's screen. If they match, tap **Same words**: home's key is then trusted, and the plan
imports as verified. A kit you haven't checked can't be used.

A kit holds only public keys, and the plan inside it stays locked. Still, carry it **by USB or
a file share, never over the air**, and give the passphrase separately.

A kit never sets a station's audio levels. Every station's sound card is different, so set
yours with the transmit-audio check ([chapter 3](03-hf-radio.md#transmit-audio)).

## First things to check

- **Systems → Station**: Mercury, the connector and rig control are listed, and say
  **stopped** until HF is on.
- **Radios**: the radio's frequency shows. If it says *not reading the radio*, see
  [Troubleshooting](10-troubleshooting.md#the-radio-isnt-read).
- **Radios → DATA**: puts the radio in its data setup. Save one first
  ([chapter 3](03-hf-radio.md#data-and-voice)).
- **HF USE → MERCURY**: starts Mercury and the connector. The status line says
  **MERCURY LISTENING**.
- Send a short message to home. When home has it, the bubble says **✓✓ delivered**.
