"""Interface profiles (Dec 21): each radio's interfaces become named profiles, nothing lost; a
profile shared by radios stays in step; the LiNK500 is found on its own hub."""
import copy
import os
import tempfile
import unittest
from pathlib import Path

import iface_profiles as ip
import radio_iface as ri

DIGI = "/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_b022f2-if00-port0"
L5 = "/dev/serial/by-id/usb-Silicon_Labs_CP2105_Dual_USB_to_UART_Bridge_Controller_00A1B2C3-if00-port0"


def cfg():
    return {"radios": {
        "FT-991A": {"hamlib_model": 1035, "device": "/dev/serial/by-id/usb-Yaesu-if00", "baud": 38400,
                    "mercury_audio": "plughw:CARD=CODEC,DEV=0", "rigctld_port": 4532},
        "TX-500": {"hamlib_model": 2050, "device": DIGI, "baud": 9600, "mercury_audio": "plughw:CARD=Device,DEV=0",
                   "rigctld_port": 4536, "rigctld_extra_args": ["-C", "rts_state=OFF,dtr_state=OFF"]},
        "KX3": {"hamlib_model": 2045, "device": DIGI, "baud": 38400, "mercury_audio": "plughw:CARD=Device,DEV=0",
                "rigctld_port": 4534, "interface": "digirig-mobile", "ptt": "cat", "rts": "OFF", "dtr": "OFF"},
    }}


class Migrate(unittest.TestCase):
    def test_every_radio_gets_its_box_nothing_lost(self):
        c = cfg()
        before = copy.deepcopy(c)
        self.assertTrue(ip.migrate(c))
        p = ip.profiles(c)
        for r, rc in c["radios"].items():
            self.assertIn(rc["iface_profile"], p, r)
            for k in ("device", "mercury_audio", "baud", "hamlib_model"):
                self.assertEqual(rc.get(k), before["radios"][r].get(k), (r, k))
        self.assertEqual(c["radios"]["TX-500"]["rts"], "OFF")        # held off, as rigctld had it
        # the Digirig the TX-500 and the KX3 both use is one profile
        self.assertEqual(c["radios"]["TX-500"]["iface_profile"], c["radios"]["KX3"]["iface_profile"])
        self.assertEqual(c["radios"]["FT-991A"]["iface_profile"], "FT-991A USB")
        self.assertNotIn("baud", p["FT-991A USB"])                   # the CAT speed stays the radio's
        self.assertFalse(ip.migrate(c))                              # once

    def test_other_remembered_interfaces_kept(self):
        c = cfg()
        c["radios"]["TX-500"].update(interface="digirig-mobile", ptt="cat", rts="OFF", dtr="OFF", interfaces={
            "digirig-mobile": {"device": DIGI}, "link500": {"device": L5, "mercury_audio": "plughw:CARD=Set,DEV=0",
                                                            "ptt": "cat", "rts": "OFF", "dtr": "OFF"}})
        ip.migrate(c)
        names = {q["type"]: n for n, q in ip.profiles(c).items()}
        self.assertIn("link500", names)
        self.assertEqual(ip.profiles(c)[names["link500"]]["device"], L5)


    def test_same_box_set_up_differently_stays_two(self):
        c = cfg()
        c["radios"]["KX3"]["ptt"] = "rts"
        ip.migrate(c)
        self.assertNotEqual(c["radios"]["TX-500"]["iface_profile"], c["radios"]["KX3"]["iface_profile"])


class Shared(unittest.TestCase):
    def test_store_and_apply_keep_radios_in_step(self):
        c = cfg()
        ip.migrate(c)
        name = c["radios"]["TX-500"]["iface_profile"]
        c["radios"]["TX-500"]["mercury_audio"] = "plughw:CARD=Device_1,DEV=0"
        ip.store(c, "TX-500")
        self.assertEqual(c["radios"]["KX3"]["mercury_audio"], "plughw:CARD=Device_1,DEV=0")
        self.assertEqual(c["radios"]["KX3"]["baud"], 38400)            # its own speed untouched
        self.assertEqual(ip.profiles(c)[name]["mercury_audio"], "plughw:CARD=Device_1,DEV=0")

    def test_assign_rename_remove(self):
        c = cfg()
        ip.migrate(c)
        p = ip.profiles(c)
        p["LiNK500"] = ip.link500_profile({"device": L5, "card": "plughw:CARD=Set,DEV=0"})
        ip.assign(c, "TX-500", "LiNK500")
        rc = c["radios"]["TX-500"]
        self.assertEqual((rc["device"], rc["mercury_audio"], rc["interface"], rc["ptt"], rc["rts"], rc["dtr"]),
                         (L5, "plughw:CARD=Set,DEV=0", "link500", "cat", "OFF", "OFF"))
        self.assertEqual(rc["baud"], 9600)
        with self.assertRaises(ValueError):
            ip.remove(c, "LiNK500")                                  # the TX-500 uses it
        ip.rename(c, "LiNK500", "LiNK500 (TX-500)")
        self.assertEqual(rc["iface_profile"], "LiNK500 (TX-500)")
        with self.assertRaises(ValueError):
            ip.rename(c, "LiNK500 (TX-500)", "FT-991A USB")
        self.assertIn("rts_state=OFF", " ".join(ri.args(rc, find_cm108=lambda *_: "")))


class FindLink500(unittest.TestCase):
    def test_found_on_its_hub(self):
        root = Path(tempfile.mkdtemp())
        devs = root / "bus" / "usb" / "devices"
        devs.mkdir(parents=True)
        hub = root / "devices" / "pci0" / "usb1" / "1-2"
        teensy, cp = hub / "1-2.1", hub / "1-2.2"
        for d, v, p in ((teensy, "16c0", "0483"), (cp, "10c4", "ea70")):
            d.mkdir(parents=True)
            (d / "idVendor").write_text(v)
            (d / "idProduct").write_text(p)
        (teensy / "1-2.1:1.0" / "tty" / "ttyACM0").mkdir(parents=True)
        (cp / "1-2.2:1.0" / "ttyUSB0").mkdir(parents=True)
        (cp / "1-2.2:1.1" / "ttyUSB1").mkdir(parents=True)
        os.symlink(teensy, devs / "1-2.1")
        os.symlink(cp, devs / "1-2.2")
        byid = root / "by-id"
        byid.mkdir()
        f = ip.find_link500(sys_root=root, by_id=byid)
        self.assertEqual(len(f), 1)
        self.assertEqual((f[0]["device"], f[0]["ptt_line"], f[0]["tnc"]), ("/dev/ttyUSB0", "/dev/ttyUSB1", "/dev/ttyACM0"))


if __name__ == "__main__":
    unittest.main()
