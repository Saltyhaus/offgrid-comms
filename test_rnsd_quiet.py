"""rnsd's repeating interface errors reach the log once (Dec 21 on -2: ~1000 lines in an hour)."""
import unittest

import process_manager as pm


class RnsdQuiet(unittest.TestCase):
    def test_once_each(self):
        q = pm.RepeatsOnce("rnsd")
        a = "[2026-12-21 22:07:04] [Error]    AutoInterface[Default Interface] No multicast echoes received on wlo1.\n"
        b = a.replace("22:07:04", "22:07:08")
        c = "[2026-12-21 22:07:07] [Error]    Error while reconnecting port ... tnc/kiss\n"
        out = [q(x) for x in (a, b, c, a.replace("22:07:04", "22:09:00"))]
        self.assertIn("(repeats hidden)", out[0])
        self.assertIsNone(out[1])
        self.assertIsNotNone(out[2])
        self.assertIsNone(out[3])


if __name__ == "__main__":
    unittest.main()
