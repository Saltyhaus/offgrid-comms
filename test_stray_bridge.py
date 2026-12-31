"""Dec 16: OffGrid restarted (pkill after an update) while APRS had the UV-PRO; the old
tnc_rfcomm.py bridge kept channel 4 and every new connect said "busy" at once."""
import os
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tnc

MAC = "38:D2:00:01:D9:D5"


def fake_proc(entries):
    d = Path(tempfile.mkdtemp())
    for pid, args in entries.items():
        (d / str(pid)).mkdir()
        (d / str(pid) / "cmdline").write_bytes(b"\0".join(a.encode() for a in args) + b"\0")
    (d / "self").mkdir()
    return d


class Stray(unittest.TestCase):
    def test_finds_only_bridges_to_that_radio(self):
        d = fake_proc({
            101: ["/usr/bin/python3", "/home/x/offgrid-comms/tnc_rfcomm.py", MAC, "4", "/k", "1", "reset"],
            102: ["/usr/bin/python3", "/home/x/offgrid-comms/tnc_rfcomm.py", "AA:BB:CC:DD:EE:FF", "1", "/k"],
            103: ["/usr/bin/python3", "gtk_app.py"],
            104: ["bash", "-c", f"echo {MAC}"],
        })
        self.assertEqual(tnc.stray_bridges(MAC.lower(), proc=str(d)), [101])

    def test_stop_terms_then_kills(self):
        d = fake_proc({101: ["python3", "tnc_rfcomm.py", MAC, "4", "/k"]})
        sent = []

        def kill(pid, sig):
            sent.append((pid, sig))
            if sig == signal.SIGKILL:
                (d / "101" / "cmdline").unlink()
        self.assertEqual(tnc.stop_stray_bridges(MAC, proc=str(d), kill=kill, sleep=lambda s: None), [101])
        self.assertEqual(sent, [(101, signal.SIGTERM), (101, signal.SIGKILL)])

    def test_nothing_to_stop(self):
        d = fake_proc({103: ["python3", "gtk_app.py"]})
        slept = []
        self.assertEqual(tnc.stop_stray_bridges(MAC, proc=str(d), kill=mock.Mock(), sleep=slept.append), [])
        self.assertEqual(slept, [])

    def test_bridge_start_clears_strays_first(self):
        cfg = {"tncs": {"UV-PRO": {"kind": "rfcomm", "preset": "uvpro-bt", "mac": MAC,
                                   "channel": 4, "device": "rfcomm2"}}}
        with mock.patch.object(tnc, "DIRECT", True):
            t = tnc.Tnc(cfg)
        with mock.patch.object(tnc, "stop_stray_bridges") as stop, \
                mock.patch.object(t, "is_bound", return_value=False), \
                mock.patch.object(tnc.AnytoneKissTnc, "ensure_powered", return_value=(False, "stop here")):
            t._bridge_start(["/x/tnc_rfcomm.py", MAC, "4", "/k"], 1, "Bluetooth")
        stop.assert_not_called()                      # powered check came first and said no
        with mock.patch.object(tnc, "stop_stray_bridges") as stop, \
                mock.patch.object(t, "is_bound", return_value=False), \
                mock.patch.object(tnc.AnytoneKissTnc, "ensure_powered", return_value=(True, "")), \
                mock.patch.object(tnc.subprocess, "Popen", side_effect=OSError("no")):
            with self.assertRaises(OSError):
                t._bridge_start(["/x/tnc_rfcomm.py", MAC, "4", "/k"], 1, "Bluetooth")
        stop.assert_called_once_with(MAC)


if __name__ == "__main__":
    unittest.main()
