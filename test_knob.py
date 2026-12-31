"""The USB tuning knob: finding it among the input devices, what its events mean, reading it."""

import os
import struct
import time
import unittest
from unittest import mock

import knob

PROC = """I: Bus=0003 Vendor=046d Product=c52b Version=0111
N: Name="Logitech USB Receiver"
H: Handlers=sysrq kbd leds event3
B: EV=120013
B: KEY=1000000000007 ff9f207ac14057ff febeffdfffefffff fffffffffffffffe
B: MSC=10

I: Bus=0003 Vendor=046d Product=c077 Version=0111
N: Name="Logitech USB Optical Mouse"
H: Handlers=mouse0 event4
B: EV=17
B: KEY=70000 0 0 0 0
B: REL=903

I: Bus=0003 Vendor=5131 Product=2019 Version=0110
N: Name="USB Composite Device Consumer Control"
H: Handlers=kbd event7
B: EV=13
B: KEY=1c000000000000 0
B: MSC=10

I: Bus=0003 Vendor=0b33 Product=0020 Version=0110
N: Name="Contour Design ShuttleXpress"
H: Handlers=event9
B: EV=7
B: KEY=1f0 0 0 0 0 0 0 0 0
B: REL=180
"""


class Finding(unittest.TestCase):
    def test_kinds(self):
        ds = {d["event"]: knob.kind(d) for d in knob.devices(PROC)}
        self.assertEqual(ds, {"event3": None, "event4": None, "event7": "volume", "event9": "shuttle"})
        ks = knob.knobs(PROC)
        self.assertEqual([k["id"] for k in ks], ["5131:2019", "0b33:0020"])
        self.assertEqual(knob.find("0b33:0020", PROC)["kind"], "shuttle")
        self.assertEqual(knob.find("", PROC)["id"], "5131:2019")
        self.assertIsNone(knob.find("1234:5678", PROC))


class Decoding(unittest.TestCase):
    def test_volume_knob(self):
        d = knob.Decoder("volume")
        self.assertEqual(d.feed(knob.EV_KEY, knob.KEY_VOLUMEUP, 1), ("turn", 1))
        self.assertEqual(d.feed(knob.EV_KEY, knob.KEY_VOLUMEDOWN, 2), ("turn", -1))     # auto-repeat
        self.assertIsNone(d.feed(knob.EV_KEY, knob.KEY_VOLUMEUP, 0))                    # release
        self.assertEqual(d.feed(knob.EV_KEY, knob.KEY_MUTE, 1), ("press",))

    def test_shuttle(self):
        d = knob.Decoder("shuttle")
        self.assertIsNone(d.feed(knob.EV_REL, knob.REL_DIAL, 10))                       # first: just where it is
        self.assertEqual(d.feed(knob.EV_REL, knob.REL_DIAL, 13), ("turn", 3))
        self.assertEqual(d.feed(knob.EV_REL, knob.REL_DIAL, 254), ("turn", -15))       # wrapped backwards
        self.assertEqual(d.feed(knob.EV_REL, knob.REL_DIAL, 2), ("turn", 4))           # wrapped forwards
        self.assertEqual(d.feed(knob.EV_REL, knob.REL_WHEEL, -5), ("shuttle", -5))
        self.assertEqual(d.feed(knob.EV_KEY, 260, 1), ("button", 260))

    def test_wheel(self):
        d = knob.Decoder("wheel")
        self.assertEqual(d.feed(knob.EV_REL, knob.REL_WHEEL, -1), ("turn", -1))


class Reading(unittest.TestCase):
    def test_reader_on_a_pipe(self):
        r, w = os.pipe()
        got = []
        k = {"kind": "volume", "path": "x"}
        rd = knob.Reader(k, got.append, opener=lambda *_a: r, grab=False)
        ev = lambda t, c, v: struct.pack("llHHi", 0, 0, t, c, v)      # noqa: E731
        os.write(w, ev(knob.EV_KEY, knob.KEY_VOLUMEUP, 1) + ev(0, 0, 0) + ev(knob.EV_KEY, knob.KEY_MUTE, 1))
        for _ in range(40):
            if len(got) >= 2:
                break
            time.sleep(0.05)
        rd.stop()
        os.close(w)
        self.assertEqual(got, [("turn", 1), ("press",)])


class Rule(unittest.TestCase):
    def test_rule_and_install(self):
        t = knob.rule_text({"5131:2019", "0b33:0020"})
        self.assertIn('ATTRS{idVendor}=="0b33", ATTRS{idProduct}=="0020", TAG+="uaccess"', t)
        self.assertEqual(len(t.splitlines()), 2)
        calls = []
        run = lambda argv, **k: (calls.append(argv), mock.Mock(returncode=0, stderr="", stdout=""))[1]  # noqa: E731
        with mock.patch("shutil.which", return_value="/usr/bin/pkexec"), \
                mock.patch.object(knob, "rule_ids", return_value=set()):
            ok, _m = knob.install_rule("5131:2019", run=run)
        self.assertTrue(ok)
        self.assertEqual(calls[0][:3], ["pkexec", "/bin/sh", "-c"])
        self.assertIn("5131", calls[0][-1])

    def test_steps(self):
        self.assertEqual(knob.next_step(1000), 10_000)
        self.assertEqual(knob.next_step(1_000_000), 10)
        self.assertEqual(knob.step_label(100), "100 Hz")
        self.assertEqual(knob.step_label(10_000), "10 kHz")


if __name__ == "__main__":
    unittest.main()
