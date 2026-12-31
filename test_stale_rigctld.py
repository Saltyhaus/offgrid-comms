"""A leftover rigctld on the same serial port or TCP port (Dec 30, the tablet's KX3: two at once)."""
import os
import tempfile
import unittest
from pathlib import Path

import process_manager as pm

DEV = "/dev/serial/by-id/usb-Silicon_Labs_CP2102N_b022-if00-port0"


class Stale(unittest.TestCase):
    def setUp(self):
        self.proc = Path(tempfile.mkdtemp())

    def add(self, pid, *argv):
        d = self.proc / str(pid)
        d.mkdir()
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")

    def test_finds_same_device_or_port_only(self):
        self.add(173350, "rigctld", "-m", "2045", "-r", DEV, "-s", "38400", "-t", "4534")
        self.add(181714, "/usr/bin/rigctld", "-m", "2045", "-r", DEV, "-s", "38400", "-t", "4534")
        self.add(200, "rigctld", "-m", "2050", "-r", "/dev/serial/by-id/other", "-t", "4538")   # the TX-500MP's
        self.add(201, "rigctld", "-m", "2045", "-r", "/dev/ttyUSB9", "--port=4534")             # same TCP port
        self.add(202, "python3", "rigctld", "-r", DEV)                                           # not rigctld
        (self.proc / "self").mkdir()
        got = pm.stale_rigctlds(DEV, 4534, keep=181714, proc_dir=str(self.proc))
        self.assertEqual(sorted(got), [201, 173350])

    def test_no_proc(self):
        self.assertEqual(pm.stale_rigctlds(DEV, 4534, proc_dir=str(self.proc / "nope")), [])


if __name__ == "__main__":
    unittest.main()


class Denied(unittest.TestCase):
    """Dec 30: 'Permission denied' on the KX3's port -- a new Ubuntu user isn't in dialout."""

    def test_words(self):
        from unittest import mock
        import grp
        g = grp.struct_group(("dialout", "x", 20, ["someone"]))
        with mock.patch("os.stat", return_value=mock.Mock(st_gid=20)), \
             mock.patch("grp.getgrgid", return_value=g), mock.patch("grp.getgrnam", return_value=g), \
             mock.patch("os.getgroups", return_value=[]):
            self.assertIn("isn't in the dialout group", pm.serial_denied_why("/dev/ttyUSB0"))
            import pwd
            with mock.patch("pwd.getpwuid", return_value=mock.Mock(pw_name="someone")):
                self.assertIn("next login", pm.serial_denied_why("/dev/ttyUSB0"))


class Reuse(unittest.TestCase):
    """Dec 30: the Radios page and HF both start rigctld -- the second asks for the one already running
    for this radio: it must keep it (stopping it would cut the DATA check off), not start another."""

    def test_same_radio_is_kept(self):
        from unittest import mock
        st = pm.OffGridStack({"radios": {"KX3": {"hamlib_model": 2045, "device": "/dev/ttyUSB7", "baud": 38400,
                                                   "rigctld_port": 4534}}, "mercury": {}})
        running = mock.Mock(is_running=True, cmd=["rigctld", "-m", "2045", "-r", "/dev/ttyUSB7", "-s", "38400",
                                                  "-t", "4534"])
        st.rigctld, st.rigctld_radio = running, "KX3"
        with mock.patch.object(pm, "RigctldProcess") as RP, mock.patch.object(pm, "stale_rigctlds") as stale, \
             mock.patch("os.path.exists", return_value=True):
            self.assertTrue(st.start_rigctld("KX3"))
        RP.assert_not_called()
        stale.assert_not_called()
        running.stop.assert_not_called()


class KX3Timeouts(unittest.TestCase):
    def test_kx3_waits_longer(self):
        import radio_profile
        k = radio_profile.RADIOS["kx3"]
        self.assertGreaterEqual(k["cat_timeout"], 6)
        self.assertGreaterEqual(k["apply_timeout"], 180)
        self.assertNotIn("cat_timeout", radio_profile.RADIOS["tx500mp"])
