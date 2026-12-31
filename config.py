"""
OffGrid Comms - configuration

All persistent settings live in ~/.config/offgrid-comms/config.json.
A default config is written the first time the app runs. Edit the JSON
by hand (or through the app's Settings, once you add one) to fill in
your real serial device paths -- the placeholders below WILL NOT WORK
until you point them at your actual radios.

To find a stable device path for each radio, plug it in one at a time and run:

    ls -l /dev/serial/by-id/

Use the by-id path (not /dev/ttyUSB0) so it doesn't shift around if you
plug things in a different order.
"""

import json
import os
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "offgrid-comms"
CONFIG_PATH = CONFIG_DIR / "config.json"

# Hamlib model numbers, confirmed current (Hamlib 4.7.1):
#   FT-991A  -> 1035
#   KX3      -> 2045
#   TX-500   -> 2050
DEFAULT_CONFIG = {
    "callsign": "",            # filled in by the first-run setup
    "last_backup": 0,          # Systems > Station > Back up (only the time; the file is yours)
    "venv_bin": str(Path.home() / "reticulum-venv" / "bin"),
    "meshchatx": {
        "host": "0.0.0.0",
        "port": 8000,
        "storage_dir": str(Path.home() / ".local" / "share" / "meshchatx"),
        # MeshChatX serves its own self-signed TLS cert by default -- the
        # "Open MeshChatX" button needs https:// or the browser just gets
        # a connection reset. Set to "http" if you've reconfigured it plain.
        "scheme": "https",
    },
    "modem73": {
        "binary": "modem73",
        "control_host": "127.0.0.1",
        "control_port": 8073,
        "kiss_port": 8001,
    },
    # The Anytone AT-D890UV's built-in Bluetooth SPP KISS TNC. This does NOT
    # go through modem73 or rigctld -- the radio does its own AFSK/KISS
    # framing in firmware. Reticulum's KISSInterface (already defined in
    # ~/.reticulum/config) just needs /dev/rfcommN to exist; rnsd's own
    # interface-reconnect logic picks it up once it's bound, no restart
    # needed. `rfcomm bind`/`release` require root -- see the sudoers note
    # in bt_kiss.py for running this without a password prompt each time.
    "anytone": {
        "mac": "",
        "channel": 2,
        "device": "rfcomm0",
        "rfcomm_bin": "/usr/bin/rfcomm",
    },
    # your radios: none until you add one (Radio profiles > Add a radio starts from a known
    # Hamlib rig; known-good rig control for some is in radio_devices.TUNING)
    "radios": {},
    # Mode presets sent live over modem73's control port via set_config.
    # modem_type: 0=OFDM, 1=MFSK, 2=ROBUST(RDM)
    # robust_mode numbering (see CONTROL_PORT.md get_config):
    #   0 RDM-1200  1 RDM-600  2 RDM-300  3 RDMN-300  4 RDMN-150  10 RDM-800
    "modes": {
        "Fast": {
            "description": "Best conditions, highest throughput",
            "modem_type": 0,
            "modulation": "QAM64",
            "code_rate": "3/4",
        },
        "Normal": {
            "description": "Everyday default",
            "modem_type": 0,
            "modulation": "QPSK",
            "code_rate": "1/2",
        },
        "Robust": {
            "description": "NVIS / fading HF path",
            "modem_type": 2,
            "robust_mode": 1,  # RDM-600
        },
        "Emergency": {
            "description": "Weakest signal, narrowest bandwidth",
            "modem_type": 2,
            "robust_mode": 4,  # RDMN-150
        },
    },
    # Mercury HF modem + mercury-connector: HF mail to/from the hamshack.
    # mycall is this machine's Mercury identity (tablet AG7JC-3, MSI
    # AG7JC-2; the first-run setup fills it in). It can carry an SSID because
    # Mercury, unlike modem73, accepts one. peers = who the connector
    # calls when there's mail queued (home). field_stations = the
    # portable stations that home relays to via the "to:" header.
    # audio_device is the ALSA device used unless a radio sets its own
    # "mercury_audio" -- use "Sound cards" in the panel to list them.
    "mercury": {
        "mycall": None,
        "peers": [],               # home; the first-run setup (or a station kit) fills these in
        "field_stations": [],
        # your names for them on the Messages tab, e.g. {"AG7JC-2": "MSI"} (Systems > Stations)
        "station_names": {},
        "binary": "mercury",
        "connector_binary": str(Path.home() / "mercury-connector" / "mercury-connector"),
        # where Systems > Programs > Install… builds it from (your own fork/Forgejo works too)
        "connector_repo": "https://github.com/Saltyhaus/mercury-connector-fork.git",
        "connector_branch": "multi-peer",
        # home's published status (e.g. the hf-contact.json its website serves),
        # to check this Mercury matches home's version. Empty = no check.
        "home_status_url": "",
        "audio_device": "plughw:CARD=Device,DEV=0",
        "base_port": 8300,
        "extra_args": ["-G"],
        "retry_wait": None,
        "rx_acq_fold": False,       # Systems > Audio > Lighter listening (Mercury 1.9.29+)
        # Pause mail lends Mercury to HF Contact, Pat & co.; mail comes back
        # on its own once nothing has used Mercury for this long (seconds).
        # 0 = only when you press Resume mail.
        "resume_mail_after": 600,
        "outgoing_dir": str(Path.home() / "hf_spool" / "outgoing"),
        "incoming_dir": str(Path.home() / "hf_spool" / "incoming"),
        # copies of what we queued, so the panel shows both sides of the chat
        "sent_dir": str(Path.home() / "hf_spool" / "sent"),
        "workdir": str(CONFIG_DIR / "mercury"),
        "startup_timeout": 20,
        # hf_sync's dashboard only accepts known categories, so keep this
        # "status" unless the hamshack database gains new ones
        "category": "status",
        "attach_gps": True,
        "quick_messages": ["All well", "On the move", "Arrived at camp", "Running late, all OK"],
    },
    # While Mercury or modem73 is running, block automatic suspend so a
    # transmission or ARQ session isn't cut off. Lid close still suspends.
    # Pat on the HF Mail tab: pauses mail and runs Pat on this Mercury, so
    # you can use Winlink P2P (pat connect varahf:///AG7JC) or an RMS.
    # Pat's own config must have varahf pointing at Mercury (127.0.0.1,
    # cmdPort = mercury base_port, dataPort = base_port + 1).
    "pat": {
        "binary": "pat",
        # Pat's page, on this computer only (it has no password)
        "addr": "127.0.0.1:8081",
        # also let other stations connect to you while Pat is on
        "listen": False,
    },
    # The Net (net.py): Mercury's broadcast chat on its broadcast port, the same lines Mercury's GUI
    # sends. start: "auto" -- when Mercury starts | "manual" -- Start on the Net tab. grid: put the
    # grid square in "I'm here" (off: no location on the air). Sending only by hand, EMCON 3 or lower.
    "net": {"enabled": False, "start": "auto", "grid": False, "port": 8100},
    # Updates: OffGrid checks quietly whether the git checkout has news
    # (never prompts, silent when offline) and offers Update on Systems.
    "updates": {"repo": "~/offgrid-comms-repo", "check_hours": 6, "last_told": ""},
    # OTHER APPS on the HF switch: WSJT-X / JS8Call share the radio through
    # rigctld (set them to "Hamlib NET rigctl", 127.0.0.1:<rigctld_port>).
    # Paths are only needed if they aren't on the PATH (an AppImage, say).
    "other_apps": {"wsjtx": "", "js8call": "", "gridtracker": "", "with_gridtracker": True},
    # APRS chat over the TNC in use (Radio tab > VHF > APRS). call: blank = mercury.mycall.
    # freq_mhz is only a reminder -- the TNC can't tune the radio.
    # position: mode off | manual | auto (every every_min); follow_plan: automatic positions and the
    # public iGate only at EMCON 1 and level 1. igate: server public (rotate.aprs2.net) | custom.
    "aprs": {"call": "", "freq_mhz": 144.39, "path": "WIDE1-1,WIDE2-1", "follow_plan": True,
             "position": {"mode": "off", "every_min": 30, "grid_only": False, "symbol": "/[",
                          "comment": "OffGrid"},
             "igate": {"on": False, "server": "public", "host": "", "port": 14580, "passcode": "",
                       "beacon": False}},
    # photos and small files in HF messages: the most one may put on the air
    "attachments": {"max_kb": 50},
    # Systems > Features: switch parts of OffGrid off (hidden, nothing deleted)
    "features": {"fsp": True, "plans": True, "attachments": True, "direct": True, "relay": True, "outside": True,
                 "other_apps": True, "mesh": True},
    "emcon": 1,             # 1 routine, 2 essential, 3 silence, 4 blackout (Radio tab)
    # Systems > GPS: grid square in the status line; grid to WSJT-X/JS8Call (off unless asked, per machine)
    "gps": {"show_grid": False, "send_grid": False, "js8_api_port": 2442,
            # location with messages: off | grid | exact (the pin in the compose bar flips it for one message)
            "loc_hf": "exact", "loc_outside": "off", "aprs_ok": False},
    "keep_awake_while_hf": True,
    "last_radio": None,
    "last_mode": "Normal",
    "window": {"always_on_top": False},
    # Screen profile. "auto" picks "touch" when a touchscreen is present
    # (the FZ-M1 tablet) and "desktop" otherwise (the MSI laptop), so the
    # same code and config shape work on both. "scale" overrides the
    # touch profile's size multiplier (null = 1.75); bump it up or down
    # if text is too small/large on a given screen.
    # gtk_scale: extra text size for the GTK window on top of GNOME's own
    # scaling (null = 1.2 on touch, 1.0 on desktop). scale is the Tk one.
    "ui": {"profile": "auto", "scale": None, "gtk_scale": None},
    # Which window to open: "gtk" (GTK 4, native Wayland + touch) or "tk"
    # (the original). OGC_UI=gtk|tk in the environment overrides this.
    "ui_toolkit": "gtk",
}


_loaded_mtime = None          # mtime of config.json when we last read or wrote it


def _mtime():
    try:
        return CONFIG_PATH.stat().st_mtime_ns
    except OSError:
        return None


def load_config():
    global _loaded_mtime
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))

    with open(CONFIG_PATH, "r") as f:
        cfg = json.load(f)
    _loaded_mtime = _mtime()

    # backfill any keys added in a newer version of this app
    def merge(defaults, current):
        for k, v in defaults.items():
            if k not in current:
                current[k] = v
            elif isinstance(v, dict) and isinstance(current[k], dict):
                merge(v, current[k])
        return current

    cfg = merge(json.loads(json.dumps(DEFAULT_CONFIG)), cfg)
    import radio_iface
    if radio_iface.migrate_config(cfg):          # radio interfaces (patch 158): same rigctld, new fields
        keep = CONFIG_PATH.with_name("config.before-interfaces.json")
        if not keep.exists():
            try:
                import shutil
                shutil.copy2(CONFIG_PATH, keep)
            except OSError:
                pass
    import iface_profiles
    if iface_profiles.migrate(cfg):              # interface profiles (Dec 21): each radio's boxes, by name
        keep = CONFIG_PATH.with_name("config.before-iface-profiles.json")
        if not keep.exists() and CONFIG_PATH.exists():
            try:
                import shutil
                shutil.copy2(CONFIG_PATH, keep)
            except OSError:
                pass
    return cfg


def changed_on_disk():
    """config.json was edited by someone else since we read or wrote it."""
    m = _mtime()
    return _loaded_mtime is not None and m is not None and m != _loaded_mtime


def reload_into(cfg):
    """Re-read config.json into the running app's dict, in place (so the
    stack and pages that hold it see the new values). Returns False and
    changes nothing if the file doesn't parse -- half-saved edits included."""
    try:
        new = load_config()
    except (OSError, ValueError):
        return False
    cfg.clear()
    cfg.update(new)
    return True


def save_config(cfg, changed=None):
    """Write the config. changed: the top-level keys the app itself changed
    (e.g. ["last_radio"]). If config.json was edited while the app ran, only
    those keys are written into the edited file and everything else is
    taken from it -- the app never overwrites your edits with its old copy."""
    global _loaded_mtime
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    data = cfg
    if changed is not None and changed_on_disk():
        try:
            with open(CONFIG_PATH) as f:
                data = json.load(f)
        except (OSError, ValueError):
            return                      # half-saved / broken edit: leave it alone, try again later
        for k in changed:
            data[k] = cfg.get(k)
    tmp_path = CONFIG_PATH.with_suffix(".json.tmp")
    with open(tmp_path, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp_path, CONFIG_PATH)
    _loaded_mtime = _mtime()
    if data is not cfg:
        reload_into(cfg)


def window_size(cfg, default):
    """(width, height, maximized) to open at: the size the window was last
    closed at (cfg["window_size"]), else the default. Never below the minimum."""
    saved = cfg.get("window_size") if isinstance(cfg.get("window_size"), dict) else {}
    try:
        w, h = int(saved.get("w") or 0), int(saved.get("h") or 0)
    except (TypeError, ValueError):
        w = h = 0
    if w < 360 or h < 480:
        w, h = default
    return w, h, bool(saved.get("max"))
