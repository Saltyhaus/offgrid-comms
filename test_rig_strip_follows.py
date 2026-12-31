"""Dec 18: the strip on Messages follows the chat -- HF chat the HF rig, APRS chat the VHF screen --
and RADIO opens that tab."""
import time
import unittest
from unittest import mock

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

import rig_strip_gtk  # noqa: E402


class Follows(unittest.TestCase):
    def setUp(self):
        if not Gtk.init_check():
            self.skipTest("no display")
        w = mock.Mock()
        w.cfg = {"features": {"vhf": True}}
        w._band = "vhf"
        w._hf_state = lambda: "mercury"
        w.vhf_display.snapshot.return_value = {
            "state": "aprs", "tnc": "UV-PRO", "linked": True, "freq_mhz": 144.39, "now": time.time(),
            "log": [{"dir": "rx", "t": time.time() - 30, "line": "N6CALL-9>APRS,WIDE1-1*:x"}]}
        self.w = w
        self.s = rig_strip_gtk.RigStrip(w)

    def test_aprs_chat_shows_vhf(self):
        self.s.render()
        self.assertEqual(self.s.band, "vhf")
        self.assertEqual(self.s.freq.get_label(), "144.390")
        self.assertEqual(self.s.t_setup.get_label(), "APRS")
        self.assertIn("UV-PRO LINK", self.s.info.get_label())
        self.assertEqual(self.s.vhf.get_label(), "HF MERCURY")         # the other radio, small
        self.assertNotIn("over", self.s.segs[-1].get_css_classes())

    def test_radio_opens_that_tab(self):
        self.s.open()
        self.w._show_radio_tab.assert_called_once_with("vhf")
        self.w.view.set_visible_child_name.assert_called_with("radio")
        self.w._band = "hf"
        self.s.open()
        self.w._show_radio_tab.assert_called_with("hf")

    def test_vhf_feature_off_stays_hf(self):
        self.w.cfg = {"features": {"vhf": False}}
        self.assertEqual(self.s.which(), "hf")


if __name__ == "__main__":
    unittest.main()


class TabButtonFollows(unittest.TestCase):
    """Dec 18: RADIO from HF chat after VHF was last open showed the HF screen with the VHF tab lit."""

    def test_tab_button_moves_with_the_screen(self):
        if not Gtk.init_check():
            self.skipTest("no display")
        import page_radio
        w = mock.Mock()
        w.cfg = {"ui": {"radio_tab": "vhf"}}
        w.radio_screens = Gtk.Stack()
        for k in ("hf", "vhf"):
            w.radio_screens.add_named(Gtk.Box(), k)
        hf = Gtk.ToggleButton()
        vhf = Gtk.ToggleButton(group=hf, active=True)
        w._tab_btns = {"hf": (hf, None), "vhf": (vhf, None)}
        del w._hfuse_row
        page_radio.RadioMixin._show_radio_tab(w, "hf")
        self.assertEqual(w.radio_screens.get_visible_child_name(), "hf")
        self.assertTrue(hf.get_active())
        self.assertFalse(vhf.get_active())
