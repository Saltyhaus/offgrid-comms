"""APRS takes the TNC: Reticulum lets go of just that interface, and gets it back exactly as it was."""
import tempfile
import unittest
from pathlib import Path

import tnc

CONFIG = """[reticulum]
  enable_transport = Yes
  share_instance = Yes

[interfaces]
  [[Default Interface]]
    type = AutoInterface
    enabled = Yes

  [[TNC]]
    type = KISSInterface
    interface_enabled = True
    port = /home/u/.local/share/offgrid-comms/tnc/kiss
    speed = 9600

  [[Bare TNC]]
    type = KISSInterface
    port = /home/u/.local/share/offgrid-comms/tnc/kiss

  [[Other TNC]]
    type = KISSInterface
    enabled = yes
    port = /dev/ttyACM9

  [[Off already]]
    type = KISSInterface
    enabled = no
    port = /home/u/.local/share/offgrid-comms/tnc/kiss

  [[RNS Testnet]]
    type = TCPClientInterface
    enabled = yes
    target_host = example.org
"""
LINK = "/home/u/.local/share/offgrid-comms/tnc/kiss"


class Release(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config"
            p.write_text(CONFIG)
            self.assertTrue(tnc.rnsd_uses(LINK, p))
            self.assertEqual(tnc.rnsd_release(LINK, p), 2)
            self.assertFalse(tnc.rnsd_uses(LINK, p))                 # APRS can have it now
            self.assertTrue(tnc.rnsd_uses("/dev/ttyACM9", p))         # the other TNC is left alone
            text = p.read_text()
            self.assertIn("target_host = example.org", text)
            self.assertEqual(text.count("interface_enabled = no"), 2)
            self.assertEqual(tnc.rnsd_restore(p), 2)
            self.assertEqual(p.read_text(), CONFIG)                   # exactly as it was
            self.assertEqual(tnc.rnsd_restore(p), 0)

    def test_nothing_to_do(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config"
            p.write_text(CONFIG)
            self.assertEqual(tnc.rnsd_release("/dev/nothing", p), 0)
            self.assertEqual(p.read_text(), CONFIG)
            self.assertEqual(tnc.rnsd_restore(Path(d) / "missing"), 0)


if __name__ == "__main__":
    unittest.main()
