"""OffGrid opens at the size it was last closed at."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config


class WindowSize(unittest.TestCase):
    def test_saved_size(self):
        self.assertEqual(config.window_size({"window_size": {"w": 1500, "h": 900, "max": False}}, (900, 1000)),
                         (1500, 900, False))
        self.assertEqual(config.window_size({"window_size": {"w": 1500, "h": 900, "max": True}}, (900, 1000)),
                         (1500, 900, True))

    def test_nothing_saved_or_nonsense(self):
        for cfg in ({}, {"window_size": None}, {"window_size": {"w": "x"}}, {"window_size": {"w": 100, "h": 50}},
                    {"window": {"always_on_top": True}}):
            self.assertEqual(config.window_size(cfg, (900, 1000))[:2], (900, 1000), cfg)


if __name__ == "__main__":
    unittest.main()
