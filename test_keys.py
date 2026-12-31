"""Station keys, signed and locked plan files, trust and fingerprints."""

import importlib.util
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

import fsp
import keys
from test_fsp import PLAN

HAVE = importlib.util.find_spec("cryptography") is not None   # else: sudo apt install python3-cryptography


@unittest.skipUnless(HAVE, "python3-cryptography isn't installed")
class Keys(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()) / "keys"

    def test_made_once_private(self):
        self.assertFalse(keys.have_key(self.d))
        a = keys.station_pub(self.d)
        self.assertEqual(a, keys.station_pub(self.d))
        self.assertEqual(stat.S_IMODE(os.stat(self.d / "station.key").st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.d).st_mode), 0o700)
        self.assertEqual(len(keys.fingerprint(a).split()), 6)
        b = keys.new_key(self.d)
        self.assertNotEqual(a, b)
        self.assertTrue(any(p.name.startswith("station.key.old-") for p in self.d.iterdir()))

    def test_words(self):
        self.assertEqual(len(keys.WORDS), 256)
        self.assertEqual(len(set(keys.WORDS)), 256)

    def test_pub_file(self):
        pub = keys.station_pub(self.d)
        self.assertEqual(keys.read_pub_file(keys.pub_file_text("ag7jc-2", pub)), ("AG7JC-2", pub))
        self.assertEqual(keys.read_pub_file(f"  {pub}\n"), ("", pub))
        with self.assertRaises(keys.KeyError_):
            keys.read_pub_file("hello")

    def test_sign_check_tamper(self):
        env = keys.sign("fsp", {"a": 1, "b": "ü"}, "ag7jc-2", d=self.d)
        self.assertTrue(keys.check(env))
        self.assertEqual(env["call"], "AG7JC-2")
        bad = json.loads(json.dumps(env))
        bad["data"]["a"] = 2
        with self.assertRaises(keys.KeyError_):
            keys.check(bad)
        other = dict(env, kind="notice")           # same data, other kind: different signature
        with self.assertRaises(keys.KeyError_):
            keys.check(other)

    def test_seal(self):
        box = keys.seal(b"secret plan", "correct horse")
        self.assertNotIn("secret", json.dumps(box))
        self.assertEqual(keys.unseal(box, "correct horse"), b"secret plan")
        with self.assertRaises(keys.KeyError_):
            keys.unseal(box, "wrong passphrase")
        with self.assertRaises(keys.KeyError_):
            keys.seal(b"x", "short")

    def test_trust(self):
        pub = keys.station_pub(self.d)
        self.assertEqual(keys.standing("AG7JC", pub, d=self.d), ("unknown", None))
        self.assertEqual(keys.standing("AG7JC", pub, d=self.d, my_pub=pub), ("mine", None))
        keys.trust("ag7jc", pub, "master", "fingerprint", d=self.d)
        self.assertEqual(keys.standing("AG7JC", pub, d=self.d), ("trusted", "master"))
        other = keys.new_key(self.d)
        self.assertEqual(keys.standing("AG7JC", other, d=self.d), ("changed", "master"))
        self.assertEqual(stat.S_IMODE(os.stat(self.d / "trusted.json").st_mode), 0o600)


@unittest.skipUnless(HAVE, "python3-cryptography isn't installed")
class SignedPlans(unittest.TestCase):
    """Two stations: the master signs on one, the other imports."""

    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.mk, self.sk = root / "master-keys", root / "station-keys"
        self.mplans, self.splans = root / "m-plans", root / "s-plans"
        self.mpub = keys.station_pub(self.mk)
        self.spub = keys.station_pub(self.sk)
        p = fsp.save(PLAN, self.mplans)
        p = fsp.set_key(p, "AG7JC-2", "master", self.mpub, d=self.mplans)
        self.plan = fsp.set_key(p, "AG7JC-4", "station", self.spub, d=self.mplans)
        self.out = root / "usb" / "plan.fsp"
        self.out.parent.mkdir()

    def test_keys_in_plan(self):
        self.assertEqual(self.plan["version"], 4)                 # 2 + two key changes
        self.assertEqual([k["call"] for k in self.plan["keys"]], ["AG7JC-2", "AG7JC-4"])
        with self.assertRaises(ValueError):
            fsp.validate(dict(PLAN, keys=[{"call": "X1", "role": "boss", "pub": self.mpub}]))
        with self.assertRaises(ValueError):
            fsp.validate(dict(PLAN, keys=[{"call": "X1", "pub": "nope"}]))
        p = fsp.drop_key(self.plan, "AG7JC-4", d=self.mplans)
        self.assertEqual([k["call"] for k in p["keys"]], ["AG7JC-2"])

    def test_first_import_then_verified(self):
        fsp.export(self.plan, self.out, call="AG7JC-2", passphrase="family plan 1", d=self.mk)
        self.assertTrue(fsp.is_private(self.out))
        self.assertNotIn("Second place", self.out.read_text())      # locked: nothing readable
        with self.assertRaises(fsp.NeedPassphrase):
            fsp.read_file(self.out)
        with self.assertRaises(ValueError):
            fsp.read_file(self.out, "wrong one")
        plan, env = fsp.read_file(self.out, "family plan 1")
        v = fsp.verdict(plan, env, "AG7JC-4", self.spub, d=self.sk)
        self.assertEqual((v["state"], v["role"]), ("unknown", "master"))   # first time: compare words
        keys.trust(v["call"], v["key"], v["role"], "fingerprint", d=self.sk)
        v = fsp.verdict(plan, env, "AG7JC-4", self.spub, d=self.sk)
        self.assertEqual(v["state"], "verified")
        self.assertEqual(keys.trust_from_plan(plan, v["call"], d=self.sk), ["AG7JC-4"])
        self.assertEqual(sorted(keys.trusted(self.sk)), ["AG7JC-2", "AG7JC-4"])
        # on the master's own computer it's its own signature
        self.assertEqual(fsp.verdict(plan, env, "AG7JC-2", self.mpub, d=self.mk)["state"], "mine")

    def test_tampered_file_refused(self):
        fsp.export(self.plan, self.out, call="AG7JC-2", d=self.mk)
        obj = json.loads(self.out.read_text())
        obj["data"]["levels"][2]["where"] = "somewhere else"
        self.out.write_text(json.dumps(obj))
        with self.assertRaises(ValueError) as e:
            fsp.read_file(self.out)
        self.assertIn("changed after it was signed", str(e.exception))

    def test_station_key_and_changed_key(self):
        keys.trust("AG7JC-4", self.spub, "station", "fingerprint", d=self.mk)
        fsp.export(self.plan, self.out, call="AG7JC-4", d=self.sk)
        plan, env = fsp.read_file(self.out)
        self.assertEqual(fsp.verdict(plan, env, d=self.mk)["state"], "station")
        keys.trust("AG7JC-4", self.mpub, "master", "x", d=self.mk)          # someone else's key on record
        self.assertEqual(fsp.verdict(plan, env, d=self.mk)["state"], "changed")

    def test_unsigned(self):
        fsp.export(self.plan, self.out)
        plan, env = fsp.read_file(self.out)
        self.assertIsNone(env)
        self.assertEqual(fsp.verdict(plan, env)["state"], "unsigned")


if __name__ == "__main__":
    unittest.main()
