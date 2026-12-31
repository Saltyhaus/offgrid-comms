"""config.json edited by hand while the app runs: reloaded, never overwritten."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfgmod  # noqa: E402


class Reload(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.old = (cfgmod.CONFIG_DIR, cfgmod.CONFIG_PATH)
        cfgmod.CONFIG_DIR, cfgmod.CONFIG_PATH = d, d / "config.json"
        self.cfg = cfgmod.load_config()

    def tearDown(self):
        cfgmod.CONFIG_DIR, cfgmod.CONFIG_PATH = self.old

    def edit(self, fn):
        time.sleep(0.01)
        data = json.loads(cfgmod.CONFIG_PATH.read_text())
        fn(data)
        cfgmod.CONFIG_PATH.write_text(json.dumps(data))

    def test_app_save_keeps_hand_edits(self):
        self.edit(lambda d: d["mercury"].__setitem__("mycall", "AG7JC-3"))
        self.assertTrue(cfgmod.changed_on_disk())
        self.cfg["last_radio"] = "KX3"
        self.cfg["mercury"]["mycall"] = "STALE"              # the app's old in-memory copy
        cfgmod.save_config(self.cfg, changed=["last_radio"])
        disk = json.loads(cfgmod.CONFIG_PATH.read_text())
        self.assertEqual(disk["mercury"]["mycall"], "AG7JC-3")
        self.assertEqual(disk["last_radio"], "KX3")
        self.assertEqual(self.cfg["mercury"]["mycall"], "AG7JC-3")   # the app now sees the edit too
        self.assertFalse(cfgmod.changed_on_disk())

    def test_reload_in_place(self):
        same = self.cfg
        self.edit(lambda d: d.__setitem__("last_mode", "Robust"))
        self.assertTrue(cfgmod.reload_into(self.cfg))
        self.assertIs(same, self.cfg)
        self.assertEqual(self.cfg["last_mode"], "Robust")
        self.assertIn("pat", self.cfg)                       # defaults still filled in

    def test_half_saved_edit_left_alone(self):
        time.sleep(0.01)
        cfgmod.CONFIG_PATH.write_text('{"mercury": {')      # editor mid-save
        self.cfg["last_radio"] = "KX3"
        cfgmod.save_config(self.cfg, changed=["last_radio"])
        self.assertEqual(cfgmod.CONFIG_PATH.read_text(), '{"mercury": {')
        self.assertFalse(cfgmod.reload_into(self.cfg))
        self.assertEqual(self.cfg["last_radio"], "KX3")

    def test_own_saves_dont_count_as_edits(self):
        self.cfg["last_mode"] = "Fast"
        cfgmod.save_config(self.cfg, changed=["last_mode"])
        self.assertFalse(cfgmod.changed_on_disk())


if __name__ == "__main__":
    unittest.main()
