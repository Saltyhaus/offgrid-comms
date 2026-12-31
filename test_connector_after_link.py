"""Hand back / take over mid-link: the connector restarts after the link, not during it (Dec 22)."""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import page_messages as pmod


def win(link="connected"):
    w = SimpleNamespace()
    w.stack = mock.Mock(connector_running=True, mercury_running=True)
    w.stack.restart_connector.return_value = (True, "connector restarted")
    w._link_state = link
    w._hangup_since = None
    w._hangup_check_set = False
    w._connector_restart_due = None
    w.alert = mock.Mock()
    logs = []
    w._log = logs.append
    for n in ("_restart_connector", "_hanging_up"):
        setattr(w, n, getattr(pmod.MessagesMixin, n).__get__(w))
    return w, logs


class AfterLink(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(pmod, "GLib")
        p.start()
        self.addCleanup(p.stop)

    def test_waits_for_the_link(self):
        w, logs = win()
        w._restart_connector("after hand back")
        w.stack.restart_connector.assert_not_called()
        self.assertEqual(w._connector_restart_due, "after hand back")
        self.assertTrue(any("once this link ends" in ln for ln in logs))
        w._link_state = "idle"
        w._hangup_since = time.time()                 # still hanging up
        w._restart_connector(w._connector_restart_due)
        w.stack.restart_connector.assert_not_called()
        w._hangup_since = None                        # TNC: DISCONNECTED
        w._restart_connector(w._connector_restart_due)
        w.stack.restart_connector.assert_called_once()
        self.assertIsNone(w._connector_restart_due)

    def test_idle_goes_now(self):
        w, logs = win(link="idle")
        w._restart_connector("to answer as AG7JC")
        w.stack.restart_connector.assert_called_once()


if __name__ == "__main__":
    unittest.main()
