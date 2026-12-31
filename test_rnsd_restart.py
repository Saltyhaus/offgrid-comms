"""Dec 16: VHF APRS -> MESH restarted rnsd, MeshChatX kept the old shared instance and the
tablet's messages timed out until MeshChatX was restarted by hand."""
import unittest
from unittest import mock

import process_manager as pm


class Proc:
    def __init__(self, running=True):
        self.is_running, self.events = running, []

    def stop(self):
        self.is_running = False


def stack(mc_running):
    s = pm.OffGridStack.__new__(pm.OffGridStack)
    s.rnsd = Proc()
    s.meshchatx = Proc(mc_running) if mc_running is not None else None
    order = []
    s.stop_rnsd = lambda riders=True: order.append("stop rnsd")
    s.start_rnsd = lambda: order.append("start rnsd") or True
    s.start_meshchatx = lambda: order.append("start mc") or True
    orig_stop = s.meshchatx.stop if s.meshchatx else None
    if s.meshchatx:
        def mc_stop():
            order.append("stop mc")
            orig_stop()
        s.meshchatx.stop = mc_stop
    return s, order


def nomad(active):
    n = mock.Mock()
    n.state.return_value = {"installed": True, "active": active}
    return n


class Restart(unittest.TestCase):
    def test_meshchatx_and_nomadnet_come_back_with_rnsd(self):
        s, order = stack(True)
        n = nomad(True)
        self.assertEqual(s.restart_rnsd(nomadnet=n), ["rnsd", "MeshChatX", "NomadNet"])
        self.assertEqual(order, ["stop mc", "stop rnsd", "start rnsd", "start mc"])
        n.stop.assert_called_once()
        n.start.assert_called_once()

    def test_only_what_was_running(self):
        s, order = stack(False)
        n = nomad(False)
        self.assertEqual(s.restart_rnsd(nomadnet=n), ["rnsd"])
        self.assertEqual(order, ["stop rnsd", "start rnsd"])
        n.start.assert_not_called()

    def test_no_meshchatx_at_all(self):
        s, order = stack(None)
        self.assertEqual(s.restart_rnsd(nomadnet=nomad(False)), ["rnsd"])

    def test_nomadnet_trouble_never_stops_rnsd(self):
        s, order = stack(False)
        n = mock.Mock()
        n.state.side_effect = RuntimeError("systemctl gone")
        self.assertEqual(s.restart_rnsd(nomadnet=n), ["rnsd"])
        self.assertEqual(order, ["stop rnsd", "start rnsd"])


if __name__ == "__main__":
    unittest.main()
