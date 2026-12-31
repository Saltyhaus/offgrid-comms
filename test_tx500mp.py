"""TX-500MP (Lab599 CAT rev. 4): the tuner (AC), the SWR meter (RM1), CTCSS (CT/CN), OffGrid's band
buttons -- against tx500_sim's pretend MP, never a real radio."""

import time
import unittest

import tx500
import tx500_sim
from radio_profile import CatError


def mp():
    sim = tx500_sim.Server(radio=tx500_sim.Radio("505"))
    return sim


class Bands(unittest.TestCase):
    def test_band_of_and_target(self):
        self.assertEqual(tx500.band_of(7_074_000), "40")
        self.assertEqual(tx500.band_of(50_313_000), "6")
        self.assertIsNone(tx500.band_of(9_000_000))
        self.assertEqual(tx500.band_target("20"), (14_250_000, "2"))
        mem = {"20": {"hz": 14_074_000, "mode": "6"}, "40": {"hz": 9_000_000, "mode": "1"}}
        self.assertEqual(tx500.band_target("20", mem), (14_074_000, "6"))
        self.assertEqual(tx500.band_target("40", mem), (7_200_000, "1"))      # not on the band: its start
        for name, lo, hi, start, mode in tx500.BANDS:
            self.assertTrue(lo <= start <= hi, name)
            self.assertIn(mode, tx500.MODES)

    def test_model_from_profile(self):
        self.assertTrue(tx500.is_mp({"hamlib_model": 2050, "lab599": "mp"}))
        self.assertFalse(tx500.is_mp({"hamlib_model": 2050}))
        self.assertEqual(tx500.model_label({"lab599": "mp"}), "TX-500MP")


class Swr(unittest.TestCase):
    def test_estimate(self):
        self.assertEqual(tx500.swr_estimate(6, {}), 3.1)            # Lab599's line until any are matched
        self.assertEqual(tx500.swr_estimate(10, None), 4.4)         # their app: 10 dots = 4.4
        self.assertEqual(tx500.swr_estimate(0, None), 1.0)
        self.assertEqual(tx500.swr_estimate(30, None), 9.9)
        cal = {"3": 1.2, "12": 2.0}
        self.assertEqual(tx500.swr_estimate(3, cal), 1.2)
        self.assertEqual(tx500.swr_estimate(12, cal), 2.0)
        self.assertAlmostEqual(tx500.swr_estimate(7, cal), 1.6, places=1)
        self.assertEqual(tx500.swr_estimate(0, cal), 1.0)
        self.assertGreater(tx500.swr_estimate(20, cal), 2.0)


class Tuner(unittest.TestCase):
    def test_on_bypass_and_tune(self):
        sim = mp()
        self.addCleanup(sim.close)
        sim.radio.tune_secs = 3                                  # a few polls at 0.4 s
        with tx500.TX500(sim.addr) as r:
            self.assertEqual(r.identify(), ("TX-500MP", True))
            self.assertEqual(r.tuner(), {"on": False, "tuning": False})
            seen = []
            res = r.tune(on_sample=lambda swr, w: seen.append((swr, w)))
            self.assertTrue(r.tuner()["on"])                     # switched in to tune
            self.assertFalse(r.tuner()["tuning"])
            self.assertTrue(seen)
            self.assertLess(res["swr"], seen[0][0])              # the SWR came down as it tuned
            self.assertEqual(res["watts"], 5.0)
            self.assertTrue(r.set_tuner(False) is False)
            self.assertEqual(r.tuner()["on"], False)
        self.assertFalse(sim.radio.v["PT"] == "1")

    def test_like_the_real_mp(self):
        """Dec 26, AG7JC-3's TX-500MP on a LiNK500: no answer to a bare set, garbage on CAT as it
        keys up, nothing while it tunes, and AC never says 'tuning'. Before: 'rigctld didn't answer
        in time' and the tune counted as failed."""
        sim = mp()
        self.addCleanup(sim.close)
        sim.radio.like_real_mp = True
        sim.radio.tune_secs = 2.5
        with tx500.TX500(sim.addr, timeout=1) as r:
            r.tuner()
            res = r.tune()
            self.assertTrue(res["seen"])
            self.assertTrue(res["garbled"])
            self.assertIsNone(res["swr"])                        # nothing readable while it transmitted
            self.assertGreaterEqual(res["secs"], 2.0)
            self.assertEqual(r.tuner(), {"on": True, "tuning": False})   # CAT is clean again after
        self.assertIn("AC011", sim.radio.log)

    def test_slow_answers_mean_its_tuning(self):
        """13:24 Dec 26, Mercury running: the MP tuned to 1.0, CAT stayed clean but answers came back
        late (queued behind Mercury's reads in rigctld). That's a tune, not 'no sign'."""
        sim = mp()
        self.addCleanup(sim.close)
        sim.radio.tune_secs = 0                                  # AC never says tuning, PT stays 0
        real = sim.radio.handle
        slow = {"n": 0}

        def late(line):
            if line.strip() == "w AC;" and slow["n"] < 2:
                slow["n"] += 1
                time.sleep(1.3)
            return real(line)
        sim.radio.handle = late
        with tx500.TX500(sim.addr, timeout=3) as r:
            r.tuner()
            slow["n"] = 0
            res = r.tune()
        self.assertTrue(res["seen"])
        self.assertFalse(res["garbled"])

    def test_no_sign_of_a_tune(self):
        sim = mp()
        self.addCleanup(sim.close)
        sim.radio.tune_secs = 0                                  # the radio ignores the start
        t = [0.0]
        with tx500.TX500(sim.addr) as r:
            res = r.tune(sleep=lambda s: t.__setitem__(0, t[0] + 0.5), clock=lambda: t[0])
        self.assertFalse(res["seen"])

    def test_meter_put_back(self):
        sim = mp()
        self.addCleanup(sim.close)
        sim.radio.meter_sel = "3"                                # showing ALC
        with tx500.TX500(sim.addr) as r:
            r.tune()
        self.assertEqual(sim.radio.meter_sel, "3")

    def test_stuck_tuner_is_stopped(self):
        sim = mp()
        self.addCleanup(sim.close)
        sim.radio.tune_secs = 60
        t = [0.0]
        with tx500.TX500(sim.addr) as r:
            with self.assertRaises(CatError):
                r.tune(timeout=2, sleep=lambda s: t.__setitem__(0, t[0] + 0.5), clock=lambda: t[0])
            self.assertFalse(r.tuner()["tuning"])                # AC010 sent

    def test_refused_cases(self):
        sim = tx500_sim.Server()                                 # a TX-500 DISCOVERY: no AC
        self.addCleanup(sim.close)
        with tx500.TX500(sim.addr) as r:
            self.assertIsNone(r.tuner())
            with self.assertRaises(CatError):
                r.tune()
        sim2 = mp()
        self.addCleanup(sim2.close)
        sim2.radio.v["TP"] = "000"
        with tx500.TX500(sim2.addr) as r:
            with self.assertRaises(CatError):
                r.tune()                                         # TUNE power off
        sim2.radio.v.update(TP="010", PT="1")
        with tx500.TX500(sim2.addr) as r:
            with self.assertRaises(CatError):
                r.tune()                                         # already transmitting


class Ctcss(unittest.TestCase):
    def test_tone(self):
        sim = mp()
        self.addCleanup(sim.close)
        with tx500.TX500(sim.addr) as r:
            self.assertEqual(r.ctcss(), (False, 100.0))
            r.set_ctcss(True, 88.5)
            self.assertEqual(r.ctcss(), (True, 88.5))
        self.assertEqual(len(tx500.CTCSS), 42)

    def test_mp_has_no_band_keys(self):
        sim = mp()
        self.addCleanup(sim.close)
        with tx500.TX500(sim.addr) as r:
            with self.assertRaises(CatError):
                r.band(True)


class Setups(unittest.TestCase):
    def test_own_setups_and_link_dig(self):
        import radio_profile
        self.assertEqual(radio_profile.profile_id({"hamlib_model": 2050}), "tx500")
        self.assertEqual(radio_profile.profile_id({"hamlib_model": 2050, "lab599": "mp"}), "tx500mp")
        self.assertEqual(radio_profile.profile_id({"hamlib_model": 1035, "lab599": "mp"}), "ft991a")
        self.assertIsNone(radio_profile.profile_id({}))
        self.assertIn("tx500mp", radio_profile.RADIOS)
        mp = tx500.starters({"lab599": "mp"})
        self.assertEqual(mp["voice"]["state"]["MG"], "025")                # the MP's mic gain default
        self.assertEqual(mp["voice"]["state"]["PL"], "005")
        for name in ("data", "voice"):
            self.assertNotIn("RG", mp[name]["state"])                       # RF gain's scale unknown yet
        self.assertEqual(mp["data"]["state"]["MA"], "020")
        self.assertEqual(tx500.starters({"lab599": "mp", "interface": "link500"})["data"]["state"]["MA"], "090")
        self.assertEqual(tx500.starters({"interface": "link500"})["data"]["state"]["MA"], "090")
        self.assertEqual(tx500.starters({"interface": "digirig-mobile"})["data"]["state"]["MA"], "020")
        self.assertEqual(tx500.starters()["voice"]["state"]["MG"], "005")  # the TX-500's as before
        self.assertEqual(tx500.STARTERS["data"]["state"]["MA"], "020")      # not changed in place
        self.assertEqual(tx500.starter_profile("voice", {"lab599": "mp"})["state"]["MG"], "025")

    def test_swr_text(self):
        self.assertEqual(tx500.swr_text(None), ("--", None))
        self.assertEqual(tx500.swr_text(1), ("≈1.3", "good"))             # Lab599's line: 1 / 2.92 + 1
        self.assertEqual(tx500.swr_text(3), ("≈2.0", "fair"))
        self.assertEqual(tx500.swr_text(10), ("≈4.4", "bad"))
        self.assertEqual(tx500.swr_text(3, {"3": 1.2}), ("≈1.2", "good"))

    def test_data_setup_uses_the_mp_folder(self):
        import data_setup
        cfg = {"radios": {"MP": {"hamlib_model": 2050, "lab599": "mp"}, "TX": {"hamlib_model": 2050}}}
        self.assertEqual(data_setup.profile_id(cfg, "MP"), "tx500mp")
        self.assertEqual(data_setup.profile_id(cfg, "TX"), "tx500")


if __name__ == "__main__":
    unittest.main()
