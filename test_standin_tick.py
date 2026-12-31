"""Ticking which stations may stand in for home (Radio settings > Encryption, Dec 21)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import home_key
import mercury_crypto as mcr
import standin


def mc():
    return {"mycall": "AG7JC-2", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-3", "AG7JC-4"]}


class Tick(unittest.TestCase):
    def test_first_change_keeps_the_rest(self):
        m = mc()
        self.assertTrue(standin.may_stand_in(m, "AG7JC-3"))
        standin.set_may_stand_in(m, "AG7JC-3", False)
        self.assertEqual(m["standin_ok"], ["AG7JC-2", "AG7JC-4"])
        self.assertFalse(standin.may_stand_in(m, "AG7JC-3"))
        self.assertTrue(standin.may_stand_in(m, "ag7jc-4"))
        standin.set_may_stand_in(m, "ag7jc-3", True)
        self.assertTrue(standin.may_stand_in(m, "AG7JC-3"))

    def test_window_untick_puts_home_key_back(self):
        import radio_settings_gtk
        d = tempfile.mkdtemp()
        with mock.patch.object(mcr, "key_dir", lambda dd=None: Path(dd) if dd else Path(d)), \
                mock.patch("config.save_config") as save:
            mcr.add_peer("AG7JC", bytes([1]) * 32)
            mcr.add_peer("AG7JC-4", bytes([4]) * 32)
            m = mc()
            home_key.try_next(m)                              # trying -4's key
            self.assertEqual(home_key.current(m), "AG7JC-4")
            rs = mock.Mock()
            rs.w.cfg = {"mercury": m}
            logs = []
            rs.w._log = logs.append
            radio_settings_gtk.RadioSettings._set_standin(rs, "AG7JC-4", False)
            save.assert_called_once()
            self.assertEqual(home_key.current(m), "AG7JC")
            self.assertTrue(any("may no longer stand in" in ln for ln in logs))
            self.assertTrue(any("home's own key again" in ln for ln in logs))
            rs.fill_enc.assert_called_once()


if __name__ == "__main__":
    unittest.main()
