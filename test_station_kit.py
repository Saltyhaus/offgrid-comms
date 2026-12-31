"""Station kit: build on home, check, import on a new station."""

import json
import tempfile
import unittest
from pathlib import Path

import comm_plans
import fsp
import keys
import station_kit as sk


class Kit(unittest.TestCase):
    def setUp(self):
        # never this computer's own plans, keys or state (an older version of this
        # test left a "Club Plan" behind on every update)
        from unittest import mock
        tmp = Path(tempfile.mkdtemp())
        for mod, attr, val in ((fsp, "DIR", tmp / "fsp"), (fsp, "STATE", tmp / "fsp_state.json"),
                               (keys, "DIR", tmp / "keys")):
            pt = mock.patch.object(mod, attr, val)
            pt.start()
            self.addCleanup(pt.stop)
        self.home_keys = Path(tempfile.mkdtemp())            # home's own key folder
        self.home_pub = keys.station_pub(d=self.home_keys)
        plan = fsp.template("ares", name="Club Plan", author="AG7JC")
        plan = fsp.set_key(plan, "AG7JC", "master", self.home_pub, d=Path(tempfile.mkdtemp()))
        out = Path(tempfile.mkdtemp()) / "club.fsp"
        fsp.export(plan, out, call="AG7JC", passphrase="correct horse", d=self.home_keys)
        self.plan_text = out.read_text()
        net = comm_plans.validate({"name": "Club nets", "nets": [{"name": "Tuesday", "freq_mhz": 146.52,
                                                                  "mode": "FM", "windows": "tue 19:00-19:30"}]})
        self.kit = sk.build("ag7jc", self.home_pub, [("AG7JC-2", "MSI"), ("AG7JC-3", "Offgrid")],
                            plan_text=self.plan_text, comm_plan_list=[net], home_name="Shack")

    def test_round_trip_and_describe(self):
        k = sk.loads(sk.dumps(self.kit))
        self.assertEqual(sk.file_name(k), "AG7JC-station-kit.ogkit")
        lines = sk.describe(k)
        self.assertIn("Home: AG7JC (Shack)", lines)
        self.assertIn("Stations: AG7JC-2 (MSI), AG7JC-3 (Offgrid)", lines)
        self.assertTrue(any("locked" in x for x in lines))
        self.assertEqual(sk.home_words(k), keys.fingerprint(self.home_pub))

    def test_refuses_broken_kits(self):
        for bad in ("nope", "{}", json.dumps({"format": sk.FORMAT, "home": {"call": "AG7JC", "key": "x"}})):
            with self.assertRaises(sk.Bad):
                sk.loads(bad)
        k = dict(self.kit, home=dict(self.kit["home"], call="N6TEST"))
        with self.assertRaises(sk.Bad):
            sk.loads(json.dumps(k))                            # key for AG7JC, kit says N6TEST

    def test_apply_and_plan(self):
        k = sk.loads(sk.dumps(self.kit))
        cfg = {"mercury": {"mycall": "AG7JC-5"}}
        plans = Path(tempfile.mkdtemp())
        changed, notes = sk.apply(k, cfg, "ag7jc-5", plans_dir=plans)
        mc = cfg["mercury"]
        self.assertEqual(mc["peers"], ["AG7JC"])
        self.assertEqual(mc["field_stations"], ["AG7JC-2", "AG7JC-3", "AG7JC-5"])
        self.assertEqual(mc["station_names"], {"AG7JC": "Shack", "AG7JC-2": "MSI", "AG7JC-3": "Offgrid"})
        self.assertEqual([p["name"] for p in comm_plans.load_all(plans)], ["Club nets"])
        with self.assertRaises(ValueError):                    # not trusted yet: refused
            sk.apply_plan(k, "correct horse", "AG7JC-5", keys.station_pub())
        sk.trust_home(k)
        with self.assertRaises(fsp.NeedPassphrase):
            sk.apply_plan(k, None, "AG7JC-5", keys.station_pub())
        saved = sk.apply_plan(k, "correct horse", "AG7JC-5", keys.station_pub())
        self.assertEqual((saved["name"], saved["scale"]["preset"]), ("Club Plan", "ares"))
        self.assertEqual(fsp.load_state()["active"], saved["_id"])

    def test_kit_never_sets_mercury_levels(self):
        """Dec 29: home's mercury.ini [audio] (its FT-991A's TX gain) stays out of a field
        station; the other Mercury and mail settings still come in."""
        settings = {"format": "offgrid-settings/1", "from": "AG7JC", "made": 1, "parts": {
            "mercury": {"quick_messages": ["All well"], "resume_mail_after": 300,
                        "ini": {"audio": {"tx_gain_db": "-4.0"}}}}}
        kit = sk.build("ag7jc", self.home_pub, [("AG7JC-3", "Offgrid")], settings=settings)
        k = sk.loads(sk.dumps(kit))
        work = Path(tempfile.mkdtemp())
        (work / "mercury.ini").write_text("[audio]\ntx_gain_db = -13.0\n")
        cfg = {"mercury": {"mycall": "AG7JC-3", "workdir": str(work)}}
        _changed, notes = sk.apply(k, cfg, "AG7JC-3")
        self.assertIn("-13.0", (work / "mercury.ini").read_text())
        self.assertNotIn("-4.0", (work / "mercury.ini").read_text())
        self.assertEqual(cfg["mercury"]["quick_messages"], ["All well"])
        self.assertEqual(cfg["mercury"]["resume_mail_after"], 300)
        self.assertTrue(any("audio levels" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
