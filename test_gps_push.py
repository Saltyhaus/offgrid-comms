"""Grid square to WSJT-X / JS8Call."""

import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

import gps_push

INI = "[General]\nfoo=1\n\n[Configuration]\nMyCall=AG7JC\nMyGrid=CN87\nRig=Hamlib NET rigctl\n\n[Other]\nMyGrid=keep\n"


class Ini(unittest.TestCase):
    def setUp(self):
        self.p = Path(tempfile.mkdtemp()) / "WSJT-X.ini"

    def test_replaces_only_configuration_mygrid(self):
        self.p.write_text(INI)
        self.assertTrue(gps_push.set_ini_grid(str(self.p), "DM12kr"))
        t = self.p.read_text()
        self.assertIn("[Configuration]\nMyCall=AG7JC\nMyGrid=DM12kr\nRig=", t)
        self.assertIn("[Other]\nMyGrid=keep", t)
        self.assertEqual(t.replace("DM12kr", "CN87"), INI)        # nothing else touched

    def test_same_grid_leaves_file_alone(self):
        self.p.write_text(INI.replace("CN87", "DM12kr"))
        self.assertFalse(gps_push.set_ini_grid(str(self.p), "DM12kr"))

    def test_adds_when_missing(self):
        self.p.write_text("[Configuration]\nMyCall=AG7JC\n")
        gps_push.set_ini_grid(str(self.p), "DM12kr")
        self.assertEqual(self.p.read_text(), "[Configuration]\nMyGrid=DM12kr\nMyCall=AG7JC\n")

    def test_never_creates_a_file(self):
        self.assertFalse(gps_push.set_ini_grid(str(self.p), "DM12kr"))
        self.assertFalse(self.p.exists())


class Js8(unittest.TestCase):
    def test_sends_set_grid(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        got = []

        def serve():
            c, _ = srv.accept()
            got.append(c.recv(1000))
            c.close()
        th = threading.Thread(target=serve, daemon=True)
        th.start()
        ok, _t = gps_push.js8_set_grid("DM12kr", port=srv.getsockname()[1])
        th.join(3)
        srv.close()
        self.assertTrue(ok)
        self.assertEqual(json.loads(got[0]), {"type": "STATION.SET_GRID", "value": "DM12kr", "params": {}})

    def test_api_off(self):
        ok, text = gps_push.js8_set_grid("DM12kr", port=1, timeout=0.5)
        self.assertFalse(ok)
        self.assertIn("isn't reachable", text)
