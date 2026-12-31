"""tones.py stands alone, so home can copy it for comm_plans.py (Dec 27)."""
import subprocess
import sys
import unittest

import tones
import uvpro_channels as uc


class Tones(unittest.TestCase):
    def test_same_as_before(self):
        self.assertEqual(tones.parse_tone("100"), 10000)
        self.assertEqual(tones.parse_tone("D023"), 23)
        self.assertEqual(tones.tone_text(10000), "100.0")
        self.assertEqual(tones.tone_text(23), "D023")
        self.assertIs(uc.parse_tone, tones.parse_tone)         # older callers still work

    def test_comm_plans_needs_no_uvpro(self):
        code = ("import sys, comm_plans; "
                "comm_plans._radio_fields('n', 146.52, {'tone_tx': '100'}); "
                "print('benshi' in sys.modules, 'uvpro_channels' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), "False False", out.stderr)
