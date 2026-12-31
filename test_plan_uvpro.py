"""Dec 17: plan nets on the UV-PRO -- repeater fields on a net, a plan as a channel group, net TUNE
switching the UV-PRO off APRS / MESH and back."""

import threading
import time
import unittest
from unittest import mock

import benshi
import comm_plans as cp
import uvpro_channels as uc
from test_uvpro_radio import SETTINGS_NODUAL, g
from test_uvpro_tags import FakeGroups

PLAN = {"name": "Club nets", "nets": [
    {"name": "Thursday Net", "freq_mhz": "146.94", "mode": "Voice", "tx_offset": "-0.6", "tone_tx": "100"},
    {"name": "ARES UHF", "freq_mhz": 449.44, "mode": "Voice", "tx_offset": "-5", "tone_tx": "D023",
     "tone_rx": "D023", "narrow": True},
    {"name": "Simplex", "freq_mhz": 146.52, "mode": "Voice"},
    {"name": "Family GMRS", "freq_mhz": 462.675, "mode": "Voice", "band_side": "other", "tx_offset": "+5",
     "tone_tx": "141.3"},
    {"name": "DMR Talkgroup", "freq_mhz": 446.5, "mode": "DMR"},
    {"name": "HF JS8", "freq_mhz": 7.078, "mode": "JS8"},
    {"name": "Simplex again", "freq_mhz": 146.52, "mode": "Voice"}]}


class NetFields(unittest.TestCase):
    def test_validate_keeps_repeater_details(self):
        p = cp.validate(PLAN)
        n = {x["name"]: x for x in p["nets"]}
        self.assertEqual(n["Thursday Net"]["tx_mhz"], 146.34)
        self.assertEqual(n["Thursday Net"]["tone_tx"], "100.0")
        self.assertEqual(n["ARES UHF"]["tone_rx"], "D023")
        self.assertTrue(n["ARES UHF"]["narrow"])
        self.assertNotIn("tx_mhz", n["Simplex"])
        self.assertEqual(n["Family GMRS"]["band_side"], "other")
        self.assertEqual(cp.offset_text(n["Thursday Net"]), "-0.600")
        self.assertEqual(cp.offset_text(n["Simplex"]), "")
        again = cp.validate(p)                                   # saved and loaded: the same
        self.assertEqual(again["nets"], p["nets"])

    def test_bad_values(self):
        with self.assertRaises(ValueError):
            cp.validate({"name": "x", "nets": [{"name": "a", "freq_mhz": 146.94, "tone_tx": "70.0"}]})
        with self.assertRaises(ValueError):
            cp.validate({"name": "x", "nets": [{"name": "a", "tx_offset": "-0.6"}]})     # offset, no frequency
        p = cp.validate({"name": "x", "nets": [{"name": "a", "freq_mhz": 146.94, "tx_offset": "146.34"}]})
        self.assertEqual(p["nets"][0]["tx_mhz"], 146.34)                                   # a TX frequency
        self.assertIn("DMR", cp.MODES)

    def test_plan_to_channels(self):
        p = cp.validate(PLAN)
        chans, skipped, _notes = cp.uv_plan(p)
        names = [n for n, _c in chans]
        self.assertEqual(names, ["Thursday Net", "ARES UHF", "Simplex", "Family GMRS"])
        c = dict(chans)
        self.assertEqual((c["Thursday Net"]["rx_hz"], c["Thursday Net"]["tx_hz"]), (146_940_000, 146_340_000))
        self.assertEqual(c["Thursday Net"]["tx_tone"], 10000)
        self.assertFalse(c["Thursday Net"]["rx_only"])
        self.assertFalse(c["ARES UHF"]["wide"])
        self.assertEqual(c["ARES UHF"]["tx_tone"], 23)
        self.assertTrue(c["Family GMRS"]["rx_only"])                       # not a ham service
        why = dict(skipped)
        self.assertIn("DMR", why["DMR Talkgroup"])
        self.assertIn("outside", why["HF JS8"])
        self.assertIn("same channel", why["Simplex again"])
        self.assertEqual(c["Thursday Net"]["name"], "Thursday N")          # 10 letters on the radio

    def test_plain_names_and_sig(self):
        p = cp.validate(PLAN)
        chans, _s, _n = cp.uv_plan(p, plain=True)
        self.assertEqual([c["name"] for _n, c in chans], ["NET 1", "NET 2", "NET 3", "NET 4"])
        sig = cp.uv_sig(chans)
        p["nets"][0]["tone_tx"] = "103.5"
        self.assertNotEqual(cp.uv_sig(cp.uv_plan(p, plain=True)[0]), sig)


class PlanLinks(unittest.TestCase):
    def test_link_slot_and_drop(self):
        cfg = {}
        uc.set_plan_link(cfg, "Club nets", 3, "abc", {"Thursday Net": [0, 146_940_000]})
        self.assertEqual(uc.plan_slot(cfg, "Club nets", "Thursday Net", {"rx_hz": 146_940_000}), (3, 0))
        self.assertIsNone(uc.plan_slot(cfg, "Club nets", "Thursday Net", {"rx_hz": 146_520_000}))
        self.assertIsNone(uc.plan_slot(cfg, "Other", "Thursday Net"))
        uc.set_plan_link(cfg, "Other plan", 3, "x", {})                    # one plan per group
        self.assertNotIn("Club nets", uc.plan_links(cfg))
        uc.set_plan_link(cfg, "Club nets", 4, "abc", {"Thursday Net": [0, 146_940_000]})
        chans = [None] * 30
        chans[0] = {"rx_hz": 146_940_000}
        self.assertEqual(uc.check_plan_links(cfg, 4, chans), [])
        chans[0] = {"rx_hz": 147_000_000}
        self.assertEqual(uc.check_plan_links(cfg, 4, chans), ["Club nets"])


class FakeVfo(FakeGroups):
    """FakeGroups with a VFO (252) that takes writes."""

    def __init__(self, **k):
        super().__init__(**k)
        self.vfo = uc.encode(uc.check({"name": "", "rx_hz": 144_390_000, "power": "H", "wide": True})[0], 252)
        self.rf_writes = []
        orig = self.send

        def send(frame):
            _grp, c, _r, body = benshi.parse(frame)
            if c == benshi.READ_RF_CH and body[0] == 252:
                threading.Timer(0.01, self.up.feed, args=(g(c, b"\x00" + self.vfo),)).start()
                return
            if c == benshi.WRITE_RF_CH:
                rec = bytearray(body)
                rec[13] |= 0x04
                if body[0] == 252:
                    self.vfo = bytes(rec)
                self.rf_writes.append(body[0])
                threading.Timer(0.01, self.up.feed, args=(g(c, bytes([0, body[0]])),)).start()
                return
            orig(frame)
        self.up._send = send


class TuneNet(unittest.TestCase):
    def test_vfo_gets_the_repeater(self):
        f = FakeVfo(group=0)
        f.settings = benshi.with_channel(SETTINGS_NODUAL, 5)                # sitting on a memory
        got = f.up.tune_net(146_940_000, 146_340_000, 10000, 0, True)
        self.assertEqual((got["rx_hz"], got["tx_hz"]), (146_940_000, 146_340_000))
        self.assertEqual(benshi.decode_settings(b"\x00" + f.settings)["channel_a"], 252)   # onto the VFO
        v = uc.decode(f.vfo)
        self.assertEqual((v["tx_tone"], v["power"], v["rx_only"]), (10000, "H", False))   # power kept
        self.assertEqual(f.rf_writes, [252])                                   # never a memory

    def test_receive_only_and_already_there(self):
        f = FakeVfo(group=0)
        f.settings = benshi.with_channel(SETTINGS_NODUAL, 252)
        f.up.tune_net(462_675_000, 467_675_000, 14130, 0, True, rx_only=True)
        self.assertTrue(uc.decode(f.vfo)["rx_only"])
        n = len(f.rf_writes)
        f.up.tune_net(462_675_000, 467_675_000, 14130, 0, True, rx_only=True)
        self.assertEqual(len(f.rf_writes), n)                                  # same: nothing written


class Switch(unittest.TestCase):
    """page_plan's net TUNE on a UV-PRO that's on APRS: ask, stop APRS, tune, Back to APRS."""

    def make(self, vhf="aprs"):
        import page_plan

        class W:
            pass
        w = W()
        w.cfg = {"tncs": {"UV-PRO": {"preset": "uvpro-bt", "mac": "38:d2:00:01:d9:d5"}}, "radios": {}}
        w._radio = None
        w._state = vhf
        w._vhf_state = lambda: w._state
        w.anytone = W()
        w.anytone.p, w.anytone.name = {"preset": "uvpro-bt"}, "UV-PRO"
        w.vhf_target_freq = lambda: 144.39
        w.asked, w.calls, w.logs = [], [], []
        w.ask = lambda title, body, cb, resp, default=None, **k: w.asked.append((title, body, cb, resp))
        w._vhf_clicked = lambda t: w.calls.append(("vhf", t))
        w._uv_tune = lambda nw: w.calls.append(("tune", nw["net"]["name"]))
        w._log = w.logs.append
        w._update_vhf = lambda: None
        for n in ("_uvpro_tnc", "_uvpro_on_vhf", "_uv_switch_ask", "_uv_switch", "uv_net_back", "_uv_net_tick",
                  "_uv_can_keep", "_uv_keep_link", "uv_net_letgo"):
            setattr(w, n, getattr(page_plan.PlanMixin, n).__get__(w))
        w._net_label = page_plan.PlanMixin._net_label
        return w

    def nw(self, end_in=3600):
        from datetime import datetime, timedelta, timezone
        net = cp.validate(PLAN)["nets"][0]
        return {"net": net, "plan": {"name": "Club nets"}, "end": datetime.now(timezone.utc) + timedelta(seconds=end_in)}

    def test_ask_then_stop_aprs_then_tune(self):
        w = self.make("aprs")
        self.assertEqual(w._uvpro_tnc(), ("UV-PRO", "38:D2:00:01:D9:D5"))
        w._uv_switch_ask(self.nw())
        title, body, cb, resp = w.asked[0]
        self.assertEqual(title, "UV-PRO is on APRS")
        self.assertIn("UV-PRO is on APRS (144.390). Switch it to Thursday Net (146.940 -0.600 100.0)?", body)
        self.assertEqual([r[1] for r in resp], ["Cancel", "Switch to net"])
        cb("switch")
        self.assertEqual(w.calls, [("vhf", "off")])                  # APRS stops first...
        w._uv_after_off()                                             # ...then (VHF off) the radio tunes
        self.assertEqual(w.calls[-1], ("tune", "Thursday Net"))
        self.assertEqual(w._uv_net["back"], "aprs")
        w.uv_net_back()
        self.assertEqual(w.calls[-1], ("vhf", "aprs"))               # Back to APRS
        self.assertIsNone(w._uv_net)
        self.assertTrue(w._uv_restore)

    def test_tune_again_keeps_back_and_hold(self):
        """Dec 17: the first try didn't reach the radio; TUNE again (VHF already off) lost 'back'."""
        w = self.make("aprs")
        w._uv_switch(self.nw(), "aprs")
        self.assertTrue(w._uv_keep_hold)                  # dual watch stays off while it's on the net
        w._state = "off"
        w.calls.clear()
        w._uv_switch(self.nw(), w._uvpro_on_vhf())        # again: the radio's free now
        self.assertEqual(w.calls, [("tune", "Thursday Net")])
        self.assertEqual(w._uv_net["back"], "aprs")       # Back to APRS still offered

    def test_mesh_says_mesh_and_free_radio_just_tunes(self):
        w = self.make("mesh")
        w._uv_switch(self.nw(), w._uvpro_on_vhf())
        self.assertEqual(w._uv_net["back"], "mesh")
        w2 = self.make("off")
        w2._uv_switch(self.nw(), w2._uvpro_on_vhf())
        self.assertEqual(w2.calls, [("tune", "Thursday Net")])       # free: no APRS to stop
        self.assertIsNone(w2._uv_net["back"])

    def test_net_over_asks_once(self):
        w = self.make("aprs")
        w._uv_switch(self.nw(end_in=-1), "aprs")
        w._uv_net_tick()
        w._uv_net_tick()
        self.assertEqual(len(w.asked), 1)
        title, body, cb, resp = w.asked[0]
        self.assertEqual(title, "Thursday Net is over")
        self.assertEqual(resp[-1][1], "Back to APRS")
        cb("back")
        self.assertEqual(w.calls[-1], ("vhf", "aprs"))


class WhichRadio(unittest.TestCase):
    """Dec 17 on the MSI: a 2 m net offered the TX-500, FT-991A and TX-500mp and cut the UV-PRO off
    (Hamlib's Lab599 ranges said 2 m; the list stopped at three)."""

    def test_uvpro_first_lab599_never(self):
        import page_plan
        import rig_display_gtk
        import rig_state

        class W:
            pass
        w = W()
        w.cfg = {"tncs": {"UV-PRO": {"preset": "uvpro-bt", "mac": "38:D2:00:01:D9:D5"}},
                 "radios": {"TX-500": {"hamlib_model": 2050}, "FT-991A": {"hamlib_model": 1035},
                            "TX-500mp": {"hamlib_model": 2050, "lab599": "mp"}}}
        w._radio = "TX-500mp"
        w._vhf_state = lambda: "off"
        w.anytone = None
        for n in ("_radio_for", "_uvpro_tnc", "_uvpro_on_vhf", "_net_go"):
            setattr(w, n, getattr(page_plan.PlanMixin, n).__get__(w))
        everything = rig_state.parse_caps("Model name:\tX\nTX ranges #1 for X:\n\t100000 Hz - 470000000 Hz\n\t\tFM\n"
                                          "RX ranges #1 for X:\n\t100000 Hz - 470000000 Hz\n\t\tFM\n"
                                          "Get level: STRENGTH(0..0/0)\n")
        saved = dict(rig_display_gtk._caps_cache)
        self.addCleanup(lambda: (rig_display_gtk._caps_cache.clear(), rig_display_gtk._caps_cache.update(saved)))
        rig_display_gtk._caps_cache.update({2050: everything, 1035: everything})   # Hamlib claiming 2 m
        cur, ok, others = w._radio_for(144_750_000)
        self.assertFalse(ok)                                       # the TX-500mp: no
        self.assertEqual(others, ["FT-991A"])                      # the TX-500: no either
        got = []
        w._net_pick = lambda nw, hz, band, picks, cur: got.append(picks)
        w._net_go({"net": {"name": "Test 2m simplex", "freq_mhz": 144.75, "mode": "Voice"},
                   "plan": {"name": "Test 24h"}})
        self.assertEqual(got[0], [("uvpro", "UV-PRO"), ("cat", "FT-991A")])
        self.assertTrue(w._radio_for(7_074_000)[1])                # HF: the TX-500mp, of course


class BriefConnection(unittest.TestCase):
    """Dec 17: with_radio's commands never reached the radio (sent to a placeholder), so every net
    TUNE with VHF off ended 'the radio didn't answer'. And right after APRS let go the radio
    refused (111) or Bluetooth said host down (112): it tries again."""

    def test_commands_reach_the_radio(self):
        from test_uvpro_channels import FakeRadio
        r = FakeRadio()
        r.group = 4
        got = benshi.with_radio("38:D2:00:01:D9:D5", lambda up: up.status(), connect=lambda mac: r.a)
        self.assertEqual(got["group"], 4)

    def test_tries_again_after_refused(self):
        import errno
        from unittest import mock
        from test_uvpro_channels import FakeRadio
        r = FakeRadio()
        tries = []

        def connect(mac):
            tries.append(mac)
            if len(tries) < 3:
                raise OSError(errno.ECONNREFUSED if len(tries) == 1 else errno.EHOSTDOWN, "no")
            return r.a
        with mock.patch("time.sleep"):
            st = benshi.with_radio("X", lambda up: up.status(), connect=connect)
        self.assertEqual(len(tries), 3)
        self.assertIsNotNone(st)

    def test_gives_up_with_the_reason(self):
        import errno
        from unittest import mock

        def connect(mac):
            raise OSError(errno.ECONNREFUSED, "Connection refused")
        with mock.patch("time.sleep"), self.assertRaises(OSError):
            benshi.with_radio("X", lambda up: None, connect=connect)


class HandOff(unittest.TestCase):
    """Dec 17, his idea: keep the link, hand the radio to the net. The bridge holds APRS's /
    Reticulum's KISS frames; the radio's tuned over the same link; Back lifts the hold."""

    def test_hold_drops_whole_frames(self):
        import tnc_rfcomm as tr
        g = tr.Gate()
        h = tr.TxHold(g)
        F = tr.FEND
        frame = bytes([F, 0, 1, 2, 3, F])
        self.assertEqual(h.feed(frame), frame)                    # not held: as is
        h.on = True
        self.assertEqual(h.feed(frame + frame), b"")              # held: whole frames gone
        h.on = False
        self.assertEqual(h.feed(frame), frame)                    # released at a frame's end: as is

    def test_frame_on_its_way_is_finished_and_dropping_ends_at_a_frame_end(self):
        import tnc_rfcomm as tr
        g = tr.Gate()
        h = tr.TxHold(g)
        F = tr.FEND
        self.assertEqual(h.feed(bytes([F, 0, 1])), bytes([F, 0, 1]))     # a frame half sent...
        h.on = True
        self.assertEqual(h.feed(bytes([2, F, F, 0, 9])), bytes([2, F]))  # ...is finished; the next dropped
        h.on = False
        self.assertEqual(h.feed(bytes([9, F])), b"")                     # the dropped one runs out...
        self.assertEqual(h.feed(bytes([F, 0, 7, F])), bytes([F, 0, 7, F]))   # ...then through again
        self.assertTrue(g.between())

    def test_switch_keeps_the_link(self):
        w = Switch.make(Switch(), "aprs")
        held = []

        class Ctl:
            def hold_tx(self, on):
                held.append(on)
        w._uvpro_ctl, w.uvpro = Ctl(), object()
        w._uv_tune = lambda nw, up=None: w.calls.append(("tune", nw["net"]["name"], up is w.uvpro))
        w._uv_switch(Switch.nw(Switch()), "aprs")
        self.assertEqual(held, [True])
        self.assertTrue(w._aprs_paused)
        self.assertEqual(w.calls, [("tune", "Thursday Net", True)])     # over the same link
        self.assertNotIn(("vhf", "off"), w.calls)                        # VHF never went off
        self.assertTrue(w._uv_net["held"])

    def test_lcd_while_held(self):
        import vhf_state
        s = {"state": "aprs", "tnc": "UV-PRO", "now": time.time(), "log": [], "linked": True, "freq_mhz": 144.39,
             "uv_net": {"name": "Test 2m simplex", "freq": 144.75, "back": "aprs", "held": True}}
        m = vhf_state.model(s)
        self.assertEqual(m["reminder"]["action"], "back_aprs")
        self.assertEqual(m["freq_hz"], 144_750_000)
        labels = {t["label"]: t["look"] for t in m["tags"]}
        self.assertEqual(labels["APRS PAUSED"], "lit-amber")
        self.assertEqual(labels["UV-PRO LINK"], "lit-green")
        self.assertEqual(m["beacon"]["label"], "BEACON PAUSED")


class Screen(unittest.TestCase):
    def test_lcd_back_button(self):
        import vhf_state
        s = {"state": "off", "tnc": "UV-PRO", "now": time.time(), "log": [],
             "uv_net": {"name": "Thursday Net", "freq": 146.94, "back": "mesh"}}
        m = vhf_state.model(s)
        self.assertEqual(m["reminder"]["text"], "UV-PRO ON THURSDAY NET 146.940")
        self.assertEqual(m["reminder"]["action"], "back_mesh")
        s["uv_net"]["back"] = None
        self.assertIsNone(vhf_state.model(s)["reminder"]["action"])
        s["uv_net"].update(back="aprs", failed=True)
        m = vhf_state.model(s)
        self.assertEqual(m["reminder"]["text"], "UV-PRO NOT ON THURSDAY NET · TUNE AGAIN")
        self.assertEqual(m["reminder"]["action"], "back_aprs")

    def test_link_light(self):
        import vhf_state
        base = {"state": "aprs", "tnc": "UV-PRO", "now": time.time(), "log": []}
        tag = lambda **k: next(t for t in vhf_state.model(dict(base, **k))["tags"] if t["label"].startswith("UV-PRO"))  # noqa: E731
        self.assertEqual(tag(linked=True), {"label": "UV-PRO LINK", "look": "lit-green"})
        self.assertEqual(tag(linking=True), {"label": "UV-PRO LINKING", "look": "lit-amber"})
        self.assertEqual(tag(state="off"), {"label": "UV-PRO", "look": "dim"})


if __name__ == "__main__":
    unittest.main()


class ConnectAfterQuickTune(unittest.TestCase):
    """Dec 17: TUNE with VHF off, then APRS: 'Connection reset by peer' -- the radio still letting go."""

    def make(self, answers, brief_ago=None):
        import queue
        import page_vhf
        w = mock.Mock()
        w.BRIEF_LETGO_S, w.BT_BUSY = page_vhf.VhfMixin.BRIEF_LETGO_S, page_vhf.VhfMixin.BT_BUSY
        w.event_q = queue.Queue()
        w._uv_brief_at = None if brief_ago is None else 100.0 - brief_ago
        t = mock.Mock(kind="rfcomm")
        t.name = "UV-PRO"
        t.connect.side_effect = answers
        slept = []
        ok = page_vhf.VhfMixin._vhf_connect(w, t, sleep=slept.append, clock=lambda: 100.0)
        return ok, slept, t

    def test_waits_for_the_radio_after_a_quick_tune(self):
        ok, slept, _t = self.make([(True, "connected")], brief_ago=3)
        self.assertEqual(ok, (True, "connected"))
        self.assertEqual(slept, [9])

    def test_turned_away_tries_again(self):
        bad = (False, "38:D2:00:01:D9:D5 channel 4: Connection reset by peer -- is the TNC on and in range?")
        ok, slept, t = self.make([bad, (True, "connected")])
        self.assertTrue(ok[0])
        self.assertEqual(slept, [4])

    def test_gives_up_after_four(self):
        bad = (False, "Connection refused -- is the TNC on and in range?")
        ok, slept, t = self.make([bad, bad, bad, bad])
        self.assertFalse(ok[0])
        self.assertEqual((slept, t.connect.call_count), ([4, 8, 8], 4))

    def test_other_failures_not_retried(self):
        ok, slept, t = self.make([(False, "Bluetooth is off")])
        self.assertEqual((slept, t.connect.call_count), ([], 1))


class EditorOnVhfsLink(unittest.TestCase):
    """Dec 17: the channel editor with VHF on: sending held, VHF's link used, all put back on close."""

    def win(self, on_net=False):
        held, log = [], []

        class Ctl:
            def hold_tx(self, on):
                held.append(on)
        w = mock.Mock()
        w._vhf_state = lambda: "aprs"
        w._uvpro_ctl, w.uvpro = Ctl(), object()
        w._uv_net = {"held": True} if on_net else None
        w._log = log.append
        w._aprs_paused = False
        return w, held, log

    def editor(self, w):
        import uvpro_gtk
        ed = uvpro_gtk.ChannelsWindow.__new__(uvpro_gtk.ChannelsWindow)
        ed.w, ed.sess, ed.busy, ed._shared = w, None, False, None
        ed.paused = mock.Mock()
        ed._say = lambda t: None
        ed._lcd = lambda: None
        ed._log = w._log
        ed.jobs = mock.Mock()
        return ed

    def test_connect_holds_and_borrows(self):
        w, held, log = self.win()
        ed = self.editor(w)
        ed._do = lambda what, fn, done: None
        ed.connect()
        self.assertEqual(held, [True])
        self.assertTrue(w._aprs_paused)
        self.assertTrue(w._uv_editing)
        self.assertEqual(ed._shared, "aprs")
        ed.paused.set_revealed.assert_called_with(True)            # said in the editor itself
        self.assertIn("APRS paused while this is open: nothing goes out", ed.paused.set_title.call_args[0][0])

    def test_give_back_retunes_then_releases(self):
        import uvpro_gtk
        w, held, log = self.win()
        ed = self.editor(w)
        ed._shared = "aprs"
        w._aprs_paused, w._uv_editing = True, True
        with mock.patch.object(uvpro_gtk.GLib, "idle_add", lambda f, *a: f(*a)):
            ed._give_back()
        w._uvpro_auto_channel.assert_called_once_with(w.uvpro)
        self.assertEqual(held, [False])
        self.assertFalse(w._aprs_paused)
        self.assertFalse(w._uv_editing)

    def test_on_a_net_it_stays_held(self):
        import uvpro_gtk
        w, held, log = self.win(on_net=True)
        ed = self.editor(w)
        ed._shared = "aprs"
        w._aprs_paused = True
        with mock.patch.object(uvpro_gtk.GLib, "idle_add", lambda f, *a: f(*a)):
            ed._give_back()
        w._uvpro_auto_channel.assert_not_called()
        self.assertEqual(held, [])
        self.assertTrue(w._aprs_paused)

    def test_lcd_says_editor(self):
        import vhf_state
        m = vhf_state.model({"state": "aprs", "tnc": "UV-PRO", "now": time.time(), "log": [], "linked": True,
                             "editing": True})
        self.assertIn("CHANNEL EDITOR", m["reminder"]["text"])
        self.assertIn("APRS PAUSED", [t["label"] for t in m["tags"]])


class MeshSameWay(unittest.TestCase):
    """Dec 17: MESH is handed off, given back and paused just like APRS."""

    def make(self):
        w = Switch.make(Switch(), "mesh")
        held = []

        class Ctl:
            def hold_tx(self, on):
                held.append(on)
        w._uvpro_ctl, w.uvpro = Ctl(), object()
        w._uv_tune = lambda nw, up=None: w.calls.append(("tune", up is w.uvpro))
        w.toast = lambda m: None
        w.event_q = mock.Mock()
        w._aprs_paused = False
        w._uv_redraw_net = lambda: None
        w.picked = []
        w._uvpro_auto_channel = lambda up: w.picked.append(w._vhf_state())
        return w, held

    def test_switch_and_back(self):
        import page_plan
        w, held = self.make()
        w._uv_switch(Switch.nw(Switch()), "mesh")
        self.assertEqual(held, [True])                          # Reticulum's frames held in the bridge
        self.assertFalse(w._aprs_paused)                        # nothing of APRS's to pause
        self.assertEqual(w.calls, [("tune", True)])             # over the kept link, VHF stays on MESH
        self.assertEqual(w._uv_net["back"], "mesh")
        self.assertTrue(w._uv_net["held"])

        class Now:
            def __init__(self, target, daemon=None):
                self.t = target

            def start(self):
                self.t()
        with mock.patch.object(page_plan.threading, "Thread", Now), \
                mock.patch.object(page_plan.GLib, "idle_add", lambda f, *a: f(*a)):
            w.uv_net_back()
        self.assertEqual(w.picked, ["mesh"])                    # onto the MESH-tagged channel
        self.assertEqual(held, [True, False])
        self.assertIsNone(w._uv_net)
        self.assertTrue(any("back to MESH" in m for m in w.logs))

    def test_lcd(self):
        import vhf_state
        m = vhf_state.model({"state": "mesh", "tnc": "UV-PRO", "now": time.time(), "log": [], "linked": True,
                             "uv_net": {"name": "Test 2m simplex", "freq": 144.75, "back": "mesh", "held": True}})
        labels = {t["label"]: t["look"] for t in m["tags"]}
        self.assertEqual(labels["MESH PAUSED"], "lit-amber")
        self.assertEqual(labels["UV-PRO LINK"], "lit-green")
        self.assertEqual(m["reminder"]["action"], "back_mesh")
        self.assertNotEqual(m["beacon"]["label"], "BEACON PAUSED")

    def test_editor_on_mesh(self):
        import uvpro_gtk
        w, held, _log = EditorOnVhfsLink.win(EditorOnVhfsLink())
        w._vhf_state = lambda: "mesh"
        ed = EditorOnVhfsLink.editor(EditorOnVhfsLink(), w)
        ed._do = lambda what, fn, done: None
        ed.connect()
        self.assertEqual((held, ed._shared, w._aprs_paused), ([True], "mesh", False))
        with mock.patch.object(uvpro_gtk.GLib, "idle_add", lambda f, *a: f(*a)):
            ed._give_back()
        w._uvpro_auto_channel.assert_called_once_with(w.uvpro)
        self.assertEqual(held, [True, False])


class ModeSwitchOnANet(unittest.TestCase):
    """Dec 17 log: on a net (APRS paused), VHF to MESH then APRS: the bridge kept holding, so
    positions logged 'sent' never went out. A mode switch takes it off the net and lets go."""

    def run_after(self, editing=False):
        import page_vhf
        held = []

        class Ctl:
            def hold_tx(self, on):
                held.append(on)
        w = mock.Mock()
        w.cfg = {"vhf_last": "mesh"}
        w.anytone.kind = "tcp"
        w._uv_net = {"name": "Test 2m simplex", "back": "aprs", "held": True}
        w._uvpro_ctl, w._uv_editing, w._aprs_paused = Ctl(), editing, True
        w._uv_after_off = None
        page_vhf.VhfMixin._vhf_after(w, "mesh", True, "already connected")
        return w, held

    def test_released(self):
        w, held = self.run_after()
        self.assertEqual(held, [False])
        self.assertIsNone(w._uv_net)
        self.assertFalse(w._aprs_paused)

    def test_editor_open_keeps_it(self):
        w, held = self.run_after(editing=True)
        self.assertEqual(held, [])


class QuickConnectClearsLeftovers(unittest.TestCase):
    def test_stray_bridge_stopped_first(self):
        import benshi
        import tnc
        import tnc_rfcomm
        order = []
        with mock.patch.object(tnc, "stop_stray_bridges", lambda m: order.append(("stop", m))), \
                mock.patch.object(tnc_rfcomm, "connect", side_effect=lambda *a, **k: (order.append("connect"),
                                                                                       (_ for _ in ()).throw(
                                                                                           OSError(13, "no")))[1]):
            with self.assertRaises(OSError):
                benshi.with_radio("38:D2:00:01:D9:D5", lambda up: None)
        self.assertEqual(order[:2], [("stop", "38:D2:00:01:D9:D5"), "connect"])


class KeptLinkForANet(unittest.TestCase):
    """Dec 17: TUNE with VHF off keeps the link (light on, nothing sent); APRS / MESH then come up on it;
    VHF OFF or LET GO lets go, the radio staying on the net."""

    def make(self):
        import page_plan
        w = Switch.make(Switch(), "off")
        w.cfg["tncs"]["UV-PRO"]["preset"] = "uvpro-bt"
        bound = []
        w.anytone.is_bound = lambda: bool(bound)
        w.anytone.disconnect = lambda: (bound.clear(), (True, "closed"))[1]
        w._vhf_busy = None
        w._vhf_connect = lambda t: (bound.append(1), (True, "connected over Bluetooth"))[1]
        w.uvpro = None
        w._uvpro_ctl = None

        def attach():
            w.uvpro = object()
            return True
        w._uvpro_attach = attach
        w._uv_tune = lambda nw, up=None: w.calls.append(("tune", up is w.uvpro and up is not None))
        w._uvpro_release = lambda put_back=True: w.calls.append(("release", put_back))
        w._uv_redraw_net = lambda: None
        w.toast = lambda m: None
        w.alert = lambda *a: w.calls.append(("alert",) + a)

        class Now:
            def __init__(self, target, daemon=None):
                self.t = target

            def start(self):
                self.t()
        for p in (mock.patch.object(page_plan.threading, "Thread", Now),
                  mock.patch.object(page_plan.GLib, "idle_add", lambda f, *a: f(*a))):
            p.start()
            self.addCleanup(p.stop)
        return w, bound

    def test_tune_keeps_the_link(self):
        w, bound = self.make()
        w._uv_switch(Switch.nw(Switch()), None)
        self.assertEqual(bound, [1])
        self.assertEqual(w.calls, [("tune", True)])                 # tuned over the kept link
        self.assertTrue(w._uv_net["kept"] and w._uv_net["held"])
        self.assertFalse(w._uv_brief)

    def test_let_go_leaves_it_on_the_net(self):
        w, bound = self.make()
        w._uv_switch(Switch.nw(Switch()), None)
        w.uv_net_letgo()
        self.assertEqual(bound, [])
        self.assertIn(("release", False), w.calls)                  # dual watch back, the net kept
        self.assertIsNone(w._uv_net)
        self.assertTrue(any("stays on Thursday Net" in m for m in w.logs))

    def test_net_over_offers_let_go(self):
        w, bound = self.make()
        w._uv_switch(Switch.nw(Switch(), end_in=-5), None)
        w._uv_net_tick()
        title, body, cb, resp = w.asked[-1]
        self.assertIn("Let go of the UV-PRO", body)
        cb("go")
        self.assertIsNone(w._uv_net)

    def test_not_connected(self):
        w, bound = self.make()
        w._vhf_connect = lambda t: (False, "Connection refused -- is the TNC on and in range?")
        w._uv_switch(Switch.nw(Switch()), None)
        self.assertEqual(w.calls[0][0], "alert")
        self.assertTrue(w._uv_net["failed"])
        self.assertFalse(w._uv_net["kept"])

    def test_vhf_reads_off_and_lcd_says_let_go(self):
        import page_vhf
        import vhf_state
        w = mock.Mock()
        w.aprs_link = None
        w._uv_net = {"kept": True}
        w.anytone.is_bound = lambda: True
        w.anytone.kind = "rfcomm"
        self.assertEqual(page_vhf.VhfMixin._vhf_state(w), "off")    # not MESH
        m = vhf_state.model({"state": "off", "tnc": "UV-PRO", "now": time.time(), "log": [], "linked": True,
                             "uv_net": {"name": "Test 2m simplex", "freq": 144.75, "back": None, "held": True,
                                        "kept": True}})
        self.assertEqual(m["reminder"]["action"], "letgo")
        self.assertIn("UV-PRO LINK", [t["label"] for t in m["tags"]])


class FirstConnectAfterRestart(unittest.TestCase):
    """Dec 18: every time OffGrid restarts, the first connect says 'not answering' -- a leftover
    bridge was just stopped and the radio hadn't let go yet. Now retried, and the message not doubled."""

    def test_not_answering_is_retried(self):
        bad = (False, "38:D2:00:01:D9:D5 channel 4: not answering -- is it on, in range, and its Bluetooth on?")
        ok, slept, t = ConnectAfterQuickTune.make(ConnectAfterQuickTune(), [bad, (True, "connected")])
        self.assertTrue(ok[0])
        self.assertEqual(slept, [4])

    def test_message_not_doubled(self):
        import tnc
        t = tnc.Tnc.__new__(tnc.Tnc)
        t._ble = None
        log = tnc.BLE_LOG
        with mock.patch.object(tnc.AnytoneKissTnc, "ensure_powered", lambda self: (True, "")), \
                mock.patch.object(tnc, "stop_stray_bridges", lambda m: []), \
                mock.patch.object(tnc, "_drop_link", lambda: None), \
                mock.patch.object(tnc.subprocess, "Popen") as P, \
                mock.patch.object(tnc.Tnc, "is_bound", lambda self: False), \
                mock.patch.object(tnc.Tnc, "_ble_stop", lambda self: None):
            P.return_value.poll.return_value = 1
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("38:D2 channel 4: not answering -- is it on, in range, and its Bluetooth on?\n")
            ok, msg = t._bridge_start(["/x/tnc_rfcomm.py", "38:D2"], 1, "Bluetooth")
        self.assertFalse(ok)
        self.assertEqual(msg.count("in range"), 1)

    def test_waits_after_stopping_a_leftover(self):
        import tnc
        t = tnc.Tnc.__new__(tnc.Tnc)
        t._ble = None
        slept = []
        with mock.patch.object(tnc.AnytoneKissTnc, "ensure_powered", lambda self: (True, "")), \
                mock.patch.object(tnc, "stop_stray_bridges", lambda m: [4242]), \
                mock.patch.object(tnc, "_drop_link", lambda: None), \
                mock.patch.object(tnc.time, "sleep", slept.append), \
                mock.patch.object(tnc.subprocess, "Popen") as P, \
                mock.patch.object(tnc.Tnc, "is_bound", lambda self: False), \
                mock.patch.object(tnc.Tnc, "_ble_stop", lambda self: None):
            P.return_value.poll.return_value = 1
            tnc.BLE_LOG.parent.mkdir(parents=True, exist_ok=True)
            tnc.BLE_LOG.write_text("x\n")
            t._bridge_start(["/x/tnc_rfcomm.py", "38:D2"], 1, "Bluetooth")
        self.assertEqual(slept[0], tnc.Tnc.STRAY_LETGO_S)
