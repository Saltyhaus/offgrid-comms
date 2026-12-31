"""Patch 96: the Console radio settings panel (pure parts)."""

import unittest

import radio_settings as rs
import rig_state
import tx500
from test_rig_state import KX3_CAPS, SIMPLE_CAPS


class Abilities(unittest.TestCase):
    def test_kx3(self):
        ab = dict(rs.abilities(rig_state.parse_caps(KX3_CAPS)))
        for k in ("Frequency", "S-meter", "Preamp", "NR", "Notch", "RIT", "XIT", "Split", "Power"):
            self.assertTrue(ab[k], k)
        self.assertFalse(ab["SWR"])          # not in this (trimmed) dump
        self.assertFalse(ab["ALC"])

    def test_simple_radio(self):
        ab = dict(rs.abilities(rig_state.parse_caps(SIMPLE_CAPS)))
        self.assertTrue(ab["NB"] and ab["S-meter"])
        self.assertFalse(ab["NR"] or ab["RIT"] or ab["Split"])

    def test_unknown(self):
        self.assertIsNone(rs.abilities(None))


class Sections(unittest.TestCase):
    def test_connection(self):
        rows = dict(rs.connection({"hamlib_model": 2045, "device": "/dev/ttyUSB0", "baud": 38400,
                                   "rigctld_port": 4533}, {"model": "KX3"}))
        self.assertEqual(rows["Rig model"], "KX3 (2045)")
        self.assertEqual(rows["rigctld port"], "4533")
        self.assertEqual(dict(rs.connection({}))["Port"], "not set")

    def test_audio(self):
        st = {"card": "Device", "percent": 62, "muted": False, "rx_percent": 48, "rx_muted": False}
        rows = rs.audio_lines(st, saved=61)
        self.assertEqual(rows[1], ("TX level", 62, "saved level"))
        self.assertEqual(rows[2][:2], ("RX level", 48))
        self.assertEqual(rs.audio_lines(st)[1][2], "not saved yet")
        self.assertEqual(rs.audio_lines(dict(st, muted=True), 62)[1][2], "muted")
        self.assertEqual(rs.audio_lines({"error": "the sound card X isn't plugged in here"})[0][2],
                         "the sound card X isn't plugged in here")

    def test_check_summary(self):
        self.assertEqual(rs.check_summary([{"ok": True}, {"ok": None}]), "All good")
        self.assertEqual(rs.check_summary([{"ok": False}, {"ok": False}, {"ok": True}]), "2 things to fix")


class TX500Verified(unittest.TestCase):
    def test_nothing_left_to_verify(self):
        self.assertEqual(tx500.VERIFY, ())


if __name__ == "__main__":
    unittest.main()
