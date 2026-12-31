"""Import shows exactly what it changes (and changes nothing until asked);
the check after a restore names what a backup can't carry. Temp files and
fake devices only."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import restore_check
import settings_share as ss
import station_backup as sb


def cfg_here(workdir):
    return {"mercury": {"mycall": "AG7JC-4", "workdir": str(workdir), "base_port": 8300, "resume_mail_after": 10,
                        "quick_messages": ["QSL"], "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-4"]},
            "radios": {"KX3": {"hamlib_model": 2045, "baud": 38400, "rigctld_port": 4534, "rigctld_extra_args": [],
                               "device": "/dev/serial/by-id/kx3", "mercury_audio": "plughw:CARD=Device,DEV=0"}},
            "aprs": {"freq_mhz": 144.39, "path": "WIDE1-1", "igate": {"on": True, "server": "custom"}}}


class Changes(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "mercury.ini").write_text("[audio]\ntx_gain_db = -4\n")

    def test_lists_exactly_what_changes_and_changes_nothing(self):
        here = cfg_here(self.d)
        there = cfg_here(self.d)
        there["radios"]["KX3"]["rigctld_port"] = 4536
        there["radios"]["TX-500"] = {"hamlib_model": 2050, "baud": 9600, "rigctld_port": 4538}
        there["mercury"]["resume_mail_after"] = 30
        (self.d / "other.ini").write_text("[audio]\ntx_gain_db = -5\n")
        there["mercury"]["workdir"] = str(self.d)
        doc = ss.collect(there, ["radios", "mercury", "aprs"], call="AG7JC-2")
        doc["parts"]["mercury"]["ini"] = {"audio": {"tx_gain_db": "-5"}}
        before = json.dumps(here, sort_keys=True)
        r = ss.changes(doc, here, "radios")
        self.assertIn("KX3 rigctld_port: 4534 → 4536", r)
        self.assertTrue(any(x.startswith("TX-500: new radio") for x in r))
        m = ss.changes(doc, here, "mercury")
        self.assertIn("resume_mail_after: 10 → 30", m)
        self.assertIn("mercury.ini [audio] tx_gain_db: -4 → -5", m)
        self.assertEqual(ss.changes(doc, here, "aprs"), [])                       # same as mine
        self.assertEqual(json.dumps(here, sort_keys=True), before)                  # nothing touched
        self.assertIn("tx_gain_db = -4", (self.d / "mercury.ini").read_text())

    def test_tx500_setups_travel(self):
        home = self.d / "rp"
        (home / "tx500").mkdir(parents=True)
        (home / "tx500" / "data.json").write_text('{"MA": "020"}')
        cfg = {"radios": {"TX-500": {"hamlib_model": 2050}}}
        with mock.patch.object(ss, "PROFILE_HOME", home):
            doc = ss.collect(cfg, ["setups"])
            self.assertEqual(doc["parts"]["setups"]["TX-500"]["data"], {"MA": "020"})
            self.assertEqual(ss.changes(doc, cfg, "setups"), [])                    # identical: nothing to say
            doc["parts"]["setups"]["TX-500"]["data"] = {"MA": "030"}
            self.assertEqual(ss.changes(doc, cfg, "setups"), ["TX-500 data setup: replaces yours"])

    def test_same_radio_list_everywhere(self):
        import radio_profile
        import systems_page
        self.assertEqual(ss.PROFILE_IDS, systems_page.PROFILE_IDS)
        # the TX-500MP shares Hamlib's Lab599 model; profile_id tells them apart (lab599: mp)
        self.assertEqual(set(ss.PROFILE_IDS.values()) | {"tx500mp"}, set(radio_profile.RADIOS))
        self.assertEqual(ss.rp_id({"hamlib_model": 2050, "lab599": "mp"}), "tx500mp")


class AfterRestore(unittest.TestCase):
    def test_restore_leaves_a_note_once_and_backups_skip_it(self):
        root = Path(tempfile.mkdtemp())
        (root / "config.json").write_text("{}")
        files = {"config.json": b"{}"}
        sb.apply(sb.stage("restore", files), root=root, home=Path(tempfile.mkdtemp()))
        self.assertTrue((root / "restored.json").exists())
        self.assertNotIn("restored.json", [r for r, _p in sb.files_to_keep(root)])
        self.assertIsNotNone(restore_check.take_note(root / "restored.json"))
        self.assertIsNone(restore_check.take_note(root / "restored.json"))          # only once

    def test_items(self):
        asound = Path(tempfile.mkdtemp())
        (asound / "Device").mkdir()
        dev = Path(tempfile.mkdtemp()) / "kx3"
        dev.write_text("")
        cfg = {"tncs": {"Anytone D890UV": {"kind": "rfcomm", "mac": "4D:45:7B:B1:5A:2E", "channel": 2},
                        "TNC4": {"kind": "rfcomm", "mac": "34:81:F4:AA:B2:91", "channel": 1}},
               "tnc_active": "TNC4",
               "radios": {"KX3": {"device": str(dev), "mercury_audio": "plughw:CARD=Device,DEV=0"},
                          "FT-991A": {"device": "/dev/serial/by-id/not-here", "mercury_audio": ""},
                          "TX-500": {"device": str(dev), "mercury_audio": "plughw:CARD=CODEC,DEV=0"}}}
        paired = {"34:81:F4:AA:B2:91"}
        import tnc
        with mock.patch.object(tnc, "DIRECT", True), mock.patch.object(tnc, "reticulum_rfcomm_ports", return_value=[]):
            rows = restore_check.items(cfg, asound=str(asound),
                                       device_info=lambda mac: {"paired": mac in paired},
                                       programs_check=lambda c: [{"name": "Mercury", "needed": True, "here": False},
                                                                 {"name": "Pat", "needed": True, "here": False,
                                                                  "optional": True}])
        by = {r["title"]: r for r in rows}
        self.assertFalse(by["TNC Anytone D890UV"]["ok"])
        self.assertIn("not paired", by["TNC Anytone D890UV"]["detail"])
        self.assertTrue(by["TNC TNC4"]["ok"])
        self.assertTrue(by["KX3"]["ok"])
        self.assertIsNone(by["FT-991A"]["ok"])                 # Dec 30: not plugged in now isn't a to-do
        self.assertIn("not plugged in now", by["FT-991A"]["detail"])
        self.assertIn("sound card CODEC", by["TX-500"]["detail"])
        self.assertEqual(by["Programs"]["detail"], "not installed: Mercury")       # Pat is optional
        self.assertEqual(by["Programs"]["fix"], "programs")


if __name__ == "__main__":
    unittest.main()
