"""The radio panel's plain parts (no GTK): which radios get one, what it remembers, its labels."""
import os
import tempfile
import unittest
from unittest import mock

import config as cfgmod
import tx500


class PanelPlain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        p = mock.patch.object(cfgmod, "save_config", lambda *a, **k: None)
        p.start()
        self.addCleanup(p.stop)

    def test_only_radios_with_a_panel(self):
        import radio_panel as rp
        cfg = {"radios": {"TX-500": {"hamlib_model": 2050}, "FT-991A": {"hamlib_model": 1035},
                          "KX3": {"hamlib_model": 2045}}}
        self.assertTrue(rp.has_panel(cfg, "TX-500"))
        self.assertFalse(rp.has_panel(cfg, "FT-991A"))
        self.assertFalse(rp.has_panel(cfg, "KX3"))
        self.assertFalse(rp.has_panel(cfg, ""))
        self.assertFalse(rp.has_panel(cfg, None))
        self.assertFalse(rp.has_panel({"radios": {}}, "TX-500"))

    def test_panel_models_match_the_controls_page(self):
        import radio_panel as rp
        import systems_page
        self.assertEqual(rp.PANEL_MODELS, set(systems_page.SystemsPage.CONTROLS))

    def test_remembers_open(self):
        import radio_panel as rp
        cfg = {}
        self.assertFalse(rp.wanted_open(cfg))
        rp.remember_open(cfg, True)
        self.assertTrue(rp.wanted_open(cfg))
        rp.remember_open(cfg, False)
        self.assertFalse(rp.wanted_open(cfg))

    def test_buttons_and_sliders_are_real_settings(self):
        import radio_panel as rp
        self.assertEqual({k for k, _l in rp.BUTTONS}, set(tx500.TOGGLES))
        for key, _l, _s in rp.SLIDERS:
            self.assertIn(key, tx500.LEVELS)

    def test_headline(self):
        import radio_panel as rp
        self.assertEqual(rp.headline({"freq": 14074000, "mode": "USB", "tx": False}), "14.0740 MHz USB · RX")
        self.assertEqual(rp.headline({"freq": None, "mode": "?", "tx": True}), "-- MHz ? · TX")


class BeforeRigctld(unittest.TestCase):
    def test_hook_runs_first_and_never_blocks_hf(self):
        import process_manager as pm
        cfg = {"radios": {"TX-500": {"hamlib_model": 2050, "device": "/dev/null", "baud": 9600,
                                     "rigctld_port": 45999}}}
        st = pm.OffGridStack.__new__(pm.OffGridStack)
        st.cfg = cfg
        st.before_rigctld = []
        seen = []
        st.before_rigctld.append(seen.append)
        st.before_rigctld.append(lambda r: 1 / 0)
        with mock.patch.object(pm.ManagedProcess, "start", lambda self: True), \
                mock.patch.object(pm.time, "sleep", lambda s: None):
            self.assertTrue(st.start_rigctld("TX-500"))
        self.assertEqual(seen, ["TX-500"])


if __name__ == "__main__":
    unittest.main()
