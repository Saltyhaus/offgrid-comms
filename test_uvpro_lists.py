"""Channel lists for the UV-PRO: built-in FRS/GMRS and weather, and saved groups (Dec 23)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import uvpro_channels as uc


class Stock(unittest.TestCase):
    def test_gmrs(self):
        ch = uc.STOCK["GMRS"][0]()
        self.assertEqual(len(ch), 22)
        mhz = [c["rx_hz"] for c in ch]
        self.assertEqual(mhz[0], 462_562_500)
        self.assertEqual(mhz[7], 467_562_500)          # 8: the interstitials
        self.assertEqual(mhz[14], 462_550_000)         # 15
        self.assertEqual(mhz[21], 462_725_000)         # 22
        self.assertEqual(len(set(mhz)), 22)
        self.assertTrue(all(c["rx_only"] for c in ch))  # the UV-PRO never transmits there
        self.assertEqual([c["wide"] for c in ch].count(False), 7)
        self.assertEqual(ch[0]["name"], "GMRS 1")

    def test_frs(self):
        ch = uc.STOCK["FRS"][0]()
        self.assertEqual([c["rx_hz"] for c in ch], [c["rx_hz"] for c in uc.STOCK["GMRS"][0]()])
        self.assertFalse(any(c["wide"] for c in ch))     # all narrow
        self.assertTrue(all(c["rx_only"] for c in ch))
        self.assertEqual(ch[21]["name"], "FRS 22")

    def test_weather(self):
        wx = uc.STOCK["WX"][0]()
        self.assertEqual(sorted(c["rx_hz"] for c in wx),
                         [162_400_000, 162_425_000, 162_450_000, 162_475_000, 162_500_000, 162_525_000, 162_550_000])
        self.assertTrue(all(c["rx_only"] for c in wx))

    def test_round_trip_on_the_radio(self):
        allc = uc.STOCK["GMRS"][0]() + uc.STOCK["WX"][0]()
        for i, c in enumerate(allc):
            back = uc.decode(uc.encode(c, i))
            self.assertEqual({k: back[k] for k in uc.FIELDS}, {k: c[k] for k in uc.FIELDS})


class Saved(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_save_load_delete(self):
        mine = [uc._listen("SIMPLEX", 146.52, True), None, uc._listen("NET", 147.0, True)]
        mine[0]["rx_only"] = False
        uc.save_list("My nets", mine, self.d)
        got = {n: (c, k) for n, _w, c, k in uc.channel_lists(self.d)}
        chans, kind = got["My nets"]
        self.assertEqual(kind, "saved")
        self.assertEqual([c["name"] for c in chans], ["SIMPLEX", "NET"])    # the empty slot dropped
        self.assertFalse(chans[0]["rx_only"])
        self.assertIn("GMRS", got)
        uc.save_list("My nets", mine[:1], self.d)                            # same name: replaced
        self.assertEqual(len([n for n, *_ in uc.channel_lists(self.d) if n == "My nets"]), 1)
        uc.delete_list("My nets", self.d)
        self.assertNotIn("My nets", [n for n, *_ in uc.channel_lists(self.d)])

    def test_refusals(self):
        with self.assertRaises(ValueError):
            uc.save_list("Empty", [None, None], self.d)
        with self.assertRaises(ValueError):
            uc.delete_list("WX", self.d)                 # built in, nothing edited

    def test_edit_a_built_in_list(self):
        sd = uc.STOCK["San Diego"][0]()
        mine = sd[:-1] + [uc._listen("TUG WORK", 156.550, True)]       # drop one, add a working channel
        uc.save_list("SAN DIEGO", mine, self.d)          # the group name finds the list
        lists = {n: (c, k) for n, _w, c, k in uc.channel_lists(self.d)}
        chans, kind = lists["San Diego"]
        self.assertEqual(kind, "edited")
        self.assertEqual(chans[-1]["name"], "TUG WORK")
        self.assertEqual([n for n, *_ in uc.channel_lists(self.d)].count("San Diego"), 1)   # stands in, once
        self.assertEqual(uc.list_group_name("San Diego"), "SAN DIEGO")
        uc.delete_list("San Diego", self.d)              # Undo edits: the original is back
        chans, kind = {n: (c, k) for n, _w, c, k in uc.channel_lists(self.d)}["San Diego"]
        self.assertEqual(kind, "built-in")
        self.assertEqual(len(chans), len(sd))

    def test_bad_channel_dropped(self):
        uc.save_list("Mixed", [uc._listen("OK", 146.52, True)], self.d)
        p = uc._list_path("Mixed", self.d)
        p.write_text(p.read_text().replace('"channels": [', '"channels": [{"name": "BAD", "rx_hz": 5},'))
        name, chans = uc.load_list(p)
        self.assertEqual([c["name"] for c in chans], ["OK"])


class Editor(unittest.TestCase):
    def test_load_names_the_group(self):
        import uvpro_gtk
        ed = uvpro_gtk.ChannelsWindow.__new__(uvpro_gtk.ChannelsWindow)
        asked = []
        ed.w = SimpleNamespace(ask=lambda *a, **k: asked.append((a, k)), alert=mock.Mock(), toast=mock.Mock())
        ed.sess = SimpleNamespace(per=30, groups=6, names={2: "APRS"})
        ed.shown, ed.pending, ed.pending_name, ed.radio = 2, {}, {}, {}
        ed.win = None
        ed.show = lambda g: None
        ed._looks_empty = lambda g: True
        ed._import_ask("GMRS", uc.STOCK["GMRS"][0](), [], group_name="GMRS")
        (_head, body, answer, _r), _k = asked[0]
        self.assertIn("22 channels", body)
        answer("load")
        self.assertEqual(ed.pending_name[2], "GMRS")         # replaces 'APRS'
        self.assertEqual(sum(1 for c in ed.pending[2] if c), 22)


if __name__ == "__main__":
    unittest.main()


class MoreLists(unittest.TestCase):
    def test_airband_is_am_listen_only(self):
        for c in uc.STOCK["Air"][0]() + uc.STOCK["San Diego"][0]()[:22]:
            self.assertTrue(uc.is_air(c["rx_hz"]), c["name"])
            self.assertTrue(c["am"] and c["rx_only"], c["name"])
        guard = uc.STOCK["Air"][0]()[0]
        self.assertEqual((guard["name"], guard["rx_hz"]), ("GUARD", 121_500_000))

    def test_airband_typed_in_becomes_am(self):
        ch, notes = uc.check({"name": "TWR", "rx_hz": 118_300_000, "tx_hz": 118_300_000, "power": "H",
                              "tx_tone": 1000})
        self.assertTrue(ch["am"] and ch["rx_only"])
        self.assertEqual(ch["tx_tone"], 0)
        self.assertIn("airband: AM, receive only", notes)
        with self.assertRaises(ValueError):
            uc.check({"name": "LOW", "rx_hz": 100_000_000})      # FM broadcast: not a channel

    def test_marine_and_murs_listen_only(self):
        mar = {c["name"]: c for c in uc.STOCK["Marine"][0]()}
        self.assertEqual(mar["MAR 16"]["rx_hz"], 156_800_000)
        self.assertEqual(mar["MAR 22A"]["rx_hz"], 157_100_000)
        self.assertTrue(all(c["rx_only"] and not c["am"] for c in mar.values()))
        self.assertTrue(all(c["rx_only"] for c in uc.STOCK["MURS"][0]()))

    def test_every_list_fits_the_radio(self):
        for name, (fn, _what, group) in uc.STOCK.items():
            chans = fn()
            self.assertLessEqual(len(chans), 30, name)
            self.assertLessEqual(len(group), uc.NAME_LEN, name)
            names = [c["name"] for c in chans]
            self.assertEqual(len(names), len(set(names)), name)
            for i, c in enumerate(chans):
                self.assertLessEqual(len(c["name"]), uc.NAME_LEN)
                back = uc.decode(uc.encode(c, i))
                self.assertEqual({k: back[k] for k in uc.FIELDS}, {k: c[k] for k in uc.FIELDS}, c["name"])


class EmergencyTx(unittest.TestCase):
    """Dec 23: the UV-PRO keys on 136-174 / 400-520 (dummy load). Non-ham TX is allowed with warnings."""

    def test_radio_range(self):
        self.assertTrue(uc.radio_can_tx(156_800_000) and uc.radio_can_tx(462_562_500))
        ch, notes = uc.check({"name": "AIR", "rx_hz": 121_500_000, "rx_only": False})
        self.assertTrue(ch["rx_only"])                     # airband: never
        self.assertFalse(uc.off_ham_tx(uc.check({"name": "2M", "rx_hz": 146_520_000})[0]))

    def test_built_in_lists_stay_receive_only(self):
        for name, (fn, _w, _g) in uc.STOCK.items():
            if name != "Emergency":
                self.assertFalse(any(uc.off_ham_tx(c) for c in fn()), name)

    def test_emergency_list(self):
        em = {c["name"]: c for c in uc.STOCK["Emergency"][0]()}
        self.assertEqual(em["MAR 16"]["rx_hz"], 156_800_000)
        self.assertEqual(em["GMRS 20"]["rx_hz"], 462_675_000)
        self.assertEqual(em["MURS 1"]["rx_hz"], 151_820_000)
        for n in ("MAR 16", "MAR 22A", "GMRS 20", "FRS 3", "MURS 1"):
            self.assertTrue(uc.off_ham_tx(em[n]), n)
        for n in ("2M CALL", "70CM CALL"):
            self.assertFalse(em[n]["rx_only"] or uc.off_ham_tx(em[n]), n)   # ham: routine
        for n in ("WX 1", "WX 2", "GUARD"):
            self.assertTrue(em[n]["rx_only"], n)
        self.assertTrue(em["GUARD"]["am"])
        self.assertEqual(uc.list_group_name("Emergency"), "EMERGENCY")

    def test_write_warns(self):
        import uvpro_gtk
        ed = uvpro_gtk.ChannelsWindow.__new__(uvpro_gtk.ChannelsWindow)
        asked = []
        ed.w = SimpleNamespace(ask=lambda *a, **k: asked.append(a))
        ed.sess = SimpleNamespace(names={})
        ed.pending_name, ed.radio, ed.win = {}, {}, None
        mar = uc.check({"name": "MAR 16", "rx_hz": 156_800_000})[0]
        ed.pending = {0: [mar, uc.check({"name": "2M", "rx_hz": 146_520_000})[0]]}
        ed.write()
        body = asked[0][1]
        self.assertIn("1 channel transmit outside the ham bands: 01/1 MAR 16", body)
        self.assertIn("97.403", body)
        asked.clear()
        ed.pending = {0: [uc.check({"name": "2M", "rx_hz": 146_520_000})[0]]}
        ed.write()
        self.assertNotIn("ham bands", asked[0][1])
