"""A backup has to put a station back. Two guards:

1. Every place OffGrid keeps something under home is listed here as either
   in the backup or out of it (with why). A new file that writes somewhere
   new fails this test until someone decides.
2. Back up a set-up station, reset it, restore: radios, TNCs, APRS
   callsign, plans and their levels, comm plans, radio DATA/VOICE setups,
   Pat / Reticulum / MeshChatX identity -- all back.
"""

import json
import re
import tempfile
import unittest
from pathlib import Path

import station_backup as sb

HERE = Path(__file__).resolve().parent

# file -> what it keeps under home, and whether a backup carries it
PLACES = {
    "config.py": "in: ~/.config/offgrid-comms (settings: radios, TNCs, APRS, peers, features...)",
    "comm_plans.py": "in: ~/.config/offgrid-comms/plans",
    "outside_field.py": "in: ~/.config/offgrid-comms/outside.json",
    "station_backup.py": "the backup itself",
    "radio_profile.py": "in: ~/.local/share/radio-profile and ~/.config/radio-profile",
    "systems_page.py": "in: radio-profile setups (reads); the repo/connector paths are programs, reinstalled",
    "settings_share.py": "in: reads radio-profile setups to share them",
    "process_manager.py": "out: pat-config.json is made fresh from Pat's config (which is in) on each start; "
                          "program paths are reinstalled",
    "programs.py": "out: installed programs -- Install… brings them back",
    "programs_gtk.py": "out: only shows ~ in place of the home folder in text",
    "mercury_update.py": "out: the Mercury source clone (~/mercury, ~/src/mercury) is a program, built again by "
                         "Update…; its version table cache is in the config dir (in)",
    "app_pins.py": "out: the programs themselves (Pat, WS, the AppImages) -- Install… gets them again",
    "other_apps.py": "in: WSJT-X / WS / JS8Call settings (~/.config/*.ini, HOME_EXTRAS); their logs stay out",
    "aprs.py": "out: APRS messages (no messages in a backup, by choice)",
    "net.py": "out: Net lines and stations heard (no messages in a backup, by choice)",
    "attachments.py": "out: received files (messages)",
    "hf_mail.py": "out: deleted-mail trash (messages)",
    "signal_log.py": "out: signal history (a log)",
    "gtk_app.py": "out: the log file",
    "app.py": "out: the log file (old Tk app)",
    "tnc.py": "out: the KISS link is made on each start; Reticulum's config is in (HOME_EXTRAS)",
    "tnc_gtk.py": "out: only mentions ~/.reticulum/config in text",
    "plans_gtk.py": "out: only finds the USB stick",
    "markers.py": "out: map markers (like messages: not in a backup, by choice)",
    "map_areas.py": "out: street map areas (big; COPY TO USB carries them) and the pmtiles tool (a program)",
    "pmtiles_file.py": "out: only an example path in its notes",
    "data_setup.py": "in: reads the radio-profile DATA setups (radio_profile.py keeps them, backed up)",
    "radio_settings_gtk.py": "in: Mercury's TX gain in mercury.ini (workdir; station_backup keeps mercury.ini)",
    "mercury_check.py": "out: only reads mercury.ini ([crypto] mode) and ~/.config/mercury; writes nothing",
    "meshchatx_api.py": "in: ~/.config/offgrid-comms/meshchatx.env (MeshChatX's login password, 0600; the "
                        "backup is locked with its passphrase, like the station key)",
    "mercury_crypto.py": "in: keys/mercury/ (station.key, peers/) sits under keys/, which the backup carries",
}
PAT = re.compile(r"Path\.home\(\)|XDG_(CONFIG|DATA|STATE|CACHE)_HOME|[\"']~/")


class EveryPlaceDecided(unittest.TestCase):
    def test_no_new_place_without_a_decision(self):
        found = sorted(p.name for p in HERE.glob("*.py")
                       if not p.name.startswith("test_") and PAT.search(p.read_text(errors="replace")))
        new = [f for f in found if f not in PLACES]
        self.assertEqual(new, [], "these keep something under home -- add each to PLACES as in (and to "
                                  "station_backup) or out (and why)")

    def test_ins_really_are_in_the_backup(self):
        bases = {base for _w, base, _i in sb.HOME_EXTRAS}
        for b in (".local/share/radio-profile", ".config/radio-profile", ".config/pat", ".reticulum",
                  ".local/share/meshchatx"):
            self.assertIn(b, bases)


def set_up(home):
    root = home / ".config" / "offgrid-comms"
    (root / "keys").mkdir(parents=True)
    (root / "fsp").mkdir()
    (root / "plans").mkdir()
    cfg = {"mercury": {"mycall": "AG7JC-3", "peers": ["AG7JC"]},
           "radios": {"FT-991A": {"hamlib_model": 1035, "device": "/dev/serial/by-id/usb-Silicon_Labs_CP2105",
                                  "baud": 38400, "rigctld_port": 4532}},
           "tnc": {"profiles": {"TNC4": {"mac": "34:81:F4:00:00:01", "aprs_call": "AG7JC-9"}}},
           "aprs": {"igate": {"beacon": True}}}
    (root / "config.json").write_text(json.dumps(cfg))
    (root / "keys" / "station.key").write_text("PRIVATE")
    (root / "keys" / "trusted.json").write_text('{"AG7JC": "pub"}')
    (root / "fsp" / "family.json").write_text('{"name": "Family"}')
    (root / "fsp_state.json").write_text('{"active": "family", "levels": {"family": {"level": 2}}}')
    (root / "plans" / "ares.json").write_text('{"name": "ARES"}')
    (root / "pace.json").write_text("{}")
    (home / ".local/share/radio-profile/FT-991A").mkdir(parents=True)
    (home / ".local/share/radio-profile/FT-991A/data.json").write_text('{"menu": 1}')
    (home / ".config/radio-profile").mkdir(parents=True)
    (home / ".config/radio-profile/FT-991A.ini").write_text("[rig]\nmodel=1035")
    (home / ".config/radio-profile/FT-991A-labels.txt").write_text("DATA")
    (home / ".config/pat").mkdir(parents=True)
    (home / ".config/pat/config.json").write_text('{"mycall": "AG7JC"}')
    (home / ".reticulum/storage/identities").mkdir(parents=True)
    (home / ".reticulum/config").write_text("[reticulum]")
    (home / ".reticulum/storage/transport_identity").write_bytes(b"ID")
    (home / ".local/share/meshchatx").mkdir(parents=True)
    (home / ".local/share/meshchatx/identity").write_bytes(b"MESH")
    return root


class ResetThenRestore(unittest.TestCase):
    def test_everything_comes_back(self):
        home = Path(tempfile.mkdtemp())
        root = set_up(home)
        before = {str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*") if p.is_file()}
        b = sb.build("AG7JC-3", "correct horse", root=root, home=home)
        dirs = dict(root=root, home=home, data_dir=home / ".local/share/offgrid-comms",
                    profile_dir=home / ".local/share/radio-profile", profile_conf_dir=home / ".config/radio-profile")
        sb.apply(sb.stage("reset"), **dirs)
        self.assertFalse((home / ".config/radio-profile").exists())
        self.assertNotIn("radios", (root / "config.json").read_text() if (root / "config.json").exists() else "")
        sb.apply(sb.stage("restore", sb.open_backup(b, "correct horse")), **dirs)
        for rel, data in before.items():
            p = home / rel
            self.assertTrue(p.is_file(), f"{rel} not put back")
            self.assertEqual(p.read_bytes(), data, rel)
        cfg = json.loads((root / "config.json").read_text())
        self.assertIn("FT-991A", cfg["radios"])
        self.assertEqual(cfg["tnc"]["profiles"]["TNC4"]["aprs_call"], "AG7JC-9")


if __name__ == "__main__":
    unittest.main()
