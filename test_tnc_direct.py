"""Classic Bluetooth TNCs without rfcomm bind (tnc_rfcomm.py), and removing a
TNC -- the active one too. No real Bluetooth: the bridge is tested over a
socketpair, the profiles in a plain dict."""

import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import tnc
import tnc_rfcomm


class Direct(unittest.TestCase):
    def test_rfcomm_needs_no_rule(self):
        p = {"kind": "rfcomm", "mac": "4D:45:7B:B1:5A:2E", "channel": 2, "device": "rfcomm0"}
        with mock.patch.object(tnc, "DIRECT", True):
            self.assertTrue(tnc.direct(p))
            self.assertFalse(tnc.needs_rule(p))
            self.assertTrue(tnc.needs_rule(dict(p, bind=True)))            # the old way, kept on request
            self.assertFalse(tnc.direct({"kind": "ble", "mac": "x"}))
        with mock.patch.object(tnc, "DIRECT", False):                      # a Python without Bluetooth sockets
            self.assertTrue(tnc.needs_rule(p))

    def test_tnc_uses_the_link(self):
        cfg = {"tncs": {"Anytone D890UV": {"kind": "rfcomm", "preset": "anytone", "mac": "4D:45:7B:B1:5A:2E",
                                           "channel": 2, "device": "rfcomm0"}}}
        with mock.patch.object(tnc, "DIRECT", True):
            t = tnc.Tnc(cfg)
            self.assertEqual(t.device_path, str(tnc.LINK))
            self.assertIsNone(t._rf)                                         # no rfcomm bind object
            self.assertFalse(t.is_bound())
            with mock.patch.object(t, "_bridge_start", return_value=(True, "ok")) as bs:
                t.connect()
            argv = bs.call_args[0][0]
            self.assertTrue(argv[0].endswith("tnc_rfcomm.py"))
            self.assertEqual(argv[1:3], ["4D:45:7B:B1:5A:2E", "2"])

    def test_bridge_both_ways(self):
        a, b = socket.socketpair()
        link = Path(tempfile.mkdtemp()) / "kiss"
        stop = []
        th = threading.Thread(target=lambda: stop.append(tnc_rfcomm.bridge(a, str(link), stop=lambda: len(stop) > 1)),
                              daemon=True)
        th.start()
        for _ in range(50):
            if link.is_symlink():
                break
            time.sleep(0.05)
        self.assertTrue(link.is_symlink())
        fd = os.open(str(link), os.O_RDWR | os.O_NOCTTY)
        try:
            b.sendall(b"\xc0\x00from the TNC\xc0")                       # the TNC -> whoever opened LINK
            time.sleep(0.3)
            self.assertEqual(os.read(fd, 100), b"\xc0\x00from the TNC\xc0")
            os.write(fd, b"\xc0\x00to the TNC\xc0")                       # and back
            b.settimeout(2)
            self.assertEqual(b.recv(100), b"\xc0\x00to the TNC\xc0")
        finally:
            os.close(fd)
        fd = os.open(str(link), os.O_RDWR | os.O_NOCTTY)                  # closed and opened again: still there
        os.close(fd)
        b.close()                                                          # the TNC goes away
        th.join(3)
        self.assertEqual(stop[0], "the TNC closed the link")
        self.assertFalse(link.exists())                                    # LINK cleaned up
        a.close()

    def test_connect_errors_say_why(self):
        import errno
        self.assertIn("paired", tnc_rfcomm.WHY[errno.EACCES])
        self.assertIn("channel", tnc_rfcomm.WHY[errno.ECONNREFUSED])


class Remove(unittest.TestCase):
    def cfg(self):
        return {"anytone": {"mac": "4D:45:7B:B1:5A:2E", "channel": 2},
                "tncs": {"Anytone D890UV": {"kind": "rfcomm", "preset": "anytone", "mac": "4D:45:7B:B1:5A:2E",
                                            "channel": 2},
                         "TNC4": {"kind": "rfcomm", "preset": "tnc4-bt", "mac": "34:81:F4:AA:B2:91", "channel": 1}},
                "tnc_active": "Anytone D890UV"}

    def test_remove_the_active_one(self):
        c = self.cfg()
        self.assertEqual(tnc.remove_profile(c, "Anytone D890UV"), "TNC4")
        self.assertEqual(list(c["tncs"]), ["TNC4"])
        self.assertEqual(c["anytone"]["mac"], "")                          # the old block can't bring it back

    def test_remove_the_last_one(self):
        c = self.cfg()
        tnc.remove_profile(c, "TNC4")
        tnc.remove_profile(c, "Anytone D890UV")
        self.assertEqual(list(c["tncs"]), [tnc.NONE])
        self.assertTrue(tnc.is_placeholder(c["tncs"][tnc.NONE]))
        self.assertEqual(list(tnc.profiles(c)), [tnc.NONE])                # stays gone after a reload


class Reticulum(unittest.TestCase):
    def test_rfcomm_ports_found_and_fixed(self):
        d = Path(tempfile.mkdtemp())
        cfg = d / "config"
        text = ("[reticulum]\n  share_instance = Yes\n[interfaces]\n  [[Anytone KISS]]\n    type = KISSInterface\n"
                "    port = /dev/rfcomm0\n    speed = 9600\n  [[TCP]]\n    type = TCPClientInterface\n")
        cfg.write_text(text)
        self.assertEqual(tnc.reticulum_rfcomm_ports(cfg), ["/dev/rfcomm0"])
        self.assertEqual(tnc.fix_reticulum_ports(cfg), 1)
        self.assertIn(f"port = {tnc.LINK}\n", cfg.read_text())
        self.assertIn("speed = 9600", cfg.read_text())
        self.assertEqual((d / "config.before-offgrid").read_text(), text)       # the old one kept
        self.assertEqual(tnc.reticulum_rfcomm_ports(cfg), [])
        self.assertEqual(tnc.fix_reticulum_ports(cfg), 0)
        self.assertEqual(tnc.reticulum_rfcomm_ports(d / "missing"), [])


if __name__ == "__main__":
    unittest.main()
