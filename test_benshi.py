import unittest

import benshi
import tnc
import vhf_state


def record(ch_id=252, hz=146520000, name=b"", rx_hz=None):
    rec = bytes(benshi.RFCH_LEN)
    rec = benshi._put(rec, 0, 8, ch_id)
    rec = benshi._put(rec, benshi.TX_FREQ_BIT, 30, hz)
    rec = benshi._put(rec, benshi.RX_FREQ_BIT, 30, rx_hz or hz)
    rec = benshi._put(rec, 88, 16, 10000)                       # an rx tone, to see it survive
    n = benshi.NAME_BIT // 8
    return rec[:n] + name.ljust(10, b"\0") + rec[n + 10:]


def status(ch=252, tx=False, dual=0):
    s = bytes(4)
    s = benshi._put(s, 0, 1, 1)
    s = benshi._put(s, 1, 1, int(tx))
    s = benshi._put(s, 4, 2, dual)
    s = benshi._put(s, 8, 4, ch & 15)
    s = benshi._put(s, 26, 4, ch >> 4)
    return bytes([0]) + s


def settings(ch_a):
    """The UV-PRO's settings reply, as captured Dec 15 (memory 11), with channel A set to ch_a."""
    s = bytes.fromhex("b1 03 a6 06 58 00 3c 80 a6 00 00 00 00 00 00 79 00 00 00 00 00 00 00 00 00 00")
    s = benshi._put(s, 0, 4, ch_a & 15)
    s = benshi._put(s, 72, 4, ch_a >> 4)
    return bytes([0]) + s


class FakeRadio:
    """Answers GAIA commands the way the UV-PRO does (layout from benlink)."""
    def __init__(self, status_ch=None, no_settings=False, **kw):
        self.rec = record(**{k: v for k, v in kw.items() if k in ("ch_id", "hz", "name", "rx_hz")})
        here = benshi._get(self.rec, 0, 8)
        # the real radio's status keeps naming the last memory in VFO mode (status_ch)
        self.st = status(ch=here if status_ch is None else status_ch,
                         **{k: v for k, v in kw.items() if k in ("tx", "dual")})
        self.se = None if no_settings else settings(here)
        self.radio = benshi.UvPro(self.handle, timeout=1)
        self.writes = 0

    def handle(self, frame):
        group, cmd, _r, body = benshi.parse(frame)
        if cmd == benshi.GET_HT_STATUS:
            out = self.st
        elif cmd == benshi.READ_SETTINGS:
            if self.se is None:
                return
            out = self.se
        elif cmd == benshi.READ_RF_CH:
            out = bytes([0]) + self.rec
        elif cmd == benshi.WRITE_RF_CH:
            self.rec, self.writes = body, self.writes + 1
            out = bytes([0, body[0]])
        else:
            return
        self.radio.feed(benshi.gaia(benshi.message(cmd, out, reply=True)))


class Protocol(unittest.TestCase):
    def test_frames(self):
        self.assertEqual(benshi.message(benshi.READ_RF_CH, bytes([252])).hex(), "0002000dfc")   # = benlink
        g = benshi.gaia(benshi.message(20))
        self.assertEqual(g[:4], b"\xff\x01\x00\x00")
        self.assertEqual(benshi.gaia_len(g), len(g))
        self.assertIsNone(benshi.gaia_len(g[:-1] + b"") if len(g) > 8 else None)

    def test_read_and_tune_the_vfo_only(self):
        r = FakeRadio(hz=146520000)
        self.assertEqual(r.radio.frequency(), 146520000)
        got = r.radio.tune(144390000)
        self.assertEqual((got["rx_hz"], got["tx_hz"]), (144390000, 144390000))
        self.assertEqual(benshi._get(r.rec, 88, 16), 10000)           # nothing else changed
        r.radio.tune(144390000)
        self.assertEqual(r.writes, 1)                                  # already there: no write

    def test_refuses_memories_split_dual_and_tx(self):
        for kw, word in ((dict(name=b"APRS"), "memory"), (dict(ch_id=3), "memory"),
                         (dict(rx_hz=146000000), "split"), (dict(dual=1), "dual"), (dict(tx=True), "transmitting")):
            r = FakeRadio(**kw)
            with self.assertRaises(benshi.Refused) as e:
                r.radio.tune(144390000)
            self.assertIn(word, str(e.exception))
            self.assertEqual(r.writes, 0)


    def test_settings_from_the_real_radio(self):
        mem = bytes.fromhex("00 b1 03 a6 06 58 00 3c 80 a6 00 00 00 00 00 00 79 00 00 00 00 00 00 00 00 00 00")
        vfo = bytes.fromhex("00 c1 03 a6 06 58 00 3c 80 a6 f0 00 00 00 00 00 79 00 00 00 00 00 00 00 00 00 00")
        self.assertEqual(benshi.decode_settings(mem)["channel_a"], 11)
        self.assertEqual(benshi.decode_settings(vfo)["channel_a"], 252)
        self.assertIsNone(benshi.decode_settings(b"\x05"))

    def test_vfo_seen_though_the_status_names_a_memory(self):
        r = FakeRadio(ch_id=252, hz=146520000, status_ch=10)       # Dec 15: status said 10, VFO was 252
        self.assertEqual(r.radio.frequency(), 146520000)
        r.radio.tune(144390000)
        self.assertEqual(r.writes, 1)
        self.assertEqual(benshi._get(r.rec, 0, 8), 252)

    def test_memory_in_settings_is_refused(self):
        r = FakeRadio(ch_id=11, status_ch=10)
        with self.assertRaises(benshi.Refused):
            r.radio.tune(144390000)
        self.assertEqual(r.writes, 0)

    def test_no_settings_falls_back_to_the_status(self):
        r = FakeRadio(hz=146520000, no_settings=True)
        r.radio.timeout = 0.2
        self.assertEqual(r.radio.frequency(), 146520000)

    def test_vfo_reading_zero_is_no_frequency(self):
        r = FakeRadio(hz=0)
        self.assertIsNone(r.radio.frequency())


class Split(unittest.TestCase):
    def test_kiss_and_gaia_share_the_link(self):
        g = benshi.gaia(benshi.message(20, status(), reply=True))
        k = bytes([0xC0, 0, 1, 2, 0xFF, 0x01, 3, 0xC0])              # FF 01 inside a packet stays packet
        frames, gaia, rest = tnc.kiss_and_gaia(k + g + k[:4])
        self.assertEqual((frames, gaia), ([k[1:-1]], [g]))
        frames, gaia, rest = tnc.kiss_and_gaia(rest + k[4:])
        self.assertEqual(frames, [k[1:-1]])
        frames, gaia, rest = tnc.kiss_and_gaia(g[:5])
        self.assertEqual((frames, gaia, rest), ([], [], g[:5]))       # half a command frame waits


class Screen(unittest.TestCase):
    def test_read_frequency_replaces_the_reminder(self):
        base = {"state": "aprs", "freq_mhz": 144.39, "now": 1000}
        m = vhf_state.model(dict(base, rig_hz=144390000, rig_at=990, can_tune=True))
        self.assertEqual(m["reminder"]["action"], None)
        self.assertIn("READ FROM THE RADIO", m["reminder"]["text"])
        self.assertIn({"label": "CAT", "look": "lit-green"}, m["bottom"])
        m = vhf_state.model(dict(base, rig_hz=146520000, rig_at=990, can_tune=True))
        self.assertEqual((m["reminder"]["action"], m["reminder"]["look"]), ("tune", "warn"))
        m = vhf_state.model(dict(base, rig_hz=146520000, rig_at=100, can_tune=True))   # stale
        self.assertIn("NOT CHECKED", m["reminder"]["text"])


if __name__ == "__main__":
    unittest.main()
