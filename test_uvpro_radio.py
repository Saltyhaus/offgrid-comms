"""Dec 16: the UV-PRO's own command frames go to a private socket beside the KISS link
(so OffGrid can talk to the radio in APRS and in MESH), change notices, battery, power,
and dual watch / scan off while OffGrid has the radio."""
import os
import socket
import tempfile
import threading
import time
import unittest

import benshi
import tnc_rfcomm

SETTINGS_DUAL = bytes.fromhex("c0 12 a6 06 5c 00 3c 80 a6 f0 00 00 00 00 00 78 00 00 00 00 00 00 00 00 00 00")
SETTINGS_NODUAL = bytes.fromhex("c0 02 a6 06 5c 00 3c 80 a6 f0 00 00 00 00 00 78 00 00 00 00 00 00 00 00 00 00")
VFO_EVENT = bytes.fromhex("fc 08 a0 54 08 08 a0 54 08 00 00 00 00 14 00 00 00 00 00 00 00 00 00 00 00")


def g(cmd, body=b"", reply=True):
    return benshi.gaia(benshi.message(cmd, body, reply=reply))


class Split(unittest.TestCase):
    def test_commands_out_kiss_untouched(self):
        sp = tnc_rfcomm.Splitter()
        kiss = b"\xc0\x00abc\xff\x01xyz\xc0"                 # 0xFF 0x01 inside a KISS frame stays
        cmd = g(20, b"\x00\x84\xa1\x00\x00")
        out, frames = sp.feed(kiss + cmd + b"\xc0\x00q\xc0")
        self.assertEqual(out, kiss + b"\xc0\x00q\xc0")
        self.assertEqual(frames, [cmd])

    def test_command_split_across_reads(self):
        sp = tnc_rfcomm.Splitter()
        cmd = g(5, b"\x00\x00\x04\x58")
        out1, f1 = sp.feed(cmd[:3])
        out2, f2 = sp.feed(cmd[3:])
        self.assertEqual((out1, f1, out2, f2), (b"", [], b"", [cmd]))

    def test_gate_waits_for_the_end_of_a_frame(self):
        gt = tnc_rfcomm.Gate()
        gt.feed(b"\xc0\x00hal")
        self.assertFalse(gt.between())
        gt.feed(b"f\xc0")
        self.assertTrue(gt.between())


class Bridge(unittest.TestCase):
    def test_ctl_socket_both_ways(self):
        d = tempfile.mkdtemp()
        ctl, link = os.path.join(d, "ctl"), os.path.join(d, "kiss")
        radio, ours = socket.socketpair()
        stop = []
        th = threading.Thread(target=tnc_rfcomm.bridge, args=(ours, link),
                              kwargs={"stop": lambda: bool(stop), "ctl": ctl}, daemon=True)
        th.start()
        for _ in range(50):
            if os.path.exists(ctl):
                break
            time.sleep(0.05)
        self.assertEqual(os.stat(ctl).st_mode & 0o077, 0)                    # only this user
        got = []
        c = benshi.CtlLink(ctl, got.append)
        time.sleep(0.2)
        radio.sendall(b"\xc0\x00pkt\xc0" + g(20, b"\x00\x80"))
        c.send(g(20, reply=False))
        radio.settimeout(2)
        self.assertEqual(radio.recv(100), g(20, reply=False))
        for _ in range(40):
            if got:
                break
            time.sleep(0.05)
        self.assertEqual(got, [g(20, b"\x00\x80")])
        fd = os.open(os.path.realpath(link), os.O_RDONLY | os.O_NONBLOCK)
        time.sleep(0.1)
        self.assertEqual(os.read(fd, 100), b"\xc0\x00pkt\xc0")     # KISS only on the link
        os.close(fd)
        stop.append(1)
        c.close()
        th.join(3)
        self.assertFalse(os.path.exists(ctl))


class BridgeHold(unittest.TestCase):
    """Dec 17: on a net, the bridge holds the computer's KISS frames; commands still go."""

    def test_hold_then_release(self):
        d = tempfile.mkdtemp()
        ctl, link = os.path.join(d, "ctl"), os.path.join(d, "kiss")
        radio, ours = socket.socketpair()
        stop = []
        th = threading.Thread(target=tnc_rfcomm.bridge, args=(ours, link),
                              kwargs={"stop": lambda: bool(stop), "ctl": ctl}, daemon=True)
        th.start()
        for _ in range(50):
            if os.path.exists(ctl):
                break
            time.sleep(0.05)
        c = benshi.CtlLink(ctl, lambda f: None)
        time.sleep(0.2)
        fd = os.open(os.path.realpath(link), os.O_WRONLY)
        radio.settimeout(0.6)
        c.hold_tx(True)
        time.sleep(0.2)
        os.write(fd, b"\xc0\x00beacon\xc0")                       # APRS sends while held...
        with self.assertRaises(socket.timeout):
            radio.recv(100)                                          # ...nothing reaches the radio
        c.send(g(20, reply=False))                                   # a command still goes
        self.assertEqual(radio.recv(100), g(20, reply=False))
        c.hold_tx(False)
        time.sleep(0.2)
        os.write(fd, b"\xc0\x00msg\xc0")
        self.assertEqual(radio.recv(100), b"\xc0\x00msg\xc0")         # released: through again
        os.close(fd)
        stop.append(1)
        c.close()
        th.join(3)


class BridgeNobodyReading(unittest.TestCase):
    """Dec 17: a link kept for a net with VHF off -- nothing reads the KISS side. Heard packets are
    dropped once the pseudo-terminal is full; the radio's commands keep working."""

    def test_no_stall(self):
        d = tempfile.mkdtemp()
        ctl, link = os.path.join(d, "ctl"), os.path.join(d, "kiss")
        radio, ours = socket.socketpair()
        stop = []
        th = threading.Thread(target=tnc_rfcomm.bridge, args=(ours, link),
                              kwargs={"stop": lambda: bool(stop), "ctl": ctl}, daemon=True)
        th.start()
        for _ in range(50):
            if os.path.exists(ctl):
                break
            time.sleep(0.05)
        got = []
        c = benshi.CtlLink(ctl, got.append)
        time.sleep(0.2)
        frame = b"\xc0\x00" + b"x" * 200 + b"\xc0"
        for _ in range(400):                                   # ~80 KB heard, nobody reading
            radio.sendall(frame)
        radio.sendall(g(20, b"\x00\x80"))
        for _ in range(60):
            if got:
                break
            time.sleep(0.05)
        self.assertEqual(got, [g(20, b"\x00\x80")])           # the radio's reply still came through
        c.send(g(20, reply=False))
        radio.settimeout(2)
        self.assertEqual(radio.recv(100), g(20, reply=False))
        stop.append(1)
        c.close()
        th.join(3)


BSS_ON = bytes.fromhex("00 18 08 24") + bytes(34) + bytes.fromhex("2f 24") + bytes(10)


class Bss(unittest.TestCase):
    """The radio's own location sharing, from the Dec 16 probe: on = 08 24, off = 00 00."""

    def test_decode(self):
        d = benshi.decode_bss(b"\x00" + BSS_ON)
        self.assertEqual((d["on"], d["every_s"], d["aprs"], d["symbol"], d["call"]), (True, 360, False, "/$", ""))

    def test_off_and_on_touch_only_the_sharing(self):
        off = benshi.with_loc(BSS_ON, False)
        self.assertEqual(off[:4], bytes.fromhex("00 18 00 00"))
        self.assertEqual(off[4:], BSS_ON[4:])
        self.assertEqual(benshi.with_loc(off, True), BSS_ON)
        self.assertEqual(benshi.with_loc(off, True, every10=60)[3], 60)


class Gps(unittest.TestCase):
    """GET_POSITION on Dec 16: 19 bytes, status 0, the last fix (about 20 min old, not locked)."""

    def body(self, lat, lon, t, acc=43):
        enc = lambda d: (int(round(d * 30000)) & 0xFFFFFF).to_bytes(3, "big")     # noqa: E731
        return (b"\x00" + enc(lat) + enc(lon) + (28).to_bytes(2, "big") + (2).to_bytes(2, "big") + bytes(2)
                + t.to_bytes(4, "big") + acc.to_bytes(2, "big"))

    def test_decode_and_age(self):
        p = benshi.decode_position(self.body(32.7, -117.2, 1_766_000_000), now=1_766_001_200)
        self.assertAlmostEqual(p["lat"], 32.7, places=4)
        self.assertAlmostEqual(p["lon"], -117.2, places=4)
        self.assertEqual((p["alt_m"], p["acc"], p["age_s"]), (28, 43, 1200))

    def test_no_answer_or_empty(self):
        self.assertIsNone(benshi.decode_position(b"\x01"))
        self.assertIsNone(benshi.decode_position(self.body(0, 0, 0)))


class Fake:
    """A UV-PRO answering over UvPro.feed."""
    def __init__(self, settings=SETTINGS_DUAL, rec=VFO_EVENT):
        self.settings, self.rec, self.writes = settings, rec, []
        self.up = benshi.UvPro(self.send, timeout=1)

    def send(self, frame):
        group, c, reply, body = benshi.parse(frame)
        out = None
        if c == benshi.READ_SETTINGS:
            out = b"\x00" + self.settings
        elif c == benshi.WRITE_SETTINGS:
            self.writes.append(("settings", body))
            self.settings = body
            out = b"\x00"
        elif c == benshi.GET_HT_STATUS:
            out = bytes.fromhex("00 80 c1 00 bc 00 fc")
        elif c == benshi.READ_RF_CH:
            out = b"\x00" + self.rec
        elif c == benshi.WRITE_RF_CH:
            self.writes.append(("rf", body))
            self.rec = body
            out = b"\x00"
        elif c == benshi.READ_STATUS:
            out = b"\x00\x00\x04\x58" if body[1] == 4 else b"\x00\x00\x02\x1f\x53"
        elif c == benshi.REGISTER_NOTIFICATION:
            out = b"\x05"
        if out is not None:
            threading.Timer(0.01, self.up.feed, args=(g(c, out),)).start()


class Radio(unittest.TestCase):
    def test_watch_off_and_back(self):
        f = Fake()
        self.assertEqual(f.up.settings_full()["dual"], 1)
        se = f.up.set_watch(0, 0)
        self.assertEqual((se["dual"], se["scan"]), (0, 0))
        self.assertEqual(f.settings, SETTINGS_NODUAL)                  # only the dual watch bits moved
        self.assertEqual(f.up.set_watch(1, 0)["dual"], 1)
        self.assertEqual(f.settings, SETTINGS_DUAL)

    def test_battery(self):
        self.assertEqual(Fake().up.battery(), (88, 8.02))

    def test_power_on_the_vfo(self):
        f = Fake(settings=SETTINGS_NODUAL)
        self.assertEqual(benshi.power_of(VFO_EVENT), "L")
        ch = f.up.set_power("H")
        self.assertEqual(ch["power"], "H")
        rec = f.writes[-1][1]
        self.assertEqual(benshi._get(rec, benshi.TX_FREQ_BIT, 30), 144725000)    # frequency untouched
        self.assertEqual(f.up.set_power("M")["power"], "M")

    def test_power_refused_on_a_memory(self):
        mem = benshi._put(VFO_EVENT, 0, 8, 11)
        f = Fake(settings=benshi._put(SETTINGS_NODUAL, 0, 4, 11), rec=mem)
        with self.assertRaises(benshi.Refused):
            f.up.set_power("H")
        self.assertEqual(f.writes, [])

    def test_change_notice_goes_to_on_event(self):
        seen = []
        up = benshi.UvPro(lambda d: None, on_event=lambda k, b: seen.append((k, b)))
        up.feed(g(benshi.EVENT_NOTIFICATION, bytes([benshi.EV_CHANNEL]) + VFO_EVENT, reply=False))
        self.assertEqual(seen[0][0], benshi.EV_CHANNEL)
        ch = benshi.decode_channel(seen[0][1])
        self.assertEqual((ch["id"], ch["rx_hz"], ch["power"]), (252, 144725000, "L"))

    def test_notify(self):
        self.assertTrue(Fake().up.notify())




class GpsOffer(unittest.TestCase):
    """Dec 16: the 30 s check offered the radio's GPS again while the first box was still open."""

    def test_asks_once(self):
        import types
        import page_vhf
        asked = []
        w = types.SimpleNamespace(cfg={}, systems=types.SimpleNamespace(gps={"fix": 0}),
                                  anytone=types.SimpleNamespace(name="UV-PRO"),
                                  uvpro_gps=lambda: {"lat": 1, "lon": 2},
                                  ask=lambda *a, **k: asked.append(a[0]))
        offer = page_vhf.VhfMixin._uvpro_gps_offer if hasattr(page_vhf, "VhfMixin") else None
        if offer is None:
            self.skipTest("mixin name")
        for _ in range(4):
            offer(w)
        self.assertEqual(len(asked), 1)


if __name__ == "__main__":
    unittest.main()
