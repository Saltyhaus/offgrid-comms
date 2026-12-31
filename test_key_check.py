"""The station key against the plan home signed (Dec 30)."""
import tempfile
import unittest
from pathlib import Path

import key_check
import keys


class KeyCheck(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.mine = keys.station_pub(d=self.d / "now")
        self.old = keys.station_pub(d=self.d / "old")

    def plan(self, pub, call="AG7JC-3"):
        return {"name": "Family", "_id": "fam", "keys": [{"call": "AG7JC", "role": "master", "pub": self.old},
                                                         {"call": call, "role": "station", "pub": pub}]}

    def test_match_and_unlisted_are_fine(self):
        self.assertIsNone(key_check.check("AG7JC-3", self.mine, [self.plan(self.mine)]))
        self.assertIsNone(key_check.check("AG7JC-3", self.mine, [self.plan(self.old, call="AG7JC-4")]))
        self.assertIsNone(key_check.check("AG7JC-3", self.mine, []))
        self.assertIsNone(key_check.check("", self.mine, [self.plan(self.old)]))

    def test_older_key_came_back(self):
        res = key_check.check("ag7jc-3", self.mine, [self.plan(self.old)])
        self.assertEqual(res["plan"], "Family")
        self.assertEqual(res["plan_words"], keys.fingerprint(self.old))
        self.assertEqual(res["my_words"], keys.fingerprint(self.mine))
        title, body = key_check.text(res)
        self.assertIn("doesn't match", title)
        self.assertIn(res["plan_words"], body)
        self.assertIn("Restore", body)

    def test_warned_once_per_pair(self):
        res = key_check.check("AG7JC-3", self.mine, [self.plan(self.old)])
        seen = self.d / "seen.json"
        self.assertTrue(key_check.new_to_warn(res, seen))
        self.assertFalse(key_check.new_to_warn(res, seen))
        other = dict(res, my_pub="X" * 44)
        self.assertTrue(key_check.new_to_warn(other, seen))

    def test_finds_the_plan_key_set_aside(self):
        root = self.d / "cfg"
        aside = root / "before-restore-20261230-0500" / "keys"
        aside.mkdir(parents=True)
        (aside / "station.key").write_bytes((self.d / "old" / "station.key").read_bytes())
        res = key_check.check("AG7JC-3", self.mine, [self.plan(self.old)])
        self.assertEqual(key_check.aside_has_plan_key(res, root), root / "before-restore-20261230-0500")
        self.assertIn("set aside", key_check.text(res, root / "x")[1])


if __name__ == "__main__":
    unittest.main()
