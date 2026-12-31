"""rigctld is stopped without running its own shutdown (Hamlib 4.6 aborts in rig_close)."""
import shutil
import socket
import time
import unittest
from unittest import mock

import process_manager as pm
import rig_link


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Port(unittest.TestCase):
    def test_port_from_cmd(self):
        r = pm.RigctldProcess("rigctld (KX3)", ["rigctld", "-m", "2045", "-r", "/dev/x", "-s", "38400", "-t", "4534"])
        self.assertEqual(r.port(), 4534)
        self.assertIsNone(pm.RigctldProcess("x", ["rigctld", "-m", "1"]).port())

    def test_unkeys_lets_go_then_kills(self):
        r = pm.RigctldProcess("rigctld (KX3)", ["rigctld", "-t", "4534"])
        proc = mock.Mock()
        proc.poll.return_value = None
        r._proc = proc
        order = []
        with mock.patch.object(rig_link, "ask", side_effect=lambda p, c, timeout: order.append(("ask", p, c))), \
                mock.patch.object(rig_link, "close", side_effect=lambda p: order.append(("close", p))):
            proc.kill.side_effect = lambda: order.append(("kill",))
            r.stop()
        self.assertEqual(order, [("ask", 4534, ["+\\set_ptt 0"]), ("close", 4534), ("kill",)])
        proc.terminate.assert_not_called()


@unittest.skipUnless(shutil.which("rigctld"), "rigctld not installed")
class RealRigctld(unittest.TestCase):
    def test_stop_is_quick_and_skips_shutdown(self):
        port = free_port()
        r = pm.RigctldProcess("rigctld (dummy)", ["rigctld", "-m", "1", "-t", str(port)])
        self.assertTrue(r.start())
        self.addCleanup(r.stop)
        for _ in range(40):
            if rig_link.get_freq(port):
                break
            time.sleep(0.1)
        self.assertTrue(rig_link.link(port).connected)
        t = time.monotonic()
        r.stop()
        self.assertLess(time.monotonic() - t, 3.0)
        self.assertFalse(r.is_running)
        self.assertEqual(r._proc.returncode, -9)          # SIGKILL: rig_close never ran
        self.assertFalse(rig_link.link(port).connected)
        rig_link.close(port)


if __name__ == "__main__":
    unittest.main()
