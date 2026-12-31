"""The Net (Dec 26): Mercury's broadcast chat, byte for byte as Mercury's GUI
(gui_interface/mercury-client), beacons as Mercury's gw_beacon.c, and when it
runs and may send."""
import socket
import tempfile
import threading
import time
import unittest

import net
import net_app


class Kiss(unittest.TestCase):
    def test_round_trip_with_escapes(self):
        payload = bytes([1, net.FEND, 2, net.FESC, 3])
        frame = net.kiss(0x00, payload)
        self.assertEqual(frame[0], net.FEND)
        self.assertNotIn(net.FEND, frame[1:-1])
        r = net.KissReader()
        self.assertEqual(r.feed(frame[:4]) + r.feed(frame[4:]), [(0x00, payload)])

    def test_back_to_back_and_noise(self):
        r = net.KissReader()
        got = r.feed(b"junk" + net.kiss(1, b"a") + net.kiss(3, b"bc"))
        self.assertEqual(got, [(1, b"a"), (3, b"bc")])


class ChatLines(unittest.TestCase):
    def test_line_is_mercury_guis(self):
        # client.go SendBroadcast: fmt.Sprintf("%s: %s\n", MyCallsign, msg), KISS cmd 0x00
        self.assertEqual(net.line_bytes("AG7JC-3", "QRV on 7.104"), b"AG7JC-3: QRV on 7.104\n")
        self.assertEqual(net.kiss(net.CMD_MESSAGE, net.line_bytes("AG7JC-3", "hi")),
                         b"\xc0\x00AG7JC-3: hi\n\xc0")

    def test_limit_is_mercury_guis(self):
        # client.go BroadcastChatLimit: DATAC3 (126 B) as "N2CALL-3" -> 112, DATAC4 (54 B) -> 40
        self.assertEqual(net.limit("N2CALL-3"), 112)
        self.assertEqual(net.limit("N2CALL-3", frame=54), 40)
        self.assertEqual(net.limit("AG7JC-3"), 113)
        self.assertTrue(net.fits("AG7JC-3", "x" * 113))
        self.assertFalse(net.fits("AG7JC-3", "x" * 114))

    def test_one_line_only(self):
        self.assertEqual(net.clean_text("two\nlines  here "), "two lines here")

    def test_received_lines(self):
        ln = net.Lines()
        self.assertEqual(ln.push(b"N7CAL"), [])
        self.assertEqual(ln.push(b"L: good morning\n\x00\x00"), ["N7CALL: good morning"])
        self.assertEqual(ln.push(b"N1CALL: a\nN1CALL: b\n"), ["N1CALL: a", "N1CALL: b"])
        self.assertEqual(net.parse_line("N7CALL: good morning"), ("N7CALL", "good morning"))
        self.assertEqual(net.parse_line("no callsign here"), (None, "no callsign here"))
        self.assertEqual(net.parse_line("not a call: x"), (None, "not a call: x"))


class Beacons(unittest.TestCase):
    # built by Mercury's own gw_beacon_build (compiled against modem/gw_beacon.c, Dec 26)
    MERCURY = {("AG7JC-3", 7104000, "DM12", 2300, 4): "e299498c7e1d0000666c00d51912",
               ("AG7JC", 0, "", 2300, 4): "e299c97f00000000000000000012",
               ("KX3-9", 14105000, "RR99", 500, 9): "e24b21a3050000a839d700907e25"}

    def test_same_bytes_as_mercury(self):
        for (call, hz, grid, bw, svc), hx in self.MERCURY.items():
            self.assertEqual(net.beacon(call, hz, grid, bw, svc).hex(), hx, call)

    def test_read_back(self):
        m = net.station_message(bytes.fromhex(self.MERCURY[("AG7JC-3", 7104000, "DM12", 2300, 4)]))
        self.assertEqual(m, {"kind": "beacon", "call": "AG7JC-3", "freq_hz": 7104000, "grid": "DM12",
                             "bw": 2300, "service": "chat"})
        m = net.station_message(bytes.fromhex(self.MERCURY[("AG7JC", 0, "", 2300, 4)]))
        self.assertIsNone(m["grid"])
        self.assertIsNone(m["freq_hz"])

    def test_station_id(self):
        frame = bytes([net.STATION_ID]) + b"N7CALL".ljust(13, b"\x00")
        self.assertEqual(net.station_message(frame), {"kind": "id", "call": "N7CALL"})

    def test_refused(self):
        with self.assertRaises(ValueError):
            net.beacon("TOOLONGCALL1")
        with self.assertRaises(ValueError):
            net.beacon("AG7JC_3")
        self.assertIsNone(net.station_message(b"\xe0" + bytes(13)))   # a position beacon: not read here


class FakeBroadcastPort:
    """Mercury's broadcast port, as far as the Net uses it."""

    def __init__(self):
        self.got = []
        self.conns = []
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(2)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            self.conns.append(c)
            threading.Thread(target=self._read, args=(c,), daemon=True).start()

    def _read(self, c):
        r = net.KissReader()
        while True:
            try:
                d = c.recv(512)
            except OSError:
                return
            if not d:
                return
            self.got += r.feed(d)

    def push(self, data):
        for c in self.conns:
            c.sendall(data)

    def close(self):
        for c in self.conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
                c.close()
            except OSError:
                pass
        try:
            self.srv.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.srv.close()


def wait_for(cond, s=3.0):
    end = time.time() + s
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Wire(unittest.TestCase):
    def setUp(self):
        self.m = FakeBroadcastPort()
        self.addCleanup(self.m.close)
        self.events = []
        self.c = net.Client(port=self.m.port, on_event=lambda k, d: self.events.append((k, d)))
        self.c.start()
        self.addCleanup(self.c.stop)
        self.assertTrue(wait_for(lambda: self.c.connected and self.m.conns))

    def test_hears_lines_and_beacons(self):
        self.m.push(net.kiss(0x01, b"N7CALL: anyone on?\n\x00\x00"))
        self.m.push(net.kiss(0x03, net.beacon("N1CALL", 7104000)))
        self.assertTrue(wait_for(lambda: len(self.events) >= 3))
        kinds = [e for e in self.events if e[0] != "state"]
        self.assertEqual(kinds[0], ("line", ("N7CALL", "anyone on?")))
        self.assertEqual(kinds[1][0], "station")
        self.assertEqual(kinds[1][1]["call"], "N1CALL")

    def test_sends_like_mercurys_gui(self):
        self.assertEqual(self.c.say("AG7JC-3", "QRV"), (True, "sent"))
        self.assertTrue(self.c.here("AG7JC-3", freq_hz=7104000)[0])
        self.assertTrue(wait_for(lambda: len(self.m.got) == 2))
        self.assertEqual(self.m.got[0], (0x00, b"AG7JC-3: QRV\n"))
        self.assertEqual(self.m.got[1], (0x03, net.beacon("AG7JC-3", 7104000)))

    def test_too_long_never_goes(self):
        ok, msg = self.c.say("AG7JC-3", "x" * 200)
        self.assertFalse(ok)
        self.assertIn("113", msg)
        time.sleep(0.1)
        self.assertEqual(self.m.got, [])

    def test_reconnects_when_mercury_restarts(self):
        for c in list(self.m.conns):
            c.shutdown(socket.SHUT_RDWR)                  # Mercury going away
            c.close()
        self.m.conns.clear()
        self.assertTrue(wait_for(lambda: self.m.conns and self.c.connected, s=5))


class Stack:
    def __init__(self):
        self.mercury_running = False


class W:
    def __init__(self, port):
        self.cfg = {"net": {"enabled": True, "start": "auto", "grid": False, "port": port},
                    "mercury": {"mycall": "AG7JC-3"}, "gps": {"grid": "DM12lt"}}
        self.stack = Stack()
        self._emcon = 1
        self._merc_st = {"radio_frequency_hz": 7104000}
        self.logged = []
        net_app.setup(self)
        self.net_store = net.Store(tempfile.mkdtemp())

    def _log(self, s):
        self.logged.append(s)


class Window(unittest.TestCase):
    def setUp(self):
        self.m = FakeBroadcastPort()
        self.addCleanup(self.m.close)
        self.w = W(self.m.port)
        self.addCleanup(lambda: self.w.net_client and self.w.net_client.stop())

    def tick(self):
        net_app.tick(self.w, idle_add=lambda fn, *a: fn(*a))

    def test_follows_mercury(self):
        self.tick()
        self.assertFalse(net_app.running(self.w))             # no Mercury, no Net
        self.w.stack.mercury_running = True
        self.tick()
        self.assertTrue(net_app.running(self.w))
        self.w.stack.mercury_running = False
        self.tick()
        self.assertFalse(net_app.running(self.w))

    def test_off_is_off(self):
        self.w.cfg["net"]["enabled"] = False
        self.w.stack.mercury_running = True
        self.tick()
        self.assertFalse(net_app.running(self.w))

    def test_by_hand(self):
        self.w.cfg["net"]["start"] = "manual"
        self.w.stack.mercury_running = True
        self.tick()
        self.assertFalse(net_app.running(self.w))
        self.w._net_want = True
        self.tick()
        self.assertTrue(net_app.running(self.w))
        self.w.stack.mercury_running = False                  # HF stops: the Start is over
        self.tick()
        self.assertIsNone(self.w._net_want)
        self.w.stack.mercury_running = True
        self.tick()
        self.assertFalse(net_app.running(self.w))

    def _on(self):
        self.w.stack.mercury_running = True
        self.tick()
        self.assertTrue(wait_for(lambda: self.w.net_client.connected))

    def test_send_and_here(self):
        self._on()
        self.assertTrue(net_app.send(self.w, "QRV  on\n7.104")[0])
        ok, msg = net_app.here(self.w)
        self.assertTrue(ok, msg)
        self.assertTrue(wait_for(lambda: len(self.m.got) == 2))
        self.assertEqual(self.m.got[0], (0, b"AG7JC-3: QRV on 7.104\n"))
        b = net.station_message(self.m.got[1][1])
        self.assertEqual((b["call"], b["freq_hz"], b["grid"]), ("AG7JC-3", 7104000, None))   # no grid: off
        self.assertEqual([it["dir"] for it in self.w.net_store.lines], ["out", "out"])

    def test_grid_only_when_set(self):
        self.w.cfg["net"]["grid"] = True
        self._on()
        self.assertTrue(net_app.here(self.w)[0])
        self.assertTrue(wait_for(lambda: self.m.got))
        self.assertEqual(net.station_message(self.m.got[0][1])["grid"], "DM12")      # four characters

    def test_emcon_and_links_stop_sending(self):
        self._on()
        self.w._emcon = 4
        ok, msg = net_app.send(self.w, "hi")
        self.assertFalse(ok)
        self.assertIn("EMCON 4", msg)
        self.assertFalse(net_app.here(self.w)[0])
        self.w._emcon = 3
        self.w._merc_st = {"sync": True}                      # a link is up
        ok, msg = net_app.send(self.w, "hi")
        self.assertFalse(ok)
        self.assertIn("link is up", msg)
        time.sleep(0.1)
        self.assertEqual(self.m.got, [])

    def test_heard(self):
        self._on()
        self.m.push(net.kiss(0x01, b"N7CALL: anyone on?\n"))
        self.m.push(net.kiss(0x03, net.beacon("N1CALL", 7104000, "FN31")))
        self.assertTrue(wait_for(lambda: len(self.w.net_store.heard) == 2))
        st = self.w.net_store
        self.assertEqual(st.lines[-1]["call"], "N7CALL")
        self.assertEqual(st.heard["N1CALL"]["grid"], "FN31")
        self.assertEqual(st.heard["N7CALL"]["what"], "net")
        self.assertEqual(st.unread, 1)


class Kept(unittest.TestCase):
    def test_saved_and_trimmed(self):
        d = tempfile.mkdtemp()
        st = net.Store(d)
        for i in range(net.KEEP + 20):
            st.add_line("in", "N1CALL", f"line {i}")
        st.hear("OLD1", "net", now=time.time() - 8 * 86400)
        st.save()
        again = net.Store(d)
        self.assertEqual(len(again.lines), net.KEEP)
        self.assertEqual(again.lines[-1]["text"], f"line {net.KEEP + 19}")
        self.assertNotIn("OLD1", again.heard)


if __name__ == "__main__":
    unittest.main()


class Addressed(unittest.TestCase):
    """Dec 27, to match HBlinkX: a line whose first word is your call is to you."""

    def test_first_word_exactly(self):
        self.assertEqual(net.addressed("AG7JC-3 copy", ["AG7JC-3", "AG7JC"]), "AG7JC-3")
        self.assertEqual(net.addressed("ag7jc-3: copy", ["AG7JC-3"]), "AG7JC-3")
        self.assertEqual(net.addressed("AG7JC copy", ["AG7JC-3", "AG7JC"]), "AG7JC")
        self.assertIsNone(net.addressed("AG7JC-2 copy", ["AG7JC-3", "AG7JC"]))   # AG7JC is not AG7JC-2
        self.assertIsNone(net.addressed("copy AG7JC-3", ["AG7JC-3"]))
        self.assertIsNone(net.addressed("", ["AG7JC-3"]))
