"""TNC profiles, KISS framing and the Test listener."""

import os
import pty
import threading
import time
import unittest

import tnc


def ax25(src, dst="APRS", ssid=0):
    def addr(c, s, last=False):
        c = c.ljust(6)[:6]
        return bytes(ord(x) << 1 for x in c) + bytes([0x60 | (s << 1) | (1 if last else 0)])
    return addr(dst, 0) + addr(src, ssid, True) + b"\x03\xf0" + b">hello"


def kiss(frame):
    body = frame.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc")
    return b"\xc0\x00" + body + b"\xc0"


class Tncs(unittest.TestCase):
    def test_migrates_the_anytone(self):
        cfg = {"anytone": {"mac": "4D:45:7B:B1:5A:2E", "channel": 2, "device": "rfcomm0"}}
        t = tnc.profiles(cfg)
        self.assertEqual(list(t), ["Anytone D890UV"])
        self.assertEqual(cfg["tnc_active"], "Anytone D890UV")
        self.assertEqual(t["Anytone D890UV"]["kind"], "rfcomm")
        self.assertIn("rfcomm bind rfcomm0 4D\\:45\\:7B\\:B1\\:5A\\:2E 2", tnc.sudoers_line(t["Anytone D890UV"], "me"))

    def test_next_free_rfcomm(self):
        have = {"Anytone D890UV": {"kind": "rfcomm", "device": "rfcomm0"}}
        p = tnc.new_profile("tnc4-bt", existing=have)
        self.assertEqual((p["kind"], p["channel"], p["device"]), ("rfcomm", 1, "rfcomm1"))
        self.assertEqual(tnc.new_profile("anytone", existing={})["device"], "rfcomm0")

    def test_set_up_helpers(self):
        info = tnc.parse_info("""Device 34:81:F4:AA:B2:91 (public)
	Name: TNC4 Mobilinkd
	Alias: TNC4 Mobilinkd
	Paired: yes
	Bonded: yes
	Trusted: no
	UUID: Vendor specific           (00000001-ba2a-46c9-ae49-01b0961f68bb)
	UUID: Serial Port               (00001101-0000-1000-8000-00805f9b34fb)
""")
        self.assertEqual((info["name"], info["paired"], info["bonded"], info["trusted"]),
                         ("TNC4 Mobilinkd", True, True, False))
        self.assertEqual(tnc.guess_preset(info["name"], info["uuids"]), "tnc4-bt")
        self.assertEqual(tnc.guess_preset("TNC4 Mobilinkd", [tnc.KISS_BLE]), "tnc4-ble")
        self.assertEqual(tnc.guess_preset("AT-D890UV", []), "anytone")
        self.assertIsNone(tnc.guess_preset("Furbo3C-S3", []))
        self.assertEqual(tnc.guess_preset("TH-D75", [tnc.SPP]), "thd7x-bt")
        self.assertEqual(tnc.guess_preset("UV-PRO", [tnc.SPP]), "uvpro-bt")
        self.assertEqual(tnc.guess_preset("VR-N76", []), "uvpro-bt")
        self.assertEqual(tnc.guess_preset("Some radio", [tnc.SPP]), "bt-radio")
        # each new Bluetooth one gets its own rfcomm port
        have = {"Anytone": {"kind": "rfcomm", "device": "rfcomm0"}, "TNC4": {"kind": "rfcomm", "device": "rfcomm1"}}
        self.assertEqual(tnc.new_profile("thd7x-bt", existing=have)["device"], "rfcomm2")
        self.assertEqual(tnc.new_profile("thd7x-usb")["kind"], "serial")
        sdp = """Service Name: Audio\nService RecHandle: 0x1\n\nService Name: SPP
Service Class ID List:
  "Serial Port" (0x1101)
Protocol Descriptor List:
  "L2CAP" (0x0100)
  "RFCOMM" (0x0003)
    Channel: 3
"""
        self.assertEqual(tnc.parse_sdp_channel(sdp), 3)
        self.assertEqual(tnc.sudoers_name("TNC4 (BT)"), "offgrid-tnc-tnc4-bt")

    def test_rnsd_uses(self):
        import tempfile
        c = os.path.join(tempfile.mkdtemp(), "config")
        open(c, "w").write("""[interfaces]
  [[Anytone]]
    type = KISSInterface
    enabled = yes
    port = /dev/rfcomm0
  [[Off one]]
    type = KISSInterface
    enabled = no
    port = /dev/rfcomm1
""")
        self.assertTrue(tnc.rnsd_uses("/dev/rfcomm0", c))
        self.assertFalse(tnc.rnsd_uses("/dev/rfcomm1", c))
        self.assertFalse(tnc.rnsd_uses("/dev/ttyACM0", c))

    def test_kiss_link_and_ptt(self):
        master, slave = pty.openpty()
        cfg = {"tncs": {"T": {"kind": "serial", "path": os.ttyname(slave), "baud": 9600}}, "tnc_active": "T"}
        t = tnc.Tnc(cfg)
        got = []
        link = tnc.KissLink(t, got.append)
        os.write(master, kiss(ax25("N6TEST")))
        link.send(b"\xc0\x00abc\xc0")
        time.sleep(0.8)
        self.assertEqual(tnc.ax25_source(got[0]), "N6TEST")
        self.assertEqual(os.read(master, 100), b"\xc0\x00abc\xc0")
        link.close()
        ok, msg = tnc.test_ptt(t, "AG7JC-2")
        self.assertTrue(ok, msg)
        frames, _ = tnc.kiss_frames(os.read(master, 200))
        self.assertEqual(tnc.ax25_source(frames[0]), "AG7JC-2")

    def test_check(self):
        p = tnc.new_profile("tnc4-ble")
        with self.assertRaises(ValueError):
            tnc.check(p)
        p["mac"] = "aa:bb:cc:dd:ee:ff"
        tnc.check(p)
        s = tnc.new_profile("tnc4-usb")
        with self.assertRaises(ValueError):
            tnc.check(s)
        tnc.check(tnc.new_profile("direwolf"))

    def test_bluetoothctl_devices(self):
        out = "Device 4D:45:7B:B1:5A:2E AT-D890UV\nDevice 34:81:F4:00:11:22 TNC4 Mobilinkd\nnoise\n"
        self.assertEqual(tnc.parse_devices(out), [("4D:45:7B:B1:5A:2E", "AT-D890UV"),
                                                   ("34:81:F4:00:11:22", "TNC4 Mobilinkd")])

    def test_kiss_and_ax25(self):
        f = ax25("AG7JC", ssid=9)
        frames, rest = tnc.kiss_frames(kiss(f) + kiss(ax25("N7CALL")) + b"\xc0\x00\x01")
        self.assertEqual(len(frames), 2)
        self.assertEqual(rest, b"\xc0\x00\x01")
        self.assertEqual(tnc.ax25_source(frames[0]), "AG7JC-9")
        self.assertEqual(tnc.ax25_source(frames[1]), "N7CALL")
        esc = kiss(b"\x00" * 7 + bytes(ord(x) << 1 for x in "N0CALL") + b"\x60" + b"\xc0\xdb")
        frames, _ = tnc.kiss_frames(esc)
        self.assertTrue(frames[0].endswith(b"\xc0\xdb"))

    def test_listen_on_a_pty(self):
        master, slave = pty.openpty()
        cfg = {"tncs": {"T": {"kind": "serial", "path": os.ttyname(slave), "baud": 9600}}, "tnc_active": "T"}
        t = tnc.Tnc(cfg)
        self.assertTrue(t.is_bound())

        def talk():
            time.sleep(0.5)
            os.write(master, kiss(ax25("AG7JC", ssid=2)) + kiss(ax25("N6TEST")))
        threading.Thread(target=talk, daemon=True).start()
        self.assertEqual(tnc.listen(t, seconds=2), "2 packets in 2 s -- heard AG7JC-2, N6TEST")


if __name__ == "__main__":
    unittest.main()


class OpenPortTest(unittest.TestCase):
    def test_retries_permission_denied_then_opens(self):
        import errno
        from unittest import mock
        calls = []

        def fake_open(path, flags):
            calls.append(path)
            if len(calls) < 3:
                raise PermissionError(errno.EACCES, "Permission denied")
            return 42
        with mock.patch.object(tnc.os, "open", fake_open), mock.patch.object(tnc.time, "sleep"):
            self.assertEqual(tnc.open_port("/dev/rfcomm0", 0), 42)
        self.assertEqual(len(calls), 3)

    def test_busy_is_not_retried(self):
        import errno
        from unittest import mock

        def busy(path, flags):
            raise OSError(errno.EBUSY, "Device or resource busy")
        with mock.patch.object(tnc.os, "open", busy):
            with self.assertRaises(OSError):
                tnc.open_port("/dev/rfcomm0", 0)


class LinkLostTest(unittest.TestCase):
    def test_lost_link_lets_go_of_the_port(self):
        import pty
        import threading
        master, slave = pty.openpty()
        path = os.ttyname(slave)
        t = tnc.Tnc({"tncs": {"Bench": {"kind": "serial", "path": path, "baud": 9600, "preset": "serial"}},
                     "tnc_active": "Bench"})
        closed = threading.Event()
        link = tnc.KissLink(t, lambda f: None, lambda why: closed.set())
        self.assertIn(path, [os.ttyname(slave)])
        held = [pid for pid, _c in tnc.port_holders(path)]
        self.assertIn(os.getpid(), held)
        os.close(slave)
        os.close(master)                     # the other end goes away (like Bluetooth after sleep)
        self.assertTrue(closed.wait(5))
        self.assertFalse(link.alive)
        self.assertIsNone(link._fd)          # our copy of the port is closed, so it can be opened again


class FreshStation(unittest.TestCase):
    def test_no_made_up_anytone(self):
        import copy
        import config as cfgmod
        c = copy.deepcopy(cfgmod.DEFAULT_CONFIG)
        c.pop("tncs", None)
        t = tnc.profiles(c)
        self.assertEqual(list(t), [tnc.NONE])
        with self.assertRaises(ValueError):
            tnc.check(t[tnc.NONE])
        tnc.drop_placeholder(t)
        self.assertEqual(t, {})
        # an older config with the Anytone set up keeps it
        c = copy.deepcopy(cfgmod.DEFAULT_CONFIG)
        c.pop("tncs", None)
        c["anytone"]["mac"] = "4D:45:7B:B1:5A:2E"
        self.assertEqual(list(tnc.profiles(c)), ["Anytone D890UV"])
        # a station reset by patch 70 got a made-up Anytone with no address: it goes
        c = {"tncs": {"Anytone D890UV": {"kind": "rfcomm", "preset": "anytone", "mac": "", "channel": 2,
                                         "device": "rfcomm0"}}, "anytone": {"mac": ""}}
        self.assertEqual(list(tnc.profiles(c)), [tnc.NONE])
