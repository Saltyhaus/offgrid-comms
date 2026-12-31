import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import data_setup as ds
import radio_profile as rp

CFG = {"radios": {"KX3": {"hamlib_model": 2045, "rigctld_port": 1}, "Odd": {"hamlib_model": 1, "rigctld_port": 1}}}


class Parse(unittest.TestCase):
    def test_outputs(self):
        self.assertEqual(ds.parse_apply("already matches 'data' -- nothing to change\n", 0), (0, [], []))
        out = "3 change(s) to 'data':\n...\n✓ 3 of 3 written and read back\n⚠ VOX isn't the way it was saved\n"
        self.assertEqual(ds.parse_apply(out, 0), (3, [], ["VOX isn't the way it was saved"]))
        out = "✓ 2 of 3 written and read back\n✗ FW filter width  (FW: wrote 0280, radio reads back 0270)\n"
        n, failed, _ = ds.parse_apply(out, 1)
        self.assertEqual((n, len(failed)), (2, 1))
        n, failed, _ = ds.parse_apply("CAT: no answer", 1)
        self.assertIsNone(n)
        self.assertTrue(failed)

    def test_voice(self):
        self.assertTrue(ds.is_voice("kx3", "2"))
        self.assertFalse(ds.is_voice("kx3", "6/0"))
        self.assertTrue(ds.is_voice("ft991a", "2"))
        self.assertFalse(ds.is_voice("ft991a", "C"))
        self.assertFalse(ds.is_voice("kx3", None))


class Run(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self._old = ds.PROFILE_HOME
        ds.PROFILE_HOME = self.home
        self._rm = ds.read_mode
        ds.read_mode = lambda pid, port: ("2", None)          # the radio says USB

    def tearDown(self):
        ds.PROFILE_HOME, ds.read_mode = self._old, self._rm

    def test_off_and_unsupported(self):
        self.assertEqual(ds.run({"radio_setup": {"auto_data": False}, **CFG}, "KX3", "mercury")["kind"], "off")
        self.assertEqual(ds.run(CFG, "Odd", "mercury")["kind"], "unsupported")
        self.assertEqual(ds.message(ds.run(CFG, "Odd", "mercury")), ("log", None))

    def test_no_setup_is_a_caution(self):
        r = ds.run(CFG, "KX3", "mercury")
        self.assertEqual((r["kind"], r["voice"], r["mode"]), ("none", True, "USB"))
        level, text = ds.message(r)
        self.assertEqual(level, "caution")
        self.assertIn("No DATA setup saved for the KX3", text)
        self.assertIn("USB", text)

    def test_applies_and_checks_the_mode(self):
        (self.home / "kx3").mkdir()
        (self.home / "kx3" / "data.json").write_text("{}")
        seen = []

        def runner(cmd, **_k):
            seen.append(cmd)
            return SimpleNamespace(stdout="✓ 4 of 4 written and read back\n", stderr="", returncode=0)
        ds.read_mode = lambda pid, port: ("6/0", None)
        r = ds.run(CFG, "KX3", "apps", runner=runner)
        self.assertEqual(seen[0][2:6], ["kx3", "data", "-y", "--no-handover"])
        self.assertEqual(ds.message(r), ("toast", "KX3 set for DATA · 4 changes"))
        ds.read_mode = lambda pid, port: ("2", None)          # something put it back in USB
        r = ds.run(CFG, "KX3", "apps", runner=runner)
        self.assertEqual(ds.message(r)[0], "caution")

    def test_default_on(self):
        self.assertTrue(ds.enabled({}))
        c = {}
        ds.set_enabled(c, False)
        self.assertFalse(ds.enabled(c))


class RxSettings(unittest.TestCase):
    def test_rx_written_after_the_mode_and_only_when_saved(self):
        spec = rp.RADIOS["kx3"]
        cur = {"menus": {}, "state": {}, "mode": "2", "rx": {"FW": "0200", "SQ": "025", "NB": "0"}}
        prof = {"menus": {}, "state": {}, "mode": "6/0", "rx": {"FW": "0280", "SQ": "000", "NB": "0"}}
        ch = rp.plan(cur, prof, spec, set())
        self.assertEqual(ch[0][0], "mode")
        self.assertEqual([c[1] for c in ch if c[0] == "rx"], ["FW", "SQ"])
        old = dict(prof)
        old.pop("rx")                                          # a DATA setup saved before rx existed
        self.assertEqual([c for c in rp.plan(cur, old, spec, set()) if c[0] == "rx"], [])
        self.assertIn("filter width", rp.describe(ch[1], spec, {}))


if __name__ == "__main__":
    unittest.main()


class VoiceNet(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self._old, self._rm = ds.PROFILE_HOME, ds.read_mode
        ds.PROFILE_HOME = self.home

    def tearDown(self):
        ds.PROFILE_HOME, ds.read_mode = self._old, self._rm

    def test_voice_net_gets_the_voice_setup(self):
        (self.home / "kx3").mkdir()
        (self.home / "kx3" / "voice.json").write_text("{}")
        seen = []

        def runner(cmd, **_k):
            seen.append(cmd)
            return SimpleNamespace(stdout="✓ 2 of 2 written and read back\n", stderr="", returncode=0)
        ds.read_mode = lambda pid, port: ("2", None)          # USB: right for voice
        r = ds.run(CFG, "KX3", "voice", runner=runner)
        self.assertEqual(seen[0][3], "voice")
        self.assertEqual(ds.message(r), ("toast", "KX3 set for VOICE · 2 changes"))
        ds.read_mode = lambda pid, port: ("6/0", None)        # still DATA
        self.assertEqual(ds.message(ds.run(CFG, "KX3", "voice", runner=runner))[0], "caution")

    def test_no_voice_setup_is_quiet(self):
        ds.read_mode = lambda pid, port: ("2", None)
        self.assertEqual(ds.message(ds.run(CFG, "KX3", "voice"))[0], "log")


class VoiceNetNoSetup(unittest.TestCase):
    def test_data_mode_on_a_voice_net_warns_even_without_a_setup(self):
        old, rm = ds.PROFILE_HOME, ds.read_mode
        try:
            ds.PROFILE_HOME = Path(tempfile.mkdtemp())
            ds.read_mode = lambda pid, port: ("6/0", None)       # DATA A
            level, text = ds.message(ds.run(CFG, "KX3", "voice"))
            self.assertEqual(level, "caution")
            self.assertIn("not voice", text)
        finally:
            ds.PROFILE_HOME, ds.read_mode = old, rm
