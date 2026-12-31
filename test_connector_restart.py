"""Take over / hand back restart the connector: wait for Mercury to let go of the old one
instead of taking it for another program and leaving mail paused (AG7JC-4, Dec 2)."""
import unittest

import process_manager as pm


class FakeProc:
    is_running = False

    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


def stack(clients):
    st = pm.OffGridStack.__new__(pm.OffGridStack)
    st.cfg = {"mercury": {"base_port": 8300}}
    st.connector = FakeProc()
    st.mail_paused = False
    seq = list(clients)
    st.mercury_clients = lambda: seq.pop(0) if len(seq) > 1 else seq[0]
    st.started = []
    st._start_connector = lambda: st.started.append(1) or True
    return st


class Restart(unittest.TestCase):
    def setUp(self):
        self._orig = pm.OffGridStack.mercury_running
        pm.OffGridStack.mercury_running = property(lambda s: True)

    def tearDown(self):
        pm.OffGridStack.mercury_running = self._orig

    def test_waits_for_the_old_connection_to_clear(self):
        st = stack([1, 1, 1, 0])                    # Mercury still shows the old connector a moment
        ok, msg = st.restart_connector(sleep=lambda s: None)
        self.assertTrue(ok, msg)
        self.assertTrue(st.connector.stopped)
        self.assertEqual(st.started, [1])
        self.assertFalse(st.mail_paused)

    def test_another_program_really_holds_it(self):
        st = stack([1])
        ok, msg = st.restart_connector(wait_s=1.0, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("another program", msg)
        self.assertEqual(st.started, [])
        self.assertTrue(st.mail_paused)

    def test_the_old_way_would_have_failed(self):
        # what take over did before: pause, then resume at once -> 'another program is using Mercury'
        st = stack([1, 0])
        st.connector._proc = None                   # stopped: connector_running is False
        pm.OffGridStack.pause_mail(st)
        ok, msg = pm.OffGridStack.resume_mail(st)
        self.assertFalse(ok)
        self.assertIn("another program", msg)


if __name__ == "__main__":
    unittest.main()
