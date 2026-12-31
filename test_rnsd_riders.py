"""Dec 19: rnsd stopped, MeshChatX kept running -- and without rnsd it can start a Reticulum of its own,
outside EMCON and the VHF switch. Stopping rnsd now stops what rides it; rnsd exiting by itself too."""
import unittest
from unittest import mock

import process_manager as pm


class Proc:
    def __init__(self, running=True):
        self.is_running = running
        self.stopped = 0

    def stop(self):
        self.is_running = False
        self.stopped += 1


class NN:
    def __init__(self, line="[mesh] NomadNet node stopped (OffGrid quit)"):
        self.line, self.calls = line, 0

    def on_app_quit(self, cfg):
        self.calls += 1
        return self.line

    def state(self):
        return {"installed": True, "active": True}

    def stop(self):
        pass

    def start(self):
        pass


def stack():
    s = pm.OffGridStack.__new__(pm.OffGridStack)
    s.cfg = {}
    s.rnsd, s.meshchatx = Proc(), Proc()
    return s


class StopRnsd(unittest.TestCase):
    def test_riders_go_with_it(self):
        s, nn = stack(), NN()
        said = s.stop_rnsd(nomadnet=nn)
        self.assertFalse(s.meshchatx.is_running)
        self.assertFalse(s.rnsd.is_running)
        self.assertEqual(nn.calls, 1)                       # NomadNet: the quit rule (stays if set to run with the computer)
        self.assertIn("[mesh] MeshChatX stopped (rnsd stopped)", said)
        self.assertIn("[mesh] NomadNet node stopped (rnsd stopped)", said)

    def test_nomadnet_set_to_run_with_the_computer_stays(self):
        s, nn = stack(), NN(line="")
        said = s.stop_rnsd(nomadnet=nn)
        self.assertEqual(said, ["[mesh] MeshChatX stopped (rnsd stopped)"])

    def test_restart_brings_them_back_not_stops(self):
        s = stack()
        started = []
        s.start_rnsd = lambda: (setattr(s, "rnsd", Proc()), started.append("rnsd"))
        s.start_meshchatx = lambda: started.append("mc")
        done = s.restart_rnsd(nomadnet=NN())
        self.assertEqual(done, ["rnsd", "MeshChatX", "NomadNet"])
        self.assertEqual(started, ["rnsd", "mc"])
        self.assertFalse(s._restarting)


class Orphaned(unittest.TestCase):
    def test_rnsd_gone_meshchatx_left(self):
        s = stack()
        self.assertFalse(s.orphaned_riders())
        s.rnsd.is_running = False                           # exited / killed outside OffGrid
        self.assertTrue(s.orphaned_riders())
        s._restarting = True                                # mid-restart: not orphaned
        self.assertFalse(s.orphaned_riders())

    def test_not_ours(self):
        s = stack()
        s.rnsd = None                                       # an rnsd OffGrid didn't start (systemd, by hand)
        self.assertFalse(s.orphaned_riders())
