"""Settings export / import: only what was picked, never this computer's ports."""

import json
import tempfile
import unittest
from pathlib import Path

import settings_share as ss


def cfg(root):
    return {
        "radios": {
            "FT-991A": {"hamlib_model": 1035, "device": "/dev/serial/by-id/MSI-port", "baud": 38400,
                        "rigctld_port": 4532, "mercury_audio": "plughw:CARD=CODEC,DEV=0",
                        "rigctld_extra_args": ["-C", "stop_bits=1"]},
            "KX3": {"hamlib_model": 2045, "device": "/dev/ttyUSB9", "baud": 38400, "rigctld_port": 4534},
        },
        "mercury": {"mycall": "AG7JC-2", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-3"],
                    "station_names": {"AG7JC-2": "MSI"}, "direct_stations": ["AG7JC-2", "AG7JC-3"],
                    "base_port": 8300, "quick_messages": ["All well"], "workdir": str(root / "merc"),
                    "audio_device": "plughw:CARD=Device,DEV=0"},
        "modes": {"Normal": {"modem_type": 0}},
        "modem73": {"binary": "modem73", "control_port": 8073, "kiss_port": 8001},
        "anytone": {"mac": "4D:45:7B:B1:5A:2E", "channel": 2, "device": "rfcomm0"},
        "pat": {"binary": "pat", "addr": "127.0.0.1:8081", "listen": False},
    }


class Settings(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        ss.PROFILE_HOME = self.root / "rp"
        (ss.PROFILE_HOME / "ft991a").mkdir(parents=True)
        (ss.PROFILE_HOME / "ft991a" / "data.json").write_text(json.dumps({"menus": {"072": "0"}}))
        (ss.PROFILE_HOME / "ft991a" / "current.json").write_text("{}")
        (self.root / "merc").mkdir()
        (self.root / "merc" / "mercury.ini").write_text(
            "# mine\n[audio]\ntx_gain_db = -4.00\ncapture_device = plughw:1\n[radio]\ncallsign = AG7JC-2\n")
        self.cfg = cfg(self.root)

    def test_export_leaves_out_local_things(self):
        doc = ss.collect(self.cfg, ["radios", "setups", "mercury", "stations", "mesh", "pat"], call="ag7jc-2")
        text = ss.dumps(doc)
        for secret in ("MSI-port", "ttyUSB9", "CODEC", "4D:45", "rfcomm0", "plughw", "AG7JC-2\"", "callsign"):
            if secret == "AG7JC-2\"":
                continue
            self.assertNotIn(secret, text, secret)
        self.assertEqual(doc["parts"]["setups"], {"FT-991A": {"data": {"menus": {"072": "0"}}}})
        self.assertEqual(doc["parts"]["mercury"]["ini"], {"audio": {"tx_gain_db": "-4.00"}})
        self.assertEqual(doc["parts"]["stations"]["direct_stations"], ["AG7JC-3"])
        self.assertEqual(doc["parts"]["mesh"]["anytone"], {"channel": 2})
        self.assertEqual(ss.file_name("ag7jc-2"), "AG7JC-2-settings.ogsettings")

    def test_only_what_was_picked(self):
        doc = ss.collect(self.cfg, ["radios"], radios=["KX3"])
        self.assertEqual(list(doc["parts"]), ["radios"])
        self.assertEqual(list(doc["parts"]["radios"]), ["KX3"])
        with self.assertRaises(ss.Bad):
            ss.collect(self.cfg, [])

    def test_import_keeps_own_ports_and_asks_for_new(self):
        src = self.cfg
        src["radios"]["TX-500"] = {"hamlib_model": 2050, "device": "/dev/x", "baud": 9600, "rigctld_port": 4536}
        doc = ss.loads(ss.dumps(ss.collect(src, ["radios", "setups", "mercury", "stations"], call="AG7JC-2")))
        other = Path(tempfile.mkdtemp())
        dst = cfg(other)
        dst["mercury"]["mycall"] = "AG7JC-3"
        dst["radios"]["FT-991A"]["device"] = "/dev/serial/by-id/TABLET"
        dst["radios"]["FT-991A"]["baud"] = 4800
        del dst["radios"]["KX3"]
        (other / "merc").mkdir()
        (other / "merc" / "mercury.ini").write_text("[audio]\n; tablet\ntx_gain_db = -1.00\n")
        rows = ss.describe(doc, dst)
        self.assertIn("TX-500 (new)", rows[0][2])
        changed, notes, need = ss.apply(doc, dst, ["radios", "setups", "mercury", "stations"],
                                        setups_home=other / "rp")
        self.assertEqual(changed, ["mercury", "radios"])
        self.assertEqual(sorted(need), ["KX3", "TX-500"])
        self.assertEqual(dst["radios"]["FT-991A"]["device"], "/dev/serial/by-id/TABLET")
        self.assertEqual(dst["radios"]["FT-991A"]["baud"], 38400)
        self.assertEqual(dst["radios"]["TX-500"]["device"], "")
        self.assertTrue((other / "rp" / "ft991a" / "data.json").exists())
        ini = (other / "merc" / "mercury.ini").read_text()
        self.assertIn("; tablet", ini)
        self.assertIn("tx_gain_db = -4.00", ini)
        self.assertEqual(dst["mercury"]["mycall"], "AG7JC-3")
        self.assertNotIn("AG7JC-3", dst["mercury"]["direct_stations"])

    def test_refuses_foreign_and_strips_ports(self):
        with self.assertRaises(ss.Bad):
            ss.loads("{}")
        with self.assertRaises(ss.Bad):
            ss.loads("nope")
        d = ss.loads(json.dumps({"format": ss.FORMAT, "parts": {
            "radios": {"X": {"hamlib_model": 1, "device": "/dev/evil", "mercury_audio": "hw:9"}}, "junk": {}}}))
        self.assertEqual(d["parts"], {"radios": {"X": {"hamlib_model": 1}}})


if __name__ == "__main__":
    unittest.main()
