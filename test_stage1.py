"""GPS/clock, other apps and radio devices -- the parts without a window."""

import os
import socket
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path

import gps_clock as gc
import other_apps as oa
import radio_devices as rd


class Grid(unittest.TestCase):
    def test_maidenhead(self):
        self.assertEqual(gc.maidenhead(32.7157, -117.1611), "DM12kr")
        self.assertEqual(gc.maidenhead(51.4779, -0.0015), "IO91xl")
        self.assertEqual(gc.maidenhead(-33.8688, 151.2093, 4), "QF56")


class FakeGpsd:
    def __init__(self, lines):
        self.a, self.b = socket.socketpair()
        self.lines = lines
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        self.b.recv(100)
        for line in self.lines:
            self.b.sendall(line.encode() + b"\n")


class Gps(unittest.TestCase):
    def test_no_gpsd_is_quiet(self):
        g = gc.gps_status(port=1, timeout=0.3)
        self.assertFalse(g["present"])
        self.assertEqual(gc.gps_row(g), ("grey", "none attached", "No GPS"))

    def test_gpsd_without_a_receiver(self):
        f = FakeGpsd(['{"class":"VERSION"}', '{"class":"DEVICES","devices":[]}'])
        g = gc.gps_status(timeout=0.5, _sock=f.a)
        self.assertFalse(g["present"])

    def test_fix(self):
        f = FakeGpsd(['{"class":"DEVICES","devices":[{"path":"/dev/ttyACM0"}]}',
                      '{"class":"SKY","uSat":9}',
                      '{"class":"TPV","mode":3,"lat":32.7157,"lon":-117.1611}'])
        g = gc.gps_status(timeout=1.0, _sock=f.a)
        self.assertEqual(g["grid"], "DM12kr")
        self.assertEqual(gc.gps_row(g), ("green", "3D fix · 9 satellites", "Grid DM12kr"))

    def test_no_fix_yet_is_not_a_warning(self):
        self.assertEqual(gc.gps_row({"present": True, "fix": 0, "sats": 2})[0], "grey")


CHRONY_GPS = "47505300,GPS,1,1763500000.0,0.000123,0.0001,0.0002,-1.2,0.0,0.1,0.0,0.0,16.0,Normal"
CHRONY_NET = "C0A80001,192.168.0.1,3,1763500000.0,-0.002,0.0001,0.0002,-1.2,0.0,0.1,0.0,0.0,64.0,Normal"
CHRONY_OFF = "00000000,,0,0.0,1.7,0.0,0.0,0.0,0.0,0.0,1.0,1.0,0.0,Not synchronised"


class Clock(unittest.TestCase):
    def test_sources(self):
        self.assertEqual(gc.parse_chrony(CHRONY_GPS)["source"], "gps")
        self.assertEqual(gc.parse_chrony(CHRONY_NET)["source"], "internet")
        self.assertEqual(gc.parse_chrony(CHRONY_OFF)["source"], "none")
        self.assertIsNone(gc.parse_chrony(""))

    def test_falls_back_to_timedatectl(self):
        c = gc.clock_status(run=lambda cmd: "yes\n" if cmd[0] == "timedatectl" else "")
        self.assertEqual(c["source"], "internet")

    def test_only_warns_when_lent(self):
        c = {"source": "none", "offset": 1.7, "synced": False}
        self.assertEqual(gc.clock_row(c, radio_lent=False)[0], "grey")
        self.assertEqual(gc.clock_row(c, radio_lent=True)[0], "orange")
        self.assertIsNone(gc.clock_warning(c, False))
        self.assertIn("1.7 s", gc.clock_warning(c, True))
        good = gc.parse_chrony(CHRONY_GPS)
        self.assertEqual(gc.clock_row(good, True), ("green", "from GPS", "Off by 0.0 s"))


class Apps(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def ini(self, text):
        p = self.d / "WSJT-X.ini"
        p.write_text(text)
        return str(p)

    def test_cat_ok(self):
        p = self.ini("[Configuration]\nRig=Hamlib NET rigctl\nCATNetworkPort=127.0.0.1:4534\n")
        self.assertIsNone(oa.cat_problem("wsjtx", 4534, p))

    def test_cat_own_serial(self):
        p = self.ini("[Configuration]\nRig=Elecraft KX3\n")
        self.assertIn("Hamlib NET rigctl", oa.cat_problem("wsjtx", 4534, p))

    def test_cat_wrong_port(self):
        p = self.ini("[Configuration]\nRig=Hamlib NET rigctl\nCATNetworkPort=localhost:4532\n")
        self.assertIn("127.0.0.1:4534", oa.cat_problem("wsjtx", 4534, p))

    def test_never_set_up(self):
        self.assertIn("hasn't been set up", oa.cat_problem("js8call", 4534, str(self.d / "nope.ini")))

    def test_running_and_holder(self):
        proc = self.d / "proc"
        for pid, comm in ((10, "bash"), (11, "jt9"), (12, "GridTracker2")):
            (proc / str(pid)).mkdir(parents=True)
            (proc / str(pid) / "comm").write_text(comm + "\n")
        r = oa.running(str(proc))
        self.assertEqual(sorted(r), ["gridtracker", "wsjtx"])
        self.assertEqual(oa.radio_holder(r), "WS (WSJT-X)")
        self.assertIsNone(oa.radio_holder({"gridtracker": [1]}))

    def test_ws_process_counts(self):
        proc = self.d / "proc"
        (proc / "20").mkdir(parents=True)
        (proc / "20" / "comm").write_text("ws\n")
        self.assertEqual(sorted(oa.running(str(proc))), ["wsjtx"])

    def test_ini_prefers_the_one_that_exists(self):
        home = self.d / "home"
        (home / ".config").mkdir(parents=True)
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            self.assertEqual(oa.ini_path("wsjtx"), "~/.config/WS.ini")          # neither yet: WS's
            (home / ".config" / "WSJT-X.ini").write_text("[Configuration]\n")
            self.assertEqual(oa.ini_path("wsjtx"), "~/.config/WSJT-X.ini")      # old WSJT-X still set up
            (home / ".config" / "WS.ini").write_text("[Configuration]\n")
            self.assertEqual(oa.ini_path("wsjtx"), "~/.config/WS.ini")
            self.assertEqual(oa.ini_path("js8call"), "~/.config/JS8Call.ini")
            self.assertIsNone(oa.ini_path("gridtracker"))

    def test_finds_ws_and_the_js8call_appimage(self):
        home = self.d / "home"
        apps = home / "Applications"
        apps.mkdir(parents=True)
        for name in ("JS8Call-v3.0.3-x86_64.AppImage", "news-reader"):
            f = apps / name
            f.write_text("#!/bin/sh\n")
            os.chmod(f, 0o755)
        with mock.patch.dict(os.environ, {"HOME": str(home)}), \
                mock.patch.object(oa.shutil, "which", side_effect=lambda b: "/usr/bin/ws" if b == "ws" else None):
            self.assertEqual(oa.find("wsjtx"), "/usr/bin/ws")
            self.assertEqual(oa.find("js8call"), str(apps / "JS8Call-v3.0.3-x86_64.AppImage"))
        with mock.patch.dict(os.environ, {"HOME": str(home)}), \
                mock.patch.object(oa.shutil, "which", return_value=None):
            self.assertIsNone(oa.find("wsjtx"))                          # "news-reader" isn't WS

    def test_find_uses_config_path(self):
        exe = self.d / "GridTracker2-1.0.AppImage"
        exe.write_text("#!/bin/sh\n")
        os.chmod(exe, 0o755)
        self.assertEqual(oa.find("gridtracker", {"other_apps": {"gridtracker": str(exe)}}), str(exe))


ARECORD = """**** List of CAPTURE Hardware Devices ****
card 0: PCH [HDA Intel PCH], device 0: ALC269VC Analog [ALC269VC Analog]
card 1: Device [USB Audio Device], device 0: USB Audio [USB Audio]
"""
RIGS = """ Rig #  Mfg                    Model                   Version         Status      Macro
     1  Hamlib                 Dummy                   20221128.0      Stable      RIG_MODEL_DUMMY
  1035  Yaesu                  FT-991                  20231111.15     Stable      RIG_MODEL_FT991
  2045  Elecraft               KX3                     20240420.25     Stable      RIG_MODEL_KX3
"""


class Devices(unittest.TestCase):
    def test_sound_cards(self):
        self.assertEqual(rd.parse_arecord(ARECORD)[1], ("plughw:CARD=Device,DEV=0", "USB Audio Device"))

    def test_rig_list(self):
        rigs = rd.parse_rig_list(RIGS)
        self.assertIn((2045, "Elecraft KX3"), rigs)
        self.assertIn((1035, "Yaesu FT-991"), rigs)

    def test_friendly_port(self):
        p = "/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_0123456789abcdef-if00-port0"
        self.assertEqual(rd.friendly_port(p), "Silicon Labs CP2102N USB to UART Bridge Controller …abcdef")

    def test_free_port(self):
        self.assertEqual(rd.free_port({"a": {"rigctld_port": 4532}, "b": {"rigctld_port": 4534}}), 4536)

    def test_cat_unplugged(self):
        self.assertEqual(rd.test_cat({"device": "/nope"})[0], False)


class NoGpsInPorts(unittest.TestCase):
    def test_gps_left_out(self):
        d = Path(tempfile.mkdtemp())
        for n in ("usb-u-blox_AG_-_www.u-blox.com_u-blox_7_-_GPS_GNSS_Receiver-if00",
                  "usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_0123456789abcdef-if00-port0"):
            (d / n).write_text("")
        names = [n for _p, n in rd.serial_ports(str(d))]
        self.assertEqual(len(names), 1)
        self.assertIn("CP2102N", names[0])
