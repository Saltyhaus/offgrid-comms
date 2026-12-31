"""Dec 17: a UV-PRO channel tagged APRS or MESH in the channel editor; TUNE puts the radio
on that memory (switching group if it has to) instead of writing the VFO."""
import threading
import unittest

import benshi
import uvpro_channels as uc
from test_uvpro_radio import SETTINGS_NODUAL, g

# group 01 channel 9 on Dec 17: status "00 80 c9 00 3c 00 fc" (group 0, channel A 9)
STATUS_G0 = bytes.fromhex("80 c9 00 3c 00 fc")


def mem(slot, hz, name):
    return uc.encode(uc.check({"name": name, "rx_hz": hz})[0], slot)


class FakeGroups:
    def __init__(self, group=0):
        self.group, self.writes = group, []
        self.settings = SETTINGS_NODUAL
        self.chans = {0: {i: uc.empty_record(i) for i in range(30)}, 4: {i: uc.empty_record(i) for i in range(30)}}
        self.chans[4][0] = mem(0, 144_390_000, "APRS")
        self.chans[4][1] = mem(1, 145_090_000, "MESH")
        self.vfo = mem(benshi.VFO_CH, 146_520_000, "")
        self.up = benshi.UvPro(self.send, timeout=1)

    def send(self, frame):
        _grp, c, _r, body = benshi.parse(frame)
        if c == benshi.GET_HT_STATUS:
            out = b"\x00" + benshi._put(STATUS_G0, 20, 6, self.group)
        elif c == benshi.SET_REGION:
            self.group = body[0]
            self.writes.append(("region", body[0]))
            out = b"\x00"
        elif c == benshi.READ_RF_CH and body[0] == benshi.VFO_CH:
            out = b"\x00" + self.vfo
        elif c == benshi.READ_RF_CH:
            out = b"\x00" + self.chans.get(self.group, {}).get(body[0], uc.empty_record(body[0]))
        elif c == benshi.WRITE_RF_CH and body[0] == benshi.VFO_CH:
            self.vfo = bytes(body)
            self.writes.append(("vfo", uc.decode(self.vfo)["rx_hz"]))
            out = bytes([0, body[0]])
        elif c == benshi.READ_SETTINGS:
            out = b"\x00" + self.settings
        elif c == benshi.WRITE_SETTINGS:
            self.settings = bytes(body)
            self.writes.append(("settings", body))
            out = b"\x00"
        else:
            out = b"\x01"
        threading.Timer(0.01, self.up.feed, args=(g(c, out),)).start()


class Tags(unittest.TestCase):
    def test_set_move_clear(self):
        cfg = {}
        ch = {"name": "APRS", "rx_hz": 144_390_000}
        self.assertTrue(uc.set_tag(cfg, "APRS", 4, 0, ch))
        self.assertEqual(uc.tag_at(cfg, 4, 0), "APRS")
        self.assertEqual(uc.tag_of(cfg, "aprs")["rx_hz"], 144_390_000)
        uc.set_tag(cfg, "MESH", 4, 0, ch)                       # one tag per channel
        self.assertIsNone(uc.tag_of(cfg, "APRS"))
        self.assertEqual(uc.tag_at(cfg, 4, 0), "MESH")
        uc.set_tag(cfg, "APRS", 4, 2, ch)
        uc.set_tag(cfg, None, 4, 0, None)
        self.assertIsNone(uc.tag_of(cfg, "MESH"))
        self.assertEqual(uc.tag_at(cfg, 4, 2), "APRS")
        self.assertFalse(uc.set_tag(cfg, None, 4, 0, None))    # nothing there: no change

    def test_tag_follows_a_moved_channel(self):
        cfg = {}
        uc.set_tag(cfg, "APRS", 4, 0, {"name": "APRS", "rx_hz": 144_390_000})
        uc.set_tag(cfg, "MESH", 4, 1, {"name": "MESH", "rx_hz": 145_090_000})
        chans = [None] * 30
        chans[5] = {"name": "APRS", "rx_hz": 144_390_000}
        notes = uc.follow_tags(cfg, 4, chans)
        self.assertEqual(uc.tag_of(cfg, "APRS")["slot"], 5)
        self.assertIsNone(uc.tag_of(cfg, "MESH"))
        self.assertEqual(len(notes), 2)
        self.assertEqual(uc.follow_tags(cfg, 2, chans), [])     # another group: untouched


class Select(unittest.TestCase):
    def test_switches_group_and_channel(self):
        f = FakeGroups(group=0)
        ch = f.up.select(4, 1, 145_090_000)
        self.assertEqual(ch["name"], "MESH")
        self.assertEqual(f.group, 4)
        self.assertEqual(benshi.decode_settings(b"\x00" + f.settings)["channel_a"], 1)
        self.assertEqual(f.writes[0], ("region", 4))
        # settings: only channel A moved
        self.assertEqual(benshi.with_channel(SETTINGS_NODUAL, 1), f.settings)

    def test_already_there_writes_nothing(self):
        f = FakeGroups(group=4)
        f.settings = benshi.with_channel(SETTINGS_NODUAL, 0)
        f.up.select(4, 0, 144_390_000)
        self.assertEqual(f.writes, [])

    def test_moved_channel_is_refused(self):
        f = FakeGroups(group=4)
        with self.assertRaises(benshi.Refused) as e:
            f.up.select(4, 0, 144_800_000)
        self.assertIn("moved", str(e.exception))
        with self.assertRaises(benshi.Refused):
            f.up.select(4, 7, 144_390_000)                      # empty slot
        self.assertFalse([w for w in f.writes if w[0] == "settings"])

    def test_status_group(self):
        self.assertEqual(benshi.decode_status(b"\x00" + STATUS_G0)["group"], 0)
        s = benshi._put(STATUS_G0, 20, 6, 2)
        self.assertEqual(benshi.decode_status(b"\x00" + s)["group"], 2)
        # Dec 17 status raw on group 03 (2): 00 80 01 00 80 00 00
        self.assertEqual(benshi.decode_status(bytes.fromhex("00 80 01 00 80 00 00"))["group"], 2)


class AutoOnStart(unittest.TestCase):
    """VHF starting on a UV-PRO with a tag: the radio goes to the tagged channel by itself."""

    def make(self, state, group=0):
        import queue
        import page_vhf

        class T:
            pass
        w = T()
        w.cfg = {}
        w.anytone = T()
        w.anytone.p, w.anytone.name = {"preset": "uvpro-bt"}, "UV-PRO"
        w.event_q = queue.Queue()
        w._vhf_state = lambda: state
        w.alert = w.toast = lambda *a: None
        for n in ("uvpro_tag", "_uvpro_auto_channel"):
            setattr(w, n, getattr(page_vhf.VhfMixin, n).__get__(w))
        f = FakeGroups(group=group)
        return w, f

    def logs(self, w):
        out = []
        while not w.event_q.empty():
            out.append(w.event_q.get()[1])
        return out

    def test_mesh_goes_to_its_channel(self):
        w, f = self.make("mesh")
        uc.set_tag(w.cfg, "MESH", 4, 1, {"name": "MESH", "rx_hz": 145_090_000})
        uc.set_tag(w.cfg, "APRS", 4, 0, {"name": "APRS", "rx_hz": 144_390_000})
        w._uvpro_auto_channel(f.up)
        self.assertEqual((f.group, benshi.decode_settings(b"\x00" + f.settings)["channel_a"]), (4, 1))
        self.assertIn("put on its MESH channel 05-2", self.logs(w)[0])

    def test_already_there_and_no_tag(self):
        w, f = self.make("aprs", group=4)
        f.settings = benshi.with_channel(SETTINGS_NODUAL, 0)
        uc.set_tag(w.cfg, "APRS", 4, 0, {"name": "APRS", "rx_hz": 144_390_000})
        w._uvpro_auto_channel(f.up)
        self.assertEqual(f.writes, [])
        w2, f2 = self.make("aprs")
        w2.aprs_freq = lambda: None
        w2._uvpro_auto_channel(f2.up)                         # no tag, no frequency: nothing
        self.assertEqual(f2.writes, [])

    def test_no_tag_the_vfo_goes_to_the_box_frequency(self):
        """Dec 17: MESH with no channel tagged left the radio in memory mode. Now the VFO."""
        w, f = self.make("mesh")
        w.mesh_freq = lambda: 145.09
        w._uvpro_auto_channel(f.up)
        self.assertEqual(benshi.decode_settings(b"\x00" + f.settings)["channel_a"], benshi.VFO_CH)
        self.assertEqual(uc.decode(f.vfo)["rx_hz"], 145_090_000)
        self.assertIn("put on its VFO: MESH 145.090", self.logs(w)[0])
        n = len(f.writes)
        w._uvpro_auto_channel(f.up)                           # already there: nothing written
        self.assertEqual(len(f.writes), n)
        self.assertIn("is on its VFO at MESH 145.090", self.logs(w)[0])

    def test_put_back_where_it_was(self):
        """VHF OFF: the radio back on its memory channel, its VFO's own frequency back too."""
        w, f = self.make("aprs")
        f.settings = benshi.with_channel(SETTINGS_NODUAL, 9)
        was = f.up.where()
        self.assertEqual((was["group"], was["ch"]), (0, 9))
        w.aprs_freq = lambda: 144.39
        w._uvpro_auto_channel(f.up)                           # onto the VFO at 144.390
        self.assertEqual(uc.decode(f.vfo)["rx_hz"], 144_390_000)
        self.assertEqual(f.up.put_back(was), "group 01 channel 10")
        self.assertEqual(benshi.decode_settings(b"\x00" + f.settings)["channel_a"], 9)
        self.assertEqual(uc.decode(f.vfo)["rx_hz"], 146_520_000)

    def test_put_back_across_groups(self):
        w, f = self.make("mesh")
        f.settings = benshi.with_channel(SETTINGS_NODUAL, benshi.VFO_CH)
        was = f.up.where()
        uc.set_tag(w.cfg, "MESH", 4, 1, {"name": "MESH", "rx_hz": 145_090_000})
        w._uvpro_auto_channel(f.up)
        self.assertEqual(f.group, 4)
        self.assertEqual(f.up.put_back(was), "its VFO")
        self.assertEqual(f.group, 0)
        self.assertEqual(benshi.decode_settings(b"\x00" + f.settings)["channel_a"], benshi.VFO_CH)

    def test_moved_channel_says_so(self):
        w, f = self.make("aprs")
        uc.set_tag(w.cfg, "APRS", 4, 0, {"name": "APRS", "rx_hz": 144_800_000})
        w._uvpro_auto_channel(f.up)
        self.assertIn("not put on its APRS channel", self.logs(w)[0])
        self.assertFalse([x for x in f.writes if x[0] == "settings"])


class Target(unittest.TestCase):
    def test_tag_wins_for_a_uvpro(self):
        import page_vhf

        class T:
            pass
        w = T()
        w.cfg = {"aprs": {"freq_mhz": 144.39}, "vhf": {"mesh_mhz": 446.55}}
        w.anytone = T()
        w.anytone.p = {"preset": "uvpro-bt"}
        w._vhf_mode = "mesh"
        for n in ("vhf_target_name", "vhf_target_freq", "uvpro_tag", "mesh_freq", "aprs_freq"):
            setattr(w, n, getattr(page_vhf.VhfMixin, n).__get__(w)) if hasattr(page_vhf, "VhfMixin") else None
        if not hasattr(page_vhf, "VhfMixin"):
            self.skipTest("mixin name")
        self.assertAlmostEqual(w.vhf_target_freq(), 446.55)
        uc.set_tag(w.cfg, "MESH", 4, 1, {"name": "MESH", "rx_hz": 145_090_000})
        self.assertAlmostEqual(w.vhf_target_freq(), 145.09)
        w.anytone.p = {"preset": "tnc4"}
        self.assertAlmostEqual(w.vhf_target_freq(), 446.55)


if __name__ == "__main__":
    unittest.main()


class RememberAndPutBack(unittest.TestCase):
    def make(self):
        from unittest import mock
        import page_vhf
        w, f = AutoOnStart.make(AutoOnStart(), "aprs")
        for n in ("_uvpro_remember", "_uvpro_put_back", "_uvpro_attach", "_uvpro_safe"):
            setattr(w, n, getattr(page_vhf.VhfMixin, n).__get__(w))
        w.BEFORE_KEY = page_vhf.VhfMixin.BEFORE_KEY
        p1 = mock.patch.object(page_vhf.GLib, "idle_add", lambda fn, *a: None)
        p1.start()
        self.addCleanup(p1.stop)
        return w, f

    def test_noted_once_put_back_once(self):
        w, f = self.make()
        f.settings = benshi.with_channel(SETTINGS_NODUAL, 9)
        w._uvpro_remember(f.up)
        first = dict(w.cfg[w.BEFORE_KEY])
        f.settings = benshi.with_channel(SETTINGS_NODUAL, 3)
        w._uvpro_remember(f.up)                              # VHF on again before it was put back: kept
        self.assertEqual(w.cfg[w.BEFORE_KEY], first)
        w._uvpro_put_back(f.up)
        self.assertEqual(benshi.decode_settings(b"\x00" + f.settings)["channel_a"], 9)
        self.assertNotIn(w.BEFORE_KEY, w.cfg)

    def test_aprs_to_mesh_on_the_same_link(self):
        w, f = self.make()
        done = threading.Event()

        class Ctl:
            alive = True
        w._uvpro_ctl, w.uvpro, w._uvpro_mode, w._uv_net = Ctl(), f.up, "aprs", None
        w._vhf_state = lambda: "mesh"
        w._uvpro_auto_channel = lambda up: (done.set(), None)[1]
        self.assertTrue(w._uvpro_attach())
        self.assertTrue(done.wait(2))                       # onto MESH's channel / frequency
        self.assertEqual(w._uvpro_mode, "mesh")
