"""Set drive (Dec 26): Mercury's TUNE tone over its control port, against a
stand-in Mercury on a local socket; the TX gain suggestion; lighter listening."""
import socket
import threading
import unittest

import mercury_tune as mt
import process_manager as pm


class FakeMercury:
    """Answers TUNE like Mercury's control port: OK, or WRONG when 'linked'. Lines
    Mercury sends by itself (PTT ON) come before the answer."""

    def __init__(self, linked=False, drop_after=None, like_1929=False):
        self.linked, self.drop_after = linked, drop_after
        self.like_1929, self.tuning = like_1929, False   # 1.9.29: TUNE refused while its own tone is on
        self.got = []
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def _client(self, c):
        buf = b""
        with c:
            while True:
                try:
                    d = c.recv(64)
                except OSError:
                    return
                if not d:
                    return
                buf += d
                while b"\r" in buf:
                    line, buf = buf.split(b"\r", 1)
                    cmd = line.decode()
                    self.got.append(cmd)
                    if self.drop_after is not None and len(self.got) >= self.drop_after:
                        self.drop_after = None
                        return                       # the connection breaks before answering
                    if cmd.startswith("TUNE") and cmd != "TUNE OFF" and (
                            self.linked or (self.like_1929 and self.tuning)):
                        c.sendall(b"WRONG\r")
                    elif cmd == "TUNE OFF":
                        self.tuning = False
                        c.sendall(b"PTT OFF\rOK\r")
                    else:
                        self.tuning = True
                        c.sendall(b"PTT ON\rOK\r")

    def close(self):
        try:
            self.srv.shutdown(socket.SHUT_RDWR)       # wakes the accept() thread
        except OSError:
            pass
        self.srv.close()


class Tone(unittest.TestCase):
    def setUp(self):
        self.m = FakeMercury()
        self.addCleanup(self.m.close)

    def test_start_change_and_stop(self):
        t = mt.Tuner(self.m.port)
        self.assertEqual(t.start(-15), (True, "Tone at -15 dBFS"))
        self.assertTrue(t.start(-12)[0])                  # a new level on the same connection
        self.assertEqual(t.level, -12)
        self.assertEqual(t.stop(), (True, "Tone off"))
        self.assertEqual(self.m.got, ["TUNE -15", "TUNE -12", "TUNE OFF"])
        self.assertIsNone(t.sock)
        self.assertIsNone(t.started)

    def test_levels_are_kept_in_range(self):
        t = mt.Tuner(self.m.port)
        t.start(-90)
        t.start(5)
        t.start("junk")
        t.stop()
        self.assertEqual(self.m.got[:3], ["TUNE -40", "TUNE 0", f"TUNE {mt.DEFAULT_LEVEL}"])

    def test_refused_with_a_link_up(self):
        m = FakeMercury(linked=True)
        self.addCleanup(m.close)
        t = mt.Tuner(m.port)
        ok, msg = t.start(-15)
        self.assertFalse(ok)
        self.assertIn("a link is up", msg)
        self.assertIsNone(t.started)

    def test_stop_reconnects_when_the_connection_broke(self):
        """A dropped socket doesn't stop Mercury's tone, so TUNE OFF goes on a new one."""
        m = FakeMercury(drop_after=2)                     # breaks as the first TUNE OFF arrives
        self.addCleanup(m.close)
        t = mt.Tuner(m.port)
        self.assertTrue(t.start(-15)[0])
        self.assertTrue(t.stop()[0])
        self.assertEqual(m.got, ["TUNE -15", "TUNE OFF", "TUNE OFF"])

    def test_no_mercury(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()                                         # nothing listens there
        t = mt.Tuner(port, timeout=0.5)
        ok, msg = t.start(-15)
        self.assertFalse(ok)
        self.assertIn("control port", msg)
        ok, msg = t.stop()
        self.assertFalse(ok)
        self.assertIn("stops by itself", msg)

    def test_relevel_on_1929_rekeys(self):
        """Dec 28: Mercury 1.9.29 refused every TUNE <level> while the tone was on."""
        m = FakeMercury(like_1929=True)
        self.addCleanup(m.close)
        t = mt.Tuner(m.port)
        self.assertTrue(t.start(-15)[0])
        ok, msg = t.relevel(-12, pause=0)
        self.assertTrue(ok)
        self.assertIn("re-keyed", msg)
        self.assertEqual(t.level, -12)
        self.assertEqual(m.got, ["TUNE -15", "TUNE -12", "TUNE OFF", "TUNE -12"])
        t.stop()

    def test_relevel_when_mercury_allows_it(self):
        t = mt.Tuner(self.m.port)
        t.start(-15)
        self.assertEqual(t.relevel(-12, pause=0), (True, "Tone at -12 dBFS"))
        self.assertEqual(self.m.got, ["TUNE -15", "TUNE -12"])
        t.stop()

    def test_time_left(self):
        t = mt.Tuner(self.m.port)
        self.assertEqual(t.left_s(), 0)
        t.started = 100.0
        self.assertEqual(t.left_s(now=110.0), 50)
        self.assertEqual(t.left_s(now=200.0), 0)


class Gain(unittest.TestCase):
    def test_puts_data_peaks_where_alc_starts(self):
        # TX-500 today: -8 dB, data peaked at -6 dBFS; ALC starts with the tone at -12
        self.assertEqual(mt.suggest_gain(-8.0, -12, -6.0), -14.0)
        self.assertEqual(mt.suggest_gain(None, -10, -4.3), -5.5)     # Mercury's default 0 dB; halves

    def test_limits(self):
        self.assertEqual(mt.suggest_gain(-15, -40, 0), -20.0)
        self.assertEqual(mt.suggest_gain(0, -3, -20), 0.0)           # never above 0: the modem clips

    def test_nothing_to_go_on(self):
        self.assertIsNone(mt.suggest_gain(-8, -12, None))
        self.assertIsNone(mt.suggest_gain(-8, None, -6))


class LighterListening(unittest.TestCase):
    def test_env(self):
        on = pm.mercury_env({"mercury": {"rx_acq_fold": True}}, base={"PATH": "/bin"})
        self.assertEqual(on, {"PATH": "/bin", "MERCURY_RX_ACQ_FOLD": "1"})
        off = pm.mercury_env({"mercury": {}}, base={"MERCURY_RX_ACQ_FOLD": "1"})
        self.assertEqual(off["MERCURY_RX_ACQ_FOLD"], "0")           # OffGrid's setting wins


if __name__ == "__main__":
    unittest.main()
