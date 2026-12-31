"""Matching the TX-500MP's meter readings to its screen, the Radio info page's band list, and
managing the Net (Dec 26)."""
import tempfile
import time
import unittest
from unittest import mock

import net
import net_app
import radio_info_page
import tx500
import tx500_sim
import tx_swr
from test_tx_swr import W as SwrW


class Tables(unittest.TestCase):
    def test_backwards(self):
        cal = {"10": 4.6, "4": 1.8}
        self.assertIsNone(tx500.backwards(cal, 7, 3.0))
        self.assertEqual(tx500.backwards(cal, 12, 3.0), (10, 4.6))     # higher reading, lower SWR
        self.assertEqual(tx500.backwards(cal, 2, 2.0), (4, 1.8))
        self.assertIsNone(tx500.backwards(cal, 10, 5.0))               # replacing its own point

    def test_watts(self):
        self.assertEqual(tx500.watts_estimate(15), 7.5)                # Lab599's scale with none matched
        self.assertEqual(tx500.watts_estimate(15, {"15": 10.0}), 10.0)
        self.assertEqual(tx500.watts_estimate(6, {"12": 8.0}), 4.0)    # from 0
        self.assertIsNone(tx500.watts_estimate(None))

    def test_save(self):
        import cal_gtk
        cfg = {"radios": {"MP": {}}}
        with mock.patch("config.save_config"):
            txt = cal_gtk.save(cfg, "MP", dots=10, swr=4.6, raw=5, watts=2.5)
        self.assertEqual(cfg["radios"]["MP"]["swr_cal"], {"10": 4.6})
        self.assertEqual(cfg["radios"]["MP"]["pwr_cal"], {"5": 2.5})
        self.assertIn("10/30 = SWR 4.6", txt)
        self.assertEqual(cal_gtk.parse("4,6", 1, 10), 4.6)
        self.assertIsNone(cal_gtk.parse("0.5", 1, 10))


class AsksOnlyForNew(unittest.TestCase):
    def setUp(self):
        self.sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(self.sim.close)
        self.w = SwrW(self.sim.port)
        self.t = [100.0]
        self.asked = []
        self.x = tx_swr.Watcher(self.w, clock=lambda: self.t[0], run=lambda fn: fn(), idle=lambda fn: fn())
        self.x.on_new = lambda *a: self.asked.append(a)
        p = mock.patch("config.save_config")
        p.start()
        self.addCleanup(p.stop)

    def burst(self, dots_seq):
        r = self.sim.radio
        r.v["PT"] = "1"
        for d in dots_seq:
            r.swr_end = d
            self.t[0] += 1.1
            self.x.tick(True, hz=14105000)
        r.v["PT"] = "0"
        self.x.tick(False, hz=14105000)

    def test_steady_new_reading_asks_once(self):
        self.burst([10, 10, 10])
        self.assertEqual(len(self.asked), 1)
        radio, band, dots, raw = self.asked[0]
        self.assertEqual((radio, band, dots), ("TX-500mp", "20", 10))
        self.burst([10, 10])
        self.assertEqual(len(self.asked), 1)                            # not again

    def test_not_for_a_blip_or_zero_or_one_already_matched(self):
        self.burst([3, 9, 4])                                           # never the same twice
        self.burst([0, 0, 0])
        self.w.cfg["radios"]["TX-500mp"]["swr_cal"] = {"7": 3.0}
        self.burst([7, 7])
        self.assertEqual(self.asked, [])


class BandList(unittest.TestCase):
    def test_order_and_text(self):
        rc = {"tune_log": {"20": {"dots": None, "hz": 14105000, "at": 1}},
              "tx_swr": {"40": {"dots": 10, "hz": 7104000, "at": 2, "watts": 2.5},
                         "20": {"dots": 0, "hz": 14105000, "at": 3}},
              "swr_cal": {"10": 4.6}}
        b = radio_info_page.bands(rc)
        self.assertEqual([x[0] for x in b], ["40", "20"])
        t = radio_info_page.band_text(rc, *b[0][1:])
        self.assertIn("worst SWR ≈4.6 (10/30)", t)
        self.assertIn("2.5 W", t)
        self.assertIn("SWR on the radio's screen", radio_info_page.band_text(rc, *b[1][1:]))


class NetKeeping(unittest.TestCase):
    def store(self, keep="week"):
        return net.Store(tempfile.mkdtemp(), keep=keep)

    def test_delete_clear_forget(self):
        st = self.store()
        a = st.add_line("in", "N1CALL", "one")
        st.add_line("in", "N1CALL", "two")
        st.delete_line(a)
        self.assertEqual([x["text"] for x in st.lines], ["two"])
        st.forget("n1call")
        self.assertEqual(st.heard, {})
        st.clear_lines()
        self.assertEqual((st.lines, st.unread), ([], 0))

    def test_keep_for(self):
        now = time.time()
        st = self.store("day")
        st.add_line("in", "N1CALL", "old", now=now - 2 * 86400)
        st.add_line("in", "N1CALL", "new", now=now)
        st.trim(now)
        self.assertEqual([x["text"] for x in st.lines], ["new"])
        st = self.store("forever")
        st.add_line("in", "N1CALL", "old", now=now - 400 * 86400)
        st.trim(now)
        self.assertEqual(len(st.lines), 1)

    def test_export(self):
        st = self.store()
        st.add_line("in", "N7CALL", "anyone on?", now=1767000000)
        st.add_line("out", "AG7JC-3", "QRV", now=1767000060)
        txt = st.export_text("The Net")
        self.assertIn("N7CALL: anyone on?", txt)
        self.assertIn("AG7JC-3 (sent): QRV", txt)

    def test_ignore(self):
        class Wn:
            cfg = {"net": {}}
            logs = []
            def _log(self, s): self.logs.append(s)
        w = Wn()
        w.net_store = self.store()
        w.net_store.add_line("in", "SPAM1", "buy now")
        with mock.patch("config.save_config"):
            net_app.ignore(w, "spam1")
        self.assertEqual(w.net_store.lines, [])
        net_app.event(w, "line", ("SPAM1", "again"))
        net_app.event(w, "station", {"kind": "beacon", "call": "SPAM1"})
        self.assertEqual((w.net_store.lines, w.net_store.heard), ([], {}))
        with mock.patch("config.save_config"):
            net_app.ignore(w, "SPAM1", on=False)
        net_app.event(w, "line", ("SPAM1", "back"))
        self.assertEqual(len(w.net_store.lines), 1)


if __name__ == "__main__":
    unittest.main()


class Dec27(unittest.TestCase):
    def test_estimate_from_one_point(self):
        """AG7JC-3's one match, 10 = 4.6: below it from 1.0, above it Lab599's slope, never past 9.9
        (was 0.46 for 1 dot, 12.2 for 26)."""
        c = {"10": 4.6}
        self.assertEqual(tx500.swr_estimate(0, c), 1.0)
        self.assertEqual(tx500.swr_estimate(1, c), 1.4)
        self.assertEqual(tx500.swr_estimate(10, c), 4.6)
        self.assertEqual(tx500.swr_estimate(26, c), 9.9)

    def test_tune_ends_on_its_match(self):
        """05:48 Dec 27: the tune ended at 1.0 but was logged as 26 dots, a read while it searched."""
        sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(sim.close)
        sim.radio.tune_secs = 3
        sim.radio.swr_start, sim.radio.swr_end = 26, 0
        with tx500.TX500(sim.addr) as r:
            res = r.tune()
        self.assertEqual(res["swr"], 0)
