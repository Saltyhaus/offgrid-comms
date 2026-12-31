"""UV-PRO channel groups: records, CSV, checks, and a session against a stand-in radio."""

import socket
import tempfile
import threading
import unittest
from pathlib import Path

import benshi
import uvpro_channels as uc

# from the real radio, Dec 17 (write test): what was written, and what it read back
WROTE = bytes.fromhex("0a08bbb7c008bbb7c000172710" "01" "004f47432054455354" "0000")
READ = bytes.fromhex("0a08bbb7c008bbb7c000172710" "05" "004f47432054455354" "0000")
EMPTY_10 = bytes.fromhex("0a000000000000000000000000" "14" "00000000000000000000000000")[:25]


class Records(unittest.TestCase):
    def test_the_real_test_channel(self):
        ch = uc.decode(READ)
        self.assertEqual(ch["name"], "OGC TEST")
        self.assertEqual((ch["rx_hz"], ch["tx_hz"]), (146_520_000, 146_520_000))
        self.assertEqual((ch["tx_tone"], ch["rx_tone"]), (23, 10000))
        self.assertTrue(ch["rx_only"])
        self.assertFalse(ch["wide"])
        self.assertEqual(ch["power"], "L")

    def test_sign_bit_is_the_radios(self):
        self.assertNotEqual(WROTE, READ)
        self.assertTrue(uc.same(WROTE, READ))

    def test_empty(self):
        self.assertEqual(len(EMPTY_10), 25)
        self.assertIsNone(uc.decode(EMPTY_10))
        self.assertEqual(uc.empty_record(10), EMPTY_10)
        self.assertTrue(uc.same(EMPTY_10, uc.encode(None, 10)))

    def test_round_trip_keeps_the_radios_bits(self):
        self.assertEqual(uc.encode(uc.decode(READ), 10, READ), READ)
        moved = uc.encode(uc.decode(READ), 3, READ)
        self.assertEqual(moved[0], 3)
        self.assertEqual(moved[1:], READ[1:])

    def test_edit_one_thing(self):
        ch = dict(uc.decode(READ), power="M", rx_only=False, wide=True)
        rec = uc.encode(ch, 10, READ)
        back = uc.decode(rec)
        self.assertEqual((back["power"], back["rx_only"], back["wide"]), ("M", False, True))
        self.assertEqual(back["name"], "OGC TEST")


class Text(unittest.TestCase):
    def test_tones(self):
        self.assertEqual(uc.parse_tone("0"), 0)
        self.assertEqual(uc.parse_tone("71.9"), 7190)
        self.assertEqual(uc.parse_tone("100"), 10000)
        self.assertEqual(uc.parse_tone("23"), 23)
        self.assertEqual(uc.parse_tone("D023"), 23)
        self.assertEqual(uc.parse_tone("047N"), 47)
        for bad in ("70.0", "D024", "x"):
            with self.assertRaises(ValueError):
                uc.parse_tone(bad)

    def test_check_makes_non_ham_rx_only(self):
        # Dec 23: the radio keys on 136-174 / 400-520; outside the ham bands it's allowed, with a note
        ch, notes = uc.check({"name": "16 Distress", "rx_hz": 156_800_000, "tx_hz": 156_800_000})
        self.assertFalse(ch["rx_only"])
        self.assertTrue(uc.off_ham_tx(ch))
        self.assertIn("transmits outside the ham bands: emergency use only", notes)
        self.assertEqual(ch["name"], "16 Distres")
        self.assertEqual(len(notes), 2)
        self.assertIn("non-ham TX", uc.describe(ch))
        ch, _n = uc.check({"name": "16", "rx_hz": 156_800_000, "rx_only": True})
        self.assertFalse(uc.off_ham_tx(ch))
        ch, notes = uc.check({"name": "2M CALL", "rx_hz": 146_520_000, "tx_hz": 0})
        self.assertFalse(ch.get("rx_only"))
        self.assertEqual(ch["tx_hz"], 146_520_000)
        air, _n = uc.check({"name": "air", "rx_hz": 121_500_000})      # airband since Dec 23: AM, listen only
        self.assertTrue(air["am"] and air["rx_only"])
        with self.assertRaises(ValueError):
            uc.check({"name": "fm bcast", "rx_hz": 101_100_000})

    def test_csv_round_trip_and_marine(self):
        rows = [uc.decode(READ), uc.check({"name": "WX1", "rx_hz": 162_550_000, "rx_only": True})[0]]
        text = uc.to_csv(rows)
        back, problems = uc.from_csv(text)
        self.assertEqual(problems, [])
        self.assertEqual([b["name"] for b in back], ["OGC TEST", "WX1"])
        self.assertEqual(back[0]["tx_tone"], 23)
        self.assertEqual(back[0]["rx_tone"], 10000)
        marine = Path(__file__).with_name("docs") / "uvpro" / "us_marine_vhf_group1.csv"
        if marine.exists():
            chans, problems = uc.from_csv(marine.read_text())
            self.assertEqual(len(chans), 30)
            self.assertTrue(all(c["rx_only"] for c in chans))

    def test_csv_problems(self):
        text = "title,tx_freq,rx_freq\nOK,146520000,146520000\nBAD,,999\n"
        chans, problems = uc.from_csv(text)
        self.assertEqual(len(chans), 1)
        self.assertEqual(problems[0][0], 3)
        self.assertEqual(uc.from_csv("a,b\n1,2\n")[0], [])

    def test_split(self):
        self.assertEqual([len(x) for x in uc.split(list(range(54)), 30)], [30, 24])


class FakeRadio:
    """6 groups x 30, keeps the sign bit set on writes, like the real one."""

    def __init__(self):
        self.a, self.b = socket.socketpair()
        self.group = 0
        self.names = {0: b"", 2: b"Marine Fre"}
        self.chans = {g: [uc.empty_record(i) for i in range(30)] for g in range(6)}
        self.chans[0][0] = uc.encode(uc.check({"name": "A", "rx_hz": 146_520_000})[0], 0)
        self.writes = []
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        buf = b""
        while True:
            try:
                d = self.b.recv(4096)
            except OSError:
                return
            if not d:
                return
            buf += d
            while True:
                n = benshi.gaia_len(buf, 0)
                if not n or len(buf) < n:
                    break
                fr, buf = buf[:n], buf[n:]
                _grp, cmd, _rep, body = benshi.parse(fr)
                out = self.answer(cmd, body)
                self.b.sendall(benshi.gaia(benshi.message(cmd, out, reply=True)))

    def answer(self, cmd, body):
        if cmd == uc.GET_DEV_INFO:
            return bytes.fromhex("000601040100" "96d0681e540000")
        if cmd == benshi.GET_HT_STATUS:
            return b"\0" + benshi._put(bytes(6), 20, 6, self.group)
        if cmd == uc.SET_REGION:
            self.group = body[0]
            return b"\0"
        if cmd == uc.READ_REGION_NAME:
            return bytes([0, body[0]]) + self.names.get(body[0], b"").ljust(10, b"\0")
        if cmd == uc.WRITE_REGION_NAME:
            self.names[body[0]] = bytes(body[1:]).rstrip(b"\0")
            return b"\0"
        if cmd == benshi.READ_RF_CH:
            return b"\0" + self.chans[self.group][body[0]]
        if cmd == benshi.WRITE_RF_CH:
            rec = bytearray(body)
            rec[13] |= 0x04
            self.chans[self.group][body[0]] = bytes(rec)
            self.writes.append((self.group, body[0]))
            return bytes([0, body[0]])
        return b"\1"


class SessionTest(unittest.TestCase):
    def test_read_write_rename_and_back(self):
        r = FakeRadio()
        s = uc.Session(uc.Link(r.a)).open()
        self.assertEqual((s.groups, s.per, s.start), (6, 30, 0))
        self.assertEqual(s.names[2], "Marine Fre")
        recs = s.read_group(3)
        self.assertEqual(r.group, 3)
        self.assertTrue(all(uc.is_empty(x) for x in recs))
        chans = [uc.check({"name": f"M{i}", "rx_hz": 156_000_000 + i * 25_000})[0] for i in range(24)]
        with tempfile.TemporaryDirectory() as d:
            res = s.write_group(3, chans, name="Marine 2", folder=d)
            self.assertTrue(list(Path(d).glob("group-04*.json")))
            self.assertEqual(res["problems"], [])
            self.assertEqual(res["written"], 24)
            again = s.write_group(3, chans, folder=d)      # nothing changes the second time
            self.assertEqual(again["written"], 0)
            g, name, back = uc.load_backup(next(Path(d).glob("group-04*.json")))
            self.assertEqual(g, 3)
        self.assertEqual(s.names[3], "Marine 2")
        self.assertEqual(uc.decode(r.chans[3][23])["name"], "M23")
        self.assertTrue(all(w[0] == 3 for w in r.writes))
        self.assertTrue(r.chans[3][23][13] & 0x04)
        s.finish()
        self.assertEqual(r.group, 0)                       # back where it started

    def test_rejects_odd_radio(self):
        r = FakeRadio()
        r.answer = lambda cmd, body: b"\1"
        with self.assertRaises((uc.Refused, TimeoutError)):
            uc.Session(uc.Link(r.a, timeout=0.5)).open()



class SharedLinkTest(unittest.TestCase):
    """Dec 17: the editor over the link VHF already has (benshi.UvPro), not a second connection."""

    def shared(self):
        r = FakeRadio()
        up = benshi.UvPro(r.a.sendall, timeout=1.0)

        def reader():
            buf = b""
            while True:
                try:
                    d = r.a.recv(4096)
                except OSError:
                    return
                if not d:
                    return
                buf += d
                while True:
                    n = benshi.gaia_len(buf, 0)
                    if not n or len(buf) < n:
                        break
                    up.feed(buf[:n])
                    buf = buf[n:]
        threading.Thread(target=reader, daemon=True).start()
        return r, up

    def test_session_over_the_shared_link(self):
        r, up = self.shared()
        s = uc.Session(uc.SharedLink(up)).open()
        self.assertEqual((s.groups, s.per), (6, 30))
        self.assertEqual(s.names[2], "Marine Fre")
        s.read_group(4)
        self.assertEqual(r.group, 4)
        s.finish()
        self.assertEqual(r.group, 0)
        self.assertEqual(up.ask(benshi.GET_HT_STATUS)[0], 0)

    def test_a_reply_for_another_slot_is_asked_again(self):
        answers = [bytes([0, 5]), bytes([0, 7])]
        up = type("U", (), {"ask": lambda self, c, b=b"": answers.pop(0)})()
        got = uc.SharedLink(up).ask(benshi.READ_RF_CH, b"\x07", match=lambda d: d[1] == 7)
        self.assertEqual(got, bytes([0, 7]))


if __name__ == "__main__":
    unittest.main()
