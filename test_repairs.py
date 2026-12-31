"""The one-time repair for the test "Club Plan" older updates left behind."""

import tempfile
import unittest
from pathlib import Path

import fsp
import keys
import repairs


class UndoTestPlan(unittest.TestCase):
    def test_removes_the_test_plan_and_restores_home(self):
        tmp = Path(tempfile.mkdtemp())
        pd, st, kd = tmp / "fsp", tmp / "fsp_state.json", tmp / "keys"
        real_home = keys.station_pub(d=tmp / "home")
        test_home = keys.station_pub(d=tmp / "test")
        mine = fsp.save(fsp.template("marsec", name="Family MARSEC", author="AG7JC"), d=pd)
        mine = fsp.set_key(mine, "AG7JC", "master", real_home, d=pd)
        club = fsp.set_key(fsp.save(fsp.template("ares", name="Club Plan", author="AG7JC"), d=pd),
                           "AG7JC", "master", test_home, d=pd)
        fsp.save_state({"active": club["_id"]}, st)
        keys.trust("N7CALL", keys.station_pub(d=tmp / "o"), "station", "by hand", d=kd)
        keys.trust("AG7JC", test_home, "master", "station kit, words checked 2026-11-23", d=kd)
        notes = []
        self.assertTrue(repairs.undo_test_plan(notes.append, fsp_dir=pd, state_path=st, keys_dir=kd))
        self.assertEqual([p["name"] for p in fsp.load_all(pd)], ["Family MARSEC"])
        self.assertEqual(fsp.load_state(st)["active"], mine["_id"])
        t = keys.trusted(kd)
        self.assertEqual(t["AG7JC"]["pub"], keys.clean_pub(real_home))
        self.assertIn("N7CALL", t)                                   # nothing else touched
        self.assertIn("Club Plan", notes[0])
        # a second start: nothing to do
        self.assertFalse(repairs.undo_test_plan(notes.append, fsp_dir=pd, state_path=st, keys_dir=kd))

    def test_leaves_a_real_club_plan_alone(self):
        tmp = Path(tempfile.mkdtemp())
        pd = tmp / "fsp"
        p = fsp.save(fsp.template("ares", name="Club Plan", author="N7TEST"), d=pd)
        fsp.set_key(p, "N7TEST", "master", keys.station_pub(d=tmp / "w"), d=pd)
        self.assertFalse(repairs.undo_test_plan(lambda *_a: None, fsp_dir=pd, state_path=tmp / "s.json",
                                                keys_dir=tmp / "k"))
        self.assertEqual(len(fsp.load_all(pd)), 1)


if __name__ == "__main__":
    unittest.main()
