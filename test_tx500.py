"""TX-500: the LAB599 commands (Lab599 CAT reference rev. 3), comm plan ->
memory channels, and DATA/VOICE setups -- all against tx500_sim's pretend
radio, never a real one."""

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import radio_profile as rp
import tx500
import tx500_sim
from radio_profile import CatError


class Encoding(unittest.TestCase):
    def test_channel_round_trip(self):
        cmd = tx500.channel_write_cmd(7, 7_107_000, "6", 1)
        self.assertEqual(len(cmd), 50)                         # 49 characters + ';'
        self.assertTrue(cmd.startswith("MW0007000071070006" + "1"))
        self.assertTrue(cmd.endswith(" " * 8 + ";"))
        answer = "MR" + cmd[2:-1]                              # the radio answers MR in the same layout
        self.assertEqual(tx500.parse_channel(answer), {"ch": 7, "freq": 7_107_000, "mode": "6", "preatt": 1})
        self.assertIsNone(tx500.parse_channel("MR0012" + "0" * 35 + " " * 8))   # empty
        self.assertEqual(tx500.channel_read_cmd(3), "MR0003;")
        with self.assertRaises(ValueError):
            tx500.channel_write_cmd(100, 7_000_000, "6")
        with self.assertRaises(ValueError):
            tx500.channel_write_cmd(1, 146_520_000, "4")      # VHF: not a TX-500 frequency

    def test_ident_volts_watts(self):
        self.assertEqual(tx500.ident("ID500"), ("TX-500 DISCOVERY", True))
        self.assertEqual(tx500.ident("ID505"), ("TX-500MP", True))
        self.assertIn("LAB599", tx500.ident("ID019")[0])
        self.assertFalse(tx500.ident("ID019")[1])
        self.assertEqual(tx500.volts("13.1 "), 13.1)          # rev. 4 / Lab599 support: 'VL13.1 ;'
        self.assertEqual(tx500.volts(" 9.8 "), 9.8)
        self.assertIsNone(tx500.volts("--.-- "))              # no reading
        self.assertIsNone(tx500.volts("--.--"))
        self.assertEqual(tx500.volts("0124"), 12.4)           # an all-digit answer still reads as tenths
        self.assertIsNone(tx500.volts("xx"))
        self.assertIsNone(tx500.volts(None))
        self.assertEqual(tx500.level_digits("power", 50), "050")
        self.assertEqual(tx500.level_digits("power", 3), "010")        # 10 % is the least
        self.assertEqual(tx500.level_digits("power", 120), "100")
        self.assertEqual(tx500.level_digits("agc", 4), "004")          # rev. 4: GT is three digits
        self.assertEqual(tx500.level_digits("sql", 255), "100")         # rev. 4: squelch 000-100
        self.assertEqual(tx500.level_digits("sql", 300), "100")
        self.assertEqual(tx500.level_digits("nb_level", 5), "040")     # NL starts at 40 (Lab599 app)
        self.assertEqual(tx500.summary({"power": 50, "agc": 10, "rf": 50, "volts": 12.4, "filter": 1}),
                         "PWR 50% · AGC 10 · RF 50 · DC 12.4 V · FIL 2")

    def test_plans_to_channels(self):
        plans = [{"name": "Family", "nets": [
            {"name": "JS8 net", "freq_mhz": 7.078, "mode": "JS8"},
            {"name": "Voice 40", "freq_mhz": 7.2335, "mode": "Voice"},
            {"name": "Voice 20", "freq_mhz": 14.285, "mode": "Voice"},
            {"name": "60 m", "freq_mhz": 5.357, "mode": "Voice"},
            {"name": "2 m", "freq_mhz": 146.52, "mode": "Voice"},
            {"name": "again", "freq_mhz": "7,078", "mode": "FT8"},
            {"name": "no freq", "freq_mhz": None, "mode": "Mercury"}]}]
        pace = [{"level": "C", "title": "JS8Call @REGIONAL", "action": {"type": "app", "target": "js8call 7.107"}},
                {"level": "P", "title": "HF mail", "action": {"type": "thread", "target": "AG7JC"}}]
        got, skipped = tx500.from_plans(plans, pace)
        self.assertEqual([(e["freq"], tx500.MODES[e["mode"]]) for e in got],
                         [(7_078_000, "DIG"), (7_233_500, "LSB"), (14_285_000, "USB"), (5_357_000, "USB"),
                          (7_107_000, "DIG")])
        self.assertEqual(len(skipped), 1)
        self.assertIn("146.520", skipped[0])
        self.assertEqual([ch for ch, _e in tx500.assign(got, 50, taken={51, 53})], [50, 52, 54, 55, 56])
        self.assertEqual(len(tx500.assign(got, 98)), 2)          # stops at 99


class WithRadio(unittest.TestCase):
    def setUp(self):
        self.sim = tx500_sim.Server()
        self.addCleanup(self.sim.close)
        self.radio = self.sim.radio

    def test_status_and_settings(self):
        with tx500.TX500(self.sim.addr) as r:
            self.assertEqual(r.identify(), ("TX-500 DISCOVERY", True))
            s = r.status()
            self.assertEqual((s["volts"], s["mode"], s["freq"], s["dig"], s["power"]), (12.4, "USB", 14_105_000, 20, 100))
            self.assertEqual((s["rf"], s["agc"], s["sql"], s["notch_type"]), (0, 10, None, 0))
            self.assertNotIn("SQ", self.radio.log)                 # squelch is never read (old firmware reset it)
            self.assertEqual(r.set_level("dig", 35), "035")
            self.assertEqual(r.set_level("power", 50), "050")
            self.assertEqual(r.set_level("agc", 3), "003")
            self.assertEqual(r.set_level("sql", 40), "040")
            self.assertEqual(self.radio.v["SQ"], "0040")            # sent as SQ0040;
            self.assertNotIn("SQ", self.radio.log)
            r.set("IS", True)                                      # IS1 plus the 4 characters as read
            self.assertEqual(self.radio.v["IS"], "10000")
            self.assertEqual(r.set_level("rf", 80), "080")
            r.set("AL", "1")
            r.set("RA", True)
            r.set("NR", True)
            r.set_filter(3)
            s = r.status()
            self.assertTrue(s["att"] and s["nr"])
            self.assertTrue(s["dif"])
            self.assertEqual((s["dig"], s["power"], s["filter"], s["agc"], s["rf"], s["notch_type"]),
                             (35, 50, 3, 3, 80, 1))
            self.assertEqual(r.set_clock(dt.datetime(2026, 11, 29, 22, 15, 7)), "22:15:07")

    def test_vfo_and_older_firmware(self):
        self.radio.v.update({"FA": "00007107000", "MD": "6", "PA": "10"})
        with tx500.TX500(self.sim.addr) as r:
            self.assertEqual(r.vfo(), {"freq": 7_107_000, "mode": "6", "preatt": 1})
        for k in ("RG", "GT", "AL"):                                 # a radio that doesn't know these
            del self.radio.v[k]
        with tx500.TX500(self.sim.addr) as r:
            s = r.status()
        self.assertEqual((s["rf"], s["agc"], s["notch_type"]), (None, None, None))
        self.assertEqual(s["dig"], 20)                                      # the rest still read

    def test_channels(self):
        with tx500.TX500(self.sim.addr) as r:
            self.assertEqual([c["ch"] for c in r.read_channels()], [0])          # the sim has channel 00
            r.write_channel(12, 7_107_000, "6")
            r.write_channel(13, 14_285_000, "2", preatt=1)
            got = {c["ch"]: c for c in r.read_channels()}
            self.assertEqual(sorted(got), [0, 12, 13])
            self.assertEqual((got[13]["freq"], got[13]["mode"], got[13]["preatt"]), (14_285_000, "2", 1))

    def test_nothing_written_while_transmitting(self):
        self.radio.v["PT"] = "1"
        with tx500.TX500(self.sim.addr) as r:
            with self.assertRaises(CatError):
                r.write_channel(12, 7_107_000, "6")
            with self.assertRaises(CatError):
                r.set("MA", 50)
        self.assertNotIn(12, self.radio.mem)
        self.assertEqual(self.radio.v["MA"], "020")

    def test_ts2000_protocol_is_named(self):
        self.radio.v["ID"] = "019"
        with tx500.TX500(self.sim.addr) as r:
            name, ok = r.identify()
        self.assertFalse(ok)
        self.assertIn("MENU 35", name)

    def test_data_voice_setups(self):
        spec = dict(rp.RADIOS["tx500"])
        with rp.Rigctld(self.sim.addr) as cat:
            voice = rp.read_radio(cat, spec, progress=False)                       # USB, MA 20
        self.assertEqual(voice["mode"], "2")
        self.radio.v.update({"MD": "6", "MA": "045", "PC": "050", "VX": "0", "GT": "002", "NT": "0"})
        with rp.Rigctld(self.sim.addr) as cat:
            data = rp.read_radio(cat, spec, progress=False)
        self.radio.v.update({"MD": "2", "MA": "020", "PC": "100", "FA": "00007200000"})   # back on 40 m voice
        with rp.Rigctld(self.sim.addr) as cat:
            cur = rp.read_radio(cat, spec, progress=False)
            changes = rp.plan(cur, data, spec, set())
            self.assertEqual(changes[0][:2], ("mode", "MD"))                     # mode first
            for c in changes:
                rp.write(cat, spec, c)
        self.assertEqual((self.radio.v["MD"], self.radio.v["MA"], self.radio.v["PC"], self.radio.v["GT"]),
                         ("6", "045", "050", "002"))
        # and back to voice: DIG -> the band's sideband (LSB on 40 m)
        with rp.Rigctld(self.sim.addr) as cat:
            cur = rp.read_radio(cat, spec, progress=False)
            for c in rp.plan(cur, voice, spec, set()):
                rp.write(cat, spec, c)
        self.assertEqual(self.radio.v["MD"], "1")
        self.assertEqual(rp.mode_name(spec, "6"), "DIG")


class Kept(unittest.TestCase):
    def test_save_and_load(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tx500.cp, "CONFIG_DIR", Path(d)):
            p = tx500.save_channels("TX-500 #1", [{"ch": 5, "freq": 7_107_000, "mode": "6", "preatt": 0}],
                                    {5: "PACE C: JS8Call"})
            self.assertEqual(p.parent, Path(d) / "tx500")
            self.assertEqual(p.name, "TX-500_1-channels.json")
            doc = tx500.load_channels("TX-500 #1")
            self.assertEqual(doc["channels"][0]["what"], "PACE C: JS8Call")
            self.assertIsNone(tx500.load_channels("other"))


if __name__ == "__main__":
    unittest.main()


class Starters(unittest.TestCase):
    """Lab599's starting DATA/VOICE: every setting is one radio_profile reads, in its CAT width, and
    putting them on (the pretend radio) switches mode and reads every value back."""

    def test_keys_and_widths(self):
        import radio_profile
        import tx500_sim
        known = {p for _q, p, _l in radio_profile.RADIOS["tx500"]["state"]}
        r = tx500_sim.Radio()
        for name in ("data", "voice"):
            prof = tx500.starter_profile(name)
            self.assertEqual(prof["menus"], {})
            for k, v in prof["state"].items():
                self.assertIn(k, known)
                self.assertEqual(len(v), len(r.v[k]), f"{name} {k}")

    def test_put_on_the_radio(self):
        import io
        import contextlib
        import tempfile
        from unittest import mock
        import radio_profile as rp
        import tx500_sim
        sim = tx500_sim.Server()
        self.addCleanup(sim.close)
        sim.radio.v.update(MD="2", FA="00007074000", NR="1")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(rp, "DATA_HOME", __import__("pathlib").Path(d)), \
                mock.patch.object(rp, "CONF_HOME", __import__("pathlib").Path(d) / "conf"):
            for n in ("data", "voice"):
                rp.save_profile("tx500", n, tx500.starter_profile(n))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rp.main(["tx500", "data", "-y", "--no-handover", "--rigctld", sim.addr])
            self.assertEqual((sim.radio.v["MD"], sim.radio.v["PC"], sim.radio.v["NR"]), ("6", "050", "0"))
            with contextlib.redirect_stdout(out):
                rp.main(["tx500", "voice", "-y", "--no-handover", "--rigctld", sim.addr])
            self.assertEqual((sim.radio.v["MD"], sim.radio.v["PR"], sim.radio.v["GT"]), ("1", "1", "003"))



class Rev4(unittest.TestCase):
    """What rev. 4 added or changed: band up/down, measured power, model names, no squelch on DATA/VOICE."""

    def test_band_keys_and_out_power(self):
        sim = tx500_sim.Server()
        self.addCleanup(sim.close)
        sim.radio.v["FA"] = "00007074000"
        with tx500.TX500(sim.addr) as r:
            self.assertEqual(r.band(True), 10_136_000)
            self.assertEqual(r.band(False), 7_074_000)
            self.assertIsNone(r.status().get("out"))
        sim.radio.v.update(PT="1", SM0="0017")
        with tx500.TX500(sim.addr) as r:
            self.assertEqual(r.status()["out"], 85)               # SM0 20 = full power
            with self.assertRaises(CatError):
                r.band(True)                                       # nothing while transmitting

    def test_models(self):
        self.assertEqual(tx500.ident("ID501"), ("TX-500PRO", True))
        self.assertEqual(tx500.ident("ID502"), ("TX-500PRO ALTAI", True))
        self.assertEqual(tx500.ident("ID505"), ("TX-500MP", True))
        self.assertNotIn("505", tx500.BAND_KEYS)

    def test_no_squelch_in_setups(self):
        import radio_profile
        self.assertNotIn("SQ0", {p for _q, p, _l in radio_profile.RADIOS["tx500"]["state"]})
        for name in tx500.STARTERS:
            self.assertFalse(any(k.startswith("SQ") for k in tx500.STARTERS[name]["state"]))
