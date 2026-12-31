"""SWR while Mercury transmits on a TX-500MP (Dec 26: AG7JC-3's MP read RM1 10 on a 4.6:1
antenna during a data burst, 0 when tuned)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tx500_sim
import tx_swr


class Stack:
    mercury_running = True
    rigctld_radio = "TX-500mp"


class W:
    def __init__(self, port):
        self.cfg = {"radios": {"TX-500mp": {"lab599": "mp", "rigctld_port": port}}}
        self.stack = Stack()
        self.logs, self.toasts = [], []

    def _log(self, s):
        self.logs.append(s)

    def toast(self, s):
        self.toasts.append(s)


class Watch(unittest.TestCase):
    def setUp(self):
        self.sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(self.sim.close)
        self.r = self.sim.radio
        self.r.meter_sel = "0"                       # showing power, as the radio often is
        self.r.v["SM0"] = "0016"                     # ~8 W out (with none, a 0-dot reading isn't kept)
        self.w = W(self.sim.port)
        self.t = [100.0]
        self.wall = [1_000_000.0]
        self.x = tx_swr.Watcher(self.w, clock=lambda: self.t[0], wall=lambda: self.wall[0], run=lambda fn: fn(), idle=lambda fn: fn())
        p = mock.patch("config.save_config")
        p.start()
        self.addCleanup(p.stop)

    def burst(self, dots, reads=3, hz=14105000):
        self.r.v["PT"] = "1"
        self.r.swr_end = dots
        for _ in range(reads):
            self.t[0] += 1.1
            self.x.tick(True, hz=hz)
        self.r.v["PT"] = "0"
        self.x.tick(False, hz=hz)

    def test_tuned_antenna(self):
        self.burst(0)
        rec = self.w.cfg["radios"]["TX-500mp"]["tx_swr"]["20"]
        self.assertEqual(rec["dots"], 0)
        self.assertEqual(rec["hz"], 14105000)
        self.assertEqual(self.r.meter_sel, "1")       # switched to SWR to read it
        self.assertEqual(self.w.toasts, [])

    def test_bad_antenna_says_so_once(self):
        self.burst(14)
        self.assertEqual(self.w.cfg["radios"]["TX-500mp"]["tx_swr"]["20"]["dots"], 14)
        self.assertEqual(len(self.w.toasts), 1)
        self.assertIn("High SWR on 20 m", self.w.toasts[0])
        self.burst(14)
        self.assertEqual(len(self.w.toasts), 1)       # not again within half an hour
        self.wall[0] += 2000
        self.burst(14)
        self.assertEqual(len(self.w.toasts), 2)

    def test_worst_of_the_burst(self):
        self.r.v["PT"] = "1"
        for d in (3, 9, 4):
            self.r.swr_end = d
            self.t[0] += 1.1
            self.x.tick(True, hz=7104000)
        self.x.tick(False, hz=7104000)
        self.assertEqual(self.w.cfg["radios"]["TX-500mp"]["tx_swr"]["40"]["dots"], 9)

    def test_not_faster_than_once_a_second(self):
        self.r.v["PT"] = "1"
        n0 = len(self.r.log)
        for _ in range(5):
            self.t[0] += 0.3
            self.x.tick(True, hz=7104000)
        reads = [c for c in self.r.log[n0:] if c == "SM0"]  # one power reading per read
        self.assertEqual(len(reads), 3)                     # 1.5 s of ticks, a read every 0.5 s at most

    def test_nothing_when_not_transmitting_or_not_an_mp(self):
        self.x.tick(False, hz=7104000)
        self.assertFalse([c for c in self.r.log if c.startswith(("RM", "SM"))])   # idle: battery and clock only
        self.r.log.clear()
        self.w.cfg["radios"]["TX-500mp"]["lab599"] = None
        self.r.v["PT"] = "1"
        self.x.tick(True, hz=7104000)
        self.assertEqual(self.r.log, [])

    def test_can_be_turned_off(self):
        self.w.cfg["radios"]["TX-500mp"]["swr_on_tx"] = False
        self.r.v["PT"] = "1"
        self.x.tick(True, hz=7104000)
        self.assertEqual(self.r.log, [])

    def test_meter_put_back_when_hf_stops(self):
        self.burst(0)
        self.assertEqual(self.r.meter_sel, "1")
        self.w.stack.mercury_running = False
        self.x.tick(False)
        self.assertEqual(self.r.meter_sel, "0")


if __name__ == "__main__":
    unittest.main()


class PeakNotLast(unittest.TestCase):
    def test_burst_keeps_its_peak_power(self):
        """Dec 26: a data signal's power swings read to read (15, 16, 5, 6 in one burst)."""
        sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(sim.close)
        w = W(sim.port)
        t = [100.0]
        x = tx_swr.Watcher(w, clock=lambda: t[0], run=lambda fn: fn(), idle=lambda fn: fn())
        with mock.patch("config.save_config"):
            sim.radio.v["PT"] = "1"
            for sm in ("0015", "0016", "0005", "0006"):
                sim.radio.v["SM0"] = sm
                t[0] += 0.6
                x.tick(True, hz=14105000)
            sim.radio.v["PT"] = "0"
            x.tick(False, hz=14105000)
        self.assertEqual(w.cfg["radios"]["TX-500mp"]["tx_swr"]["20"]["watts"], 8.0)   # 16 -> 8 W
