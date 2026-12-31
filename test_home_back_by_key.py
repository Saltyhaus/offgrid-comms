"""Home answering on its own key ends a stand-in's claim (Dec 22: -2 and -3 kept -4 as stand-in all day)."""
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import home_key
import mercury_crypto as mcr
import page_messages as pmod
import standin

HOME_PUB = bytes([1]) * 32
S4_PUB = bytes([4]) * 32


def mc():
    return {"mycall": "AG7JC-2", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-4"]}


class HomeAt(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        p = mock.patch.object(mcr, "key_dir", lambda dd=None: Path(dd) if dd else Path(self.d))
        p.start()
        self.addCleanup(p.stop)
        mcr.add_peer("AG7JC", HOME_PUB)
        mcr.add_peer("AG7JC-4", S4_PUB)

    def test_only_homes_own_key_marks_it(self):
        self.assertEqual(home_key.home_answered_at(), 0)
        home_key.answered(mc(), "AG7JC-4")
        self.assertEqual(home_key.home_answered_at(), 0)
        t0 = time.time()
        home_key.answered(mc(), "AG7JC")
        self.assertGreaterEqual(home_key.home_answered_at(), t0)

    def state(self, claim_t):
        w = SimpleNamespace(cfg={"mercury": mc()}, _notices=[{"x": 1}], _inbox_msgs=[])
        w.home_state = pmod.MessagesMixin.home_state.__get__(w)
        st = {"home": "AG7JC", "state": "standin", "who": "AG7JC-4", "claimed": claim_t,
              "renewed": claim_t, "home_heard": None, "drill": False}
        with mock.patch.object(pmod.notices, "standing_in", return_value={}), \
                mock.patch.object(standin, "home_state", return_value=st):
            return w.home_state()

    def test_claim_before_home_answered_is_over(self):
        claim = time.time() - 600
        self.assertEqual(self.state(claim)["state"], "standin")       # nothing from home yet
        home_key.answered(mc(), "AG7JC")
        st = self.state(claim)
        self.assertEqual(st["state"], "home")
        self.assertIsNone(st["who"])

    def test_a_newer_claim_still_counts(self):
        home_key.answered(mc(), "AG7JC")
        self.assertEqual(self.state(time.time() + 5)["state"], "standin")


if __name__ == "__main__":
    unittest.main()
