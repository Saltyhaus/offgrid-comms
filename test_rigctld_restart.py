"""rigctld dying by itself with HF on is started again and the radio unkeyed (Dec 21)."""

import sys
import time
import unittest
from unittest import mock

import process_manager as pm


class Died(unittest.TestCase):
    def stack(self, mercury=True):
        st = pm.OffGridStack({"radios": {}})
        st.mercury = mock.Mock(is_running=mercury)
        old = pm.RigctldProcess("rigctld (KX3)", ["rigctld", "-m", "2045", "-t", "4534"])
        old.on_exit = lambda code: st._rigctld_died("KX3", code)
        st.rigctld, st.rigctld_radio = old, "KX3"
        return st, old

    def test_restarts_and_unkeys(self):
        st, old = self.stack()
        with mock.patch.object(pm.RigctldProcess, "start", return_value=True), \
                mock.patch("rig_link.ask", return_value="set_ptt: 0\nRPRT 0\n") as ask, \
                mock.patch("rig_link.close"):
            st._rigctld_died("KX3", -6)
        self.assertIsNot(st.rigctld, old)
        self.assertEqual(st.rigctld.cmd, old.cmd)
        ask.assert_called_with(4534, ["+\\set_ptt 0"], timeout=1.5)
        lines = old.log.snapshot() if hasattr(old.log, "snapshot") else []
        text = "\n".join(lines if isinstance(lines, list) else [str(lines)])
        self.assertIn("starting it again", text)
        self.assertIn("radio unkeyed", text)

    def test_hf_off_left_alone(self):
        st, old = self.stack(mercury=False)
        with mock.patch.object(pm.RigctldProcess, "start") as start:
            st._rigctld_died("KX3", -6)
        start.assert_not_called()
        self.assertIs(st.rigctld, old)

    def test_gives_up_after_three(self):
        st, old = self.stack()
        st._rig_restarts = [time.time()] * 3
        with mock.patch.object(pm.RigctldProcess, "start") as start:
            st._rigctld_died("KX3", -6)
        start.assert_not_called()

    def test_real_process_exit_calls_back_but_stop_does_not(self):
        got = []
        p = pm.ManagedProcess("t", [sys.executable, "-c", "print('hi')"])
        p.on_exit = got.append
        p.start()
        p._reader.join(5)
        self.assertEqual(got, [0])
        got.clear()
        q = pm.ManagedProcess("t2", [sys.executable, "-c", "import time; time.sleep(30)"])
        q.on_exit = got.append
        q.start()
        q.stop()
        q._reader.join(5)
        self.assertEqual(got, [])


if __name__ == "__main__":
    unittest.main()
