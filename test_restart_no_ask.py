"""A restart OffGrid makes itself never stops on the outbox question (Dec 22 on -4: the restart for
encryption asked 'Messages waiting in the outbox' with nobody there, and HF stayed off for two hours)."""
import types
import unittest
from unittest import mock

import page_plan


class RestartNoAsk(unittest.TestCase):
    def _w(self):
        w = types.SimpleNamespace()
        w._radio = "KX3"
        w._radio_plugged = lambda r: True
        w._remember_radio = lambda r: None
        w.stack = types.SimpleNamespace(modem73_running=False)
        w.cfg = {"mercury": {"outgoing_dir": "/nowhere"}}
        w.started, w.asked = [], []
        w._start_mercury_now = lambda radio, for_pat=False, stop_modem=False: w.started.append(radio)
        w.confirm = lambda *a, **k: w.asked.append(a[0])
        return w

    def test_restart_skips_the_question(self):
        cls = page_plan.PlanMixin
        w = self._w()
        with mock.patch.object(page_plan.hf_mail, "queued", return_value={"AG7JC-2": ["msg"]}), \
                mock.patch.object(page_plan.hf_mail, "all_peers", return_value=["AG7JC-2"]):
            cls.start_mercury(w)
            self.assertEqual((w.started, w.asked), ([], ["Messages waiting in the outbox"]))
            cls.start_mercury(w, restart=True)
            self.assertEqual(w.started, ["KX3"])
            self.assertEqual(len(w.asked), 1)


if __name__ == "__main__":
    unittest.main()
