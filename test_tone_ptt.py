"""Test tone keys the radio the way it's set up and always lets go (Dec 12: the tone stopped but a
Digirig'd TX-500 stayed keyed -- a bare rigctl raised RTS on the port)."""
import shlex
import subprocess
import unittest
from unittest import mock

import levelcheck as lc
from levelcheck_gui import presets_from_offgrid_config

DIGI = "/dev/serial/by-id/usb-Silicon_Labs_CP2102N-dcf1dd-if00-port0"
CFG = {"mercury": {}, "radios": {
    "TX-500": {"hamlib_model": 2050, "device": DIGI, "baud": 9600, "rigctld_port": 4536,
               "mercury_audio": "plughw:CARD=Device_1,DEV=0", "rigctld_extra_args": [],
               "interface": "digirig-mobile", "ptt": "cat", "rts": "OFF", "dtr": "OFF"},
    "FT-991A": {"hamlib_model": 1035, "device": "/dev/ttyUSB9", "baud": 38400, "rigctld_port": 4532,
                "rigctld_extra_args": ["-C", "stop_bits=1,serial_handshake=Hardware"]}}}


class Presets(unittest.TestCase):
    def test_straight_on_the_port_keeps_its_settings(self):
        p = {n: rig for n, _a, rig in presets_from_offgrid_config(CFG, listening=lambda port: False)}
        self.assertEqual(shlex.split(p["TX-500"]),
                         ["-m", "2050", "-r", DIGI, "-s", "9600", "-C", "rts_state=OFF,dtr_state=OFF"])
        self.assertIn("serial_handshake=Hardware", p["FT-991A"])

    def test_through_its_running_rigctld(self):
        p = {n: rig for n, _a, rig in presets_from_offgrid_config(CFG, listening=lambda port: port == 4536)}
        self.assertEqual(p["TX-500"], "-m 2 -r 127.0.0.1:4536")         # never a second program on the port
        self.assertIn("-m 1035", p["FT-991A"])


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, out, "")


class Unkey(unittest.TestCase):
    def test_confirms(self):
        calls = []
        with mock.patch.object(lc, "rigctl", side_effect=lambda rig, *c: (calls.append(c), done(0, "0\n"))[1]):
            self.assertTrue(lc.unkey("-m 2", log=lambda m: None))
        self.assertEqual(calls, [("T", "0"), ("t",)])

    def test_retries_until_it_lets_go(self):
        answers = iter([done(1), done(0), done(0, "1\n"), done(0), done(0, "0\n")])
        with mock.patch.object(lc, "rigctl", side_effect=lambda rig, *c: next(answers)), \
                mock.patch.object(lc.time, "sleep"):
            self.assertTrue(lc.unkey("-m 2", log=lambda m: None))

    def test_says_so_when_it_cant(self):
        logs = []
        with mock.patch.object(lc, "rigctl", side_effect=subprocess.TimeoutExpired("rigctl", 10)), \
                mock.patch.object(lc.time, "sleep"):
            self.assertFalse(lc.unkey("-m 2", log=logs.append))
        self.assertIn("NOT confirmed", logs[-1])

    def test_tone_always_unkeys(self):
        seen = []

        def fake(rig, *c):
            seen.append(c)
            return done(0, "0\n")
        with mock.patch.object(lc, "rigctl", side_effect=fake), \
                mock.patch.object(lc.subprocess, "Popen", side_effect=OSError("no aplay")):
            with self.assertRaises(OSError):
                lc.send_tone("plughw:CARD=X,DEV=0", "-m 2", seconds=0.1, log=lambda m: None)
        self.assertEqual(seen[0], ("T", "1"))
        self.assertIn(("T", "0"), seen)


if __name__ == "__main__":
    unittest.main()
