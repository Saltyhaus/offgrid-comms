"""The TX-500MP in the field (Dec 27): battery, antennas, tune offers, the high-SWR
mail hold, the clock at HF start, plan frequencies into memories, CHECK rows."""
import unittest
from unittest import mock

import mp_field
import radio_check
import tx500
import tx500_sim
import tx_swr

MP = "TX-500mp"


class Stack:
    mercury_running = True
    rigctld_radio = MP


class W:
    def __init__(self, port):
        self.cfg = {"radios": {MP: {"lab599": "mp", "rigctld_port": port}}}
        self.stack = Stack()
        self.logs, self.toasts = [], []
        self.rig_display = self
        self.shown = []

    def _log(self, s):
        self.logs.append(s)

    def toast(self, s):
        self.toasts.append(s)

    def battery(self, v, sag):
        self.shown.append((v, sag))


class Antennas(unittest.TestCase):
    def test_three_named_one_on(self):
        rc = {}
        for a in ("EFHW", "Whip", "Dipole"):
            mp_field.add_antenna(rc, a)
        self.assertEqual(mp_field.antennas(rc), ["EFHW", "Whip", "Dipole"])
        self.assertEqual(mp_field.antenna(rc), "EFHW")          # the first added goes on
        self.assertIsNone(mp_field.add_antenna(rc, "whip"))     # no two the same
        rc["antenna"] = "Whip"
        mp_field.record(rc, "tune", "20", {"dots": 2, "at": 5})
        self.assertEqual(mp_field.for_antenna(rc, "Whip", "20")["tune"]["dots"], 2)
        self.assertTrue(mp_field.rename_antenna(rc, "Whip", "Buddistick"))
        self.assertEqual(mp_field.antenna(rc), "Buddistick")
        self.assertEqual(mp_field.for_antenna(rc, "Buddistick", "20")["tune"]["dots"], 2)
        self.assertFalse(mp_field.rename_antenna(rc, "EFHW", "dipole"))
        mp_field.remove_antenna(rc, "Buddistick")
        self.assertEqual(mp_field.antenna(rc), "EFHW")
        self.assertNotIn("Buddistick", rc.get("by_antenna", {}))

    def test_no_antenna_named_records_nothing(self):
        rc = {}
        mp_field.record(rc, "tx", "20", {"dots": 1})
        self.assertNotIn("by_antenna", rc)


class TuneOffer(unittest.TestCase):
    def test_reasons(self):
        rc = {"lab599": "mp"}
        mp_field.add_antenna(rc, "EFHW")
        now = 10_000_000
        self.assertIn("no tune on 40 m with the EFHW", mp_field.tune_reason(rc, "40", now))
        mp_field.record(rc, "tune", "40", {"dots": 0, "at": now - 100})
        self.assertIsNone(mp_field.tune_reason(rc, "40", now))
        mp_field.record(rc, "tx", "40", {"dots": 14, "at": now - 50})        # bad after the tune
        self.assertIn("read SWR", mp_field.tune_reason(rc, "40", now))
        mp_field.record(rc, "tune", "40", {"dots": 0, "at": now - 10})
        self.assertIsNone(mp_field.tune_reason(rc, "40", now))
        self.assertIn("lately", mp_field.tune_reason(rc, "40", now + mp_field.TUNE_FRESH_S + 1))
        mp_field.add_antenna(rc, "Whip")
        rc["antenna"] = "Whip"                                               # the other antenna: its own
        self.assertIn("with the Whip", mp_field.tune_reason(rc, "40", now))


class Memories(unittest.TestCase):
    PLANS = [{"enabled": True, "nets": [{"name": "Family 40", "freq_mhz": 7.104, "mode": "USB"},
                                        {"name": "Family 20", "freq_mhz": 14.105, "mode": "DATA"},
                                        {"name": "Again", "freq_mhz": 7.104, "mode": "USB"},
                                        {"name": "GMRS", "freq_mhz": 462.5625, "mode": "FM"},
                                        {"name": "No freq"}]},
             {"enabled": False, "nets": [{"name": "Off", "freq_mhz": 3.9}]}]

    def test_hf_nets_once_from_the_start_channel(self):
        got = mp_field.plan_channels(self.PLANS, start=90)
        self.assertEqual([(c, h, n) for c, h, _m, n in got], [(90, 7104000, "Family 40"), (91, 14105000, "Family 20")])
        self.assertEqual(got[0][2], tx500.MODE_CODE["USB"])
        self.assertEqual(got[1][2], tx500.MODE_CODE["DIG"])

    def test_stops_at_99(self):
        self.assertEqual(len(mp_field.plan_channels(self.PLANS, start=99, limit=1)), 1)

    def test_written_to_the_sim(self):
        sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(sim.close)
        with tx500.TX500(f"127.0.0.1:{sim.port}", timeout=2) as r:
            for ch, hz, code, _n in mp_field.plan_channels(self.PLANS, start=90):
                r.write_channel(ch, hz, code)
            self.assertEqual(r.read_channel(91)["freq"], 14105000)


class Battery(unittest.TestCase):
    def setUp(self):
        self.sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(self.sim.close)
        self.r = self.sim.radio
        self.w = W(self.sim.port)
        self.t, self.wall = [100.0], [1_000_000.0]
        self.x = tx_swr.Watcher(self.w, clock=lambda: self.t[0], wall=lambda: self.wall[0],
                                run=lambda fn: fn(), idle=lambda fn: fn())
        p = mock.patch("config.save_config")
        p.start()
        self.addCleanup(p.stop)

    def test_idle_read_and_clock_once(self):
        self.x.tick(False, hz=14105000)
        self.assertEqual(self.w.shown, [(12.4, False)])
        self.assertEqual(len([c for c in self.r.log if c.startswith("TM") and len(c) > 2]), 1)
        self.assertTrue(any("clock set" in s for s in self.w.logs))
        self.t[0] += 5
        self.x.tick(False, hz=14105000)                         # not again so soon
        self.assertEqual(len(self.w.shown), 1)
        self.t[0] += mp_field.IDLE_VOLTS_S
        self.x.tick(False, hz=14105000)
        self.assertEqual(len(self.w.shown), 2)
        self.assertEqual(len([c for c in self.r.log if c.startswith("TM") and len(c) > 2]), 1)

    def test_clock_can_be_left_alone(self):
        self.w.cfg["radios"][MP]["clock_auto"] = False
        self.x.tick(False, hz=14105000)
        self.assertFalse([c for c in self.r.log if c.startswith("TM")])

    def test_normal_sag_is_quiet(self):
        """Dec 27 on the real MP: 12.2 V at rest, 11.4 V keyed at ~7.5 W."""
        self.x.tick(False, hz=14105000)
        self.r.v["PT"], self.r.v["VL"] = "1", "11.4 "
        for _ in range(3):
            self.t[0] += 1.1
            self.x.tick(True, hz=14105000)
        self.assertIn((11.4, True), self.w.shown)
        self.assertFalse([t for t in self.w.toasts if "battery" in t])
        self.assertEqual(mp_field.look({}, 12.2, 11.4), "plain")
        self.assertEqual(mp_field.look({}, 11.2, 10.6), "lit-amber")
        self.assertEqual(mp_field.look({}, 11.2, 10.4), "lit-red")
        self.assertEqual(mp_field.look({}, 10.9), "lit-red")

    def test_low_at_rest_warns_once(self):
        self.r.v["VL"] = "10.9 "
        self.x.tick(False, hz=14105000)
        self.t[0] += mp_field.IDLE_VOLTS_S
        self.x.tick(False, hz=14105000)
        self.assertEqual(len([t for t in self.w.toasts if "battery low" in t]), 1)

    def test_sag_while_transmitting_warns_once(self):
        self.r.v["PT"] = "1"
        self.r.v["VL"] = "10.3 "
        for _ in range(3):
            self.t[0] += 1.1
            self.x.tick(True, hz=14105000)
        self.r.v["PT"] = "0"
        self.x.tick(False, hz=14105000)
        self.assertIn((10.3, True), self.w.shown)
        self.assertEqual(len([t for t in self.w.toasts if "sagged to 10.3" in t]), 1)
        self.assertEqual(self.w.cfg["radios"][MP]["tx_swr"]["20"]["volts"], 10.3)

    def test_band_change_and_bad_swr_hooks(self):
        bands, bad = [], []
        self.x.on_band = lambda radio, band: bands.append(band)
        self.x.on_bad = lambda radio, band, text: bad.append(band)
        self.x.tick(False, hz=14105000)
        self.x.tick(False, hz=7104000)
        self.assertEqual(bands, ["40"])                           # not on the first band seen
        self.r.v["PT"] = "1"
        self.r.swr_end = 14
        for _ in range(3):
            self.t[0] += 1.1
            self.x.tick(True, hz=7104000)
        self.r.v["PT"] = "0"
        self.x.tick(False, hz=7104000)
        self.assertEqual(bad, ["40"])
        self.assertFalse([t for t in self.w.toasts if "High SWR" in t])   # the hold says it instead

    def test_by_antenna(self):
        mp_field.add_antenna(self.w.cfg["radios"][MP], "EFHW")
        self.r.v["PT"] = "1"
        self.r.swr_end = 2
        for _ in range(2):
            self.t[0] += 1.1
            self.x.tick(True, hz=14105000)
        self.r.v["PT"] = "0"
        self.x.tick(False, hz=14105000)
        self.assertEqual(mp_field.for_antenna(self.w.cfg["radios"][MP], "EFHW", "20")["tx"]["dots"], 2)


class Dec27(unittest.TestCase):
    """From AG7JC-3's log, Dec 27."""

    def watcher(self, w, **kw):
        return tx_swr.Watcher(w, run=lambda fn: fn(), idle=lambda fn: fn(), **kw)

    def test_calling_on_bad_swr_holds_now(self):
        w = Hold.win(Hold())
        w._merc_st = {"sync": False, "busy": "arq"}          # CALLing, not connected
        w.hold_mail_swr(MP, "20", "≈9.9")
        self.assertTrue(w.stack.mail_paused)

    def test_antenna_on_offers_tune(self):
        w = Hold.win(Hold())
        w.rig_display = type("RD", (), {"dial": type("D", (), {"hz": 14105000})()})()
        mp_field.add_antenna(w.cfg["radios"][MP], "EFHW")
        mp_field.add_antenna(w.cfg["radios"][MP], "Packtenna")
        w.cfg["radios"][MP]["antenna"] = "Packtenna"
        w.antenna_changed(MP, "Packtenna")
        self.assertTrue(any("with the Packtenna" in t for t, _fn in w.toasts))

    def test_no_power_is_no_swr(self):
        sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(sim.close)
        w = W(sim.port)
        t = [100.0]
        x = tx_swr.Watcher(w, clock=lambda: t[0], run=lambda fn: fn(), idle=lambda fn: fn())
        with mock.patch("config.save_config"):
            sim.radio.v["PT"], sim.radio.v["SM0"] = "1", "0000"
            sim.radio.swr_end = 0
            for _ in range(3):
                t[0] += 1.1
                x.tick(True, hz=7100000)
            sim.radio.v["PT"] = "0"
            x.tick(False, hz=7100000)
        self.assertNotIn("40", w.cfg["radios"][MP].get("tx_swr", {}))
        self.assertTrue(any("no power read on 40 m" in s for s in w.logs))

    def test_clock_slow_answer_and_retries(self):
        sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(sim.close)
        w = W(sim.port)
        t = [100.0]

        class Broken:
            def __enter__(s):
                raise tx500.CatError("no answer")

            def __exit__(s, *a):
                return False
        x = tx_swr.Watcher(w, clock=lambda: t[0], run=lambda fn: fn(), idle=lambda fn: fn(),
                           slow_opener=lambda addr: Broken())
        for _ in range(tx_swr.CLOCK_TRIES):
            t[0] += 1
            x.tick(False, hz=14105000)
        self.assertTrue(any("couldn't set the clock" in s for s in w.logs))
        self.assertEqual(len(w.shown), tx_swr.CLOCK_TRIES)        # the battery still read each time


class HoldAfterRestart(unittest.TestCase):
    def test_hf_restart_then_bad_swr_holds_again(self):
        """Dec 27 07:41: held, HF stopped and started (mail running again), 9.9 at 1 W not held."""
        w = Hold.win(Hold())
        w.hold_mail_swr(MP, "17", "≈9.9")
        self.assertTrue(w.stack.mail_paused)
        w.stack.mail_paused = False                      # HF restarted: the connector is back
        w.hold_mail_swr(MP, "17", "≈9.9")
        self.assertTrue(w.stack.mail_paused)


class Check(unittest.TestCase):
    def test_rows(self):
        rc = {"lab599": "mp", "low_volts": 11.0}
        rows = {r["what"]: r for r in mp_field.checks(rc, {"volts": 10.8, "tune": 0, "atu": {"on": False}})}
        self.assertFalse(rows["Battery"]["ok"])
        self.assertFalse(rows["TUNE power"]["ok"])
        self.assertFalse(rows["Tuner"]["ok"])
        self.assertIn("none named", rows["Antenna"]["detail"])
        self.assertEqual(mp_field.checks({"lab599": None}, {}), [])

    def test_in_check_from_the_sim(self):
        sim = tx500_sim.Server(radio=tx500_sim.Radio(model="505"))
        self.addCleanup(sim.close)
        cfg = {"radios": {MP: {"lab599": "mp", "rigctld_port": sim.port, "device": "/nonexistent"}}}
        rows = radio_check.items(cfg, MP, rigctld_up=False, state=lambda d: None, profile="",
                                 mp_read=radio_check._mp_read)
        what = [r["what"] for r in rows]
        self.assertIn("Battery", what)
        self.assertIn("Tuner", what)


if __name__ == "__main__":
    unittest.main()


class Hold(unittest.TestCase):
    """High SWR on a transmission holds automatic mail; a tune on that band, another antenna, or
    Resume lets it go."""

    def win(self, in_session=False):
        import gtk_app

        class St:
            mail_paused = False
            connector_running = True
            mercury_running = True

            def pause_mail(s):
                s.mail_paused = True
                return True, ""

            def resume_mail(s):
                s.mail_paused = False
                return True, ""

        class Win:
            pass
        w = Win()
        for name in ("hold_mail_swr", "_swr_release", "tuned", "antenna_changed", "offer_tune"):
            setattr(w, name, getattr(gtk_app.OffGridWindow, name).__get__(w))
        w.cfg = {"radios": {MP: {"lab599": "mp"}}}
        w.stack = St()
        w._merc_st = {"sync": in_session, "busy": "arq"}
        w.logs, w.toasts, w.links = [], [], []
        w._log = w.logs.append
        w.toast_action = lambda text, label, fn, timeout=8: w.toasts.append((text, fn))
        w._set_mail_link = lambda look, text: w.links.append(text)
        w._resume_mail_now = lambda why="": (w.stack.resume_mail(), w.links.append("resumed" + why))
        return w

    def test_held_then_tune_releases(self):
        w = self.win()
        with mock.patch("mercury_status.in_session", return_value=False):
            w.hold_mail_swr(MP, "20", "≈4.6")
        self.assertTrue(w.stack.mail_paused)
        self.assertEqual(w.links, ["MAIL HELD (HIGH SWR)"])
        w.tuned(MP, "40")                         # another band: still held
        self.assertTrue(w.stack.mail_paused)
        w.tuned(MP, "20")
        self.assertFalse(w.stack.mail_paused)
        self.assertIn("resumed (tuned 20 m)", w.links)

    def test_antenna_change_and_resume_button(self):
        w = self.win()
        with mock.patch("mercury_status.in_session", return_value=False):
            w.hold_mail_swr(MP, "20", "≈4.6")
            w.antenna_changed(MP, "Dipole")
            self.assertFalse(w.stack.mail_paused)
            w.hold_mail_swr(MP, "20", "≈4.6")
            w.toasts[-1][1]()                    # Resume
            self.assertFalse(w.stack.mail_paused)

    def test_waits_for_the_link_and_can_be_off(self):
        w = self.win(in_session=True)
        with mock.patch("mercury_status.in_session", return_value=True):
            w.hold_mail_swr(MP, "20", "≈4.6")
        self.assertFalse(w.stack.mail_paused)
        self.assertEqual(w._swr_hold_pending, (MP, "20", "≈4.6"))
        w.tuned(MP, "20")                        # tuned while the link was up: nothing left to hold
        self.assertIsNone(w._swr_hold_pending)
        w = self.win()
        w.cfg["radios"][MP]["swr_hold"] = False
        with mock.patch("mercury_status.in_session", return_value=False):
            w.hold_mail_swr(MP, "20", "≈4.6")
        self.assertFalse(w.stack.mail_paused)


class OneNumber(unittest.TestCase):
    """Dec 27: '12.2 V · TX 11.4' was too much on the tablet -- one number."""

    def rd(self, idle=None, tx=None):
        import time
        import rig_display_gtk
        o = type("RD", (), {})()
        o._rc = lambda: {"lab599": "mp"}
        if idle is not None:
            o._volts_now = (idle, False, time.monotonic())
        if tx is not None:
            o._volts_tx = (tx, time.monotonic())
        return rig_display_gtk.RigDisplay.volts_text(o)

    def test_rest_only_unless_cutting_out(self):
        self.assertEqual(self.rd(12.2, 11.4), ("12.2 V", "plain"))
        self.assertEqual(self.rd(11.2, 10.3), ("TX 10.3 V", "lit-red"))
        self.assertEqual(self.rd(None, 11.4), (None, None))
        self.assertEqual(self.rd(11.1), ("11.1 V", "lit-amber"))
