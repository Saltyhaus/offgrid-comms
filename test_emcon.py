import unittest

import emcon


class Levels(unittest.TestCase):
    def test_what_each_level_allows(self):
        table = {w: [emcon.allows(n, w) for n in (1, 2, 3, 4)] for w in emcon.LIMITS}
        self.assertEqual(table["auto_resume"], [True, False, False, False])
        self.assertEqual(table["reticulum_hf"], [True, False, False, False])
        self.assertEqual(table["mail_auto"], [True, True, False, False])
        self.assertEqual(table["tnc"], [True, True, False, False])
        self.assertEqual(table["mail_manual"], [True, True, True, False])
        self.assertEqual(table["hf"], [True, True, True, False])

    def test_labels(self):
        self.assertEqual(emcon.label(3), "EMCON 3 · Silence")
        self.assertEqual(emcon.label(None), "EMCON 1 · Routine")
        self.assertIn("Lower EMCON", emcon.blocked_text(4, "hf"))
