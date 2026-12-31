import unittest

import config
import radio_devices as rd


class Radios(unittest.TestCase):
    def test_no_made_up_radios(self):
        self.assertEqual(config.DEFAULT_CONFIG["radios"], {})

    def test_known_rigs_get_the_proven_tuning(self):
        r = rd.for_model(1035, 4540)                            # FT-991
        self.assertEqual((r["hamlib_model"], r["baud"], r["rigctld_port"], r["device"]), (1035, 38400, 4540, ""))
        self.assertIn("serial_handshake=Hardware", " ".join(r["rigctld_extra_args"]))
        r["rigctld_extra_args"].append("x")                    # a copy, not the table
        self.assertNotIn("x", rd.TUNING[1035]["rigctld_extra_args"])
        self.assertEqual(rd.for_model(2045)["rigctld_extra_args"], [])   # KX3: nothing extra
        self.assertEqual(rd.for_model(2050)["baud"], 9600)              # TX-500: 9600 (Lab599 manual)
        own = {"hamlib_model": 1035, "device": "/dev/x", "baud": 19200, "rigctld_extra_args": ["-C", "mine=1"]}
        rd.tune(own)
        self.assertEqual((own["baud"], own["rigctld_extra_args"]), (19200, ["-C", "mine=1"]))  # yours wins

    def test_short_name(self):
        self.assertEqual(rd.short_name("Yaesu FT-991"), "FT-991")
        self.assertEqual(rd.short_name("Elecraft KX3"), "KX3")

    def test_old_placeholders_go_real_radios_stay(self):
        radios = {"FT-991A": {"device": "/dev/serial/by-id/CHANGE_ME_ft991a"},
                  "KX3": {"device": "/dev/serial/by-id/usb-FTDI_KX3"}, "TX-500": {"device": ""}}
        self.assertEqual(rd.unset_radios(radios), ["FT-991A"])


if __name__ == "__main__":
    unittest.main()
