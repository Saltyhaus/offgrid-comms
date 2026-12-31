"""Feature presets."""

import unittest

import features


class Presets(unittest.TestCase):
    def test_presets_round_trip(self):
        cfg = {}
        self.assertEqual(features.preset_of(cfg), "everything")
        features.apply_preset(cfg, "basic")
        self.assertFalse(any(features.on(cfg, k) for k in features.FEATURES))
        self.assertEqual(features.preset_of(cfg), "basic")
        features.apply_preset(cfg, "field")
        self.assertTrue(features.on(cfg, "vhf") and not features.on(cfg, "mesh"))
        features.set_on(cfg, "mesh", True)
        self.assertIsNone(features.preset_of(cfg))


if __name__ == "__main__":
    unittest.main()
