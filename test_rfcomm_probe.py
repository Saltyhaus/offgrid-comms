"""Set up finds a Bluetooth TNC's serial-port channel without sdptool (Dec 15: Ubuntu 26.04 has no
sdptool, OffGrid fell back to channel 1, and the UV-PRO said 'refused' -- its port is on 3)."""
import unittest
from unittest import mock

import tnc

SDP = ('Service Name: SPP\n'
       'Service Class ID List:\n'
       '  "Serial Port" (0x1101)\n'
       'Protocol Descriptor List:\n'
       '  "RFCOMM" (0x0003)\n'
       '    Channel: 5\n')


class FakeSock:
    open_on = 3
    tried = []

    def settimeout(self, t):
        pass

    def connect(self, addr):
        FakeSock.tried.append(addr[1])
        if addr[1] != FakeSock.open_on:
            raise OSError(111, "Connection refused")

    def close(self):
        pass


class Probe(unittest.TestCase):
    def setUp(self):
        FakeSock.tried = []
        FakeSock.open_on = 3

    def test_finds_the_open_channel(self):
        self.assertEqual(tnc.probe_channel("38:D2:00:01:D9:D5", sock=FakeSock), 3)
        self.assertEqual(FakeSock.tried, [1, 2, 3])                 # stops at the first that answers

    def test_none_open(self):
        FakeSock.open_on = 99
        self.assertIsNone(tnc.probe_channel("38:D2:00:01:D9:D5", channels=range(1, 5), sock=FakeSock))

    def test_sdptool_first_then_probe(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(tnc.rfcomm_channel("x", probe=lambda mac: 3), 3)
        with mock.patch("shutil.which", return_value="/usr/bin/sdptool"), \
                mock.patch.object(tnc, "_run", return_value=(0, SDP)):
            self.assertEqual(tnc.rfcomm_channel("x", probe=lambda mac: 3), 5)
        with mock.patch("shutil.which", return_value="/usr/bin/sdptool"), \
                mock.patch.object(tnc, "_run", return_value=(1, "")):
            self.assertEqual(tnc.rfcomm_channel("x", probe=lambda mac: 3), 3)   # sdptool said nothing


if __name__ == "__main__":
    unittest.main()
