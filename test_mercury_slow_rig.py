"""Mercury on a slow radio (Dec 12, Surface + KX3): it spent 21 s connecting to rigctld for PTT and
OffGrid gave up at 20 s. While Mercury's log says it's still opening rig control, OffGrid waits."""
import unittest
from unittest import mock

import process_manager as pm

OPENING = ["[INF] [audio-cap] I/O capture (plughw:CARD=Device,DEV=0)",
           "[INF] [radio-io] Initializing PTT (method=hamlib, device=127.0.0.1:4534)"]


class Opening(unittest.TestCase):
    def test_reads_the_log(self):
        self.assertTrue(pm.mercury_opening_rig(OPENING))
        self.assertFalse(pm.mercury_opening_rig(OPENING + ["[INF] [radio-io] PTT method: Hamlib (model 2)"]))
        self.assertFalse(pm.mercury_opening_rig(["[INF] [engine] Initialising audio I/O"]))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Waits(unittest.TestCase):
    def run_start(self, ready_at, lines):
        st = pm.OffGridStack({"radios": {"KX3": {"device": "/dev/x", "rigctld_port": 4534}},
                              "mercury": {"mycall": "AG7JC-4"}})
        st.rigctld = mock.Mock(is_running=True)
        st.rigctld_radio = "KX3"
        clock = Clock()
        merc = mock.Mock(is_running=True)
        merc.start.return_value = True
        merc.log.snapshot.return_value = lines
        with mock.patch.object(pm, "ManagedProcess", return_value=merc), \
                mock.patch.object(pm.time, "time", clock.time), mock.patch.object(pm.time, "sleep", clock.sleep), \
                mock.patch.object(st, "run_prepare"), mock.patch.object(st, "rig_settle"), \
                mock.patch.object(st, "mercury_cmd", return_value=["mercury"]), \
                mock.patch("mercury_crypto.check_start", return_value=None), \
                mock.patch("mercury_crypto.settings", return_value={"mode": "off"}), \
                mock.patch.object(st, "port_open", side_effect=lambda p: clock.t - 1000 >= ready_at), \
                mock.patch.object(st, "_start_connector", return_value=False):
            return st._start_mercury_quiet("KX3", st.cfg["mercury"], 8300, print, False)

    def test_slow_radio_gets_its_time(self):
        ok, msg = self.run_start(21.5, OPENING)
        self.assertNotIn("never opened", msg)                 # got past the port wait (connector mocked off)

    def test_real_failure_still_fails(self):
        ok, msg = self.run_start(999, ["[INF] [engine] Initialising audio I/O"])
        self.assertIn("never opened port 8300", msg)
        ok, msg = self.run_start(999, OPENING)
        self.assertIn("still waiting on the KX3's rig control", msg)


if __name__ == "__main__":
    unittest.main()
