"""mercury_status: the WebSocket client against a fake Mercury, and what the fields mean."""
import base64
import hashlib
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest

import mercury_status as ms


def status(**kw):
    d = {"type": "status", "bitrate": 0, "snr": 0.0, "user_callsign": "AG7JC-4", "dest_callsign": "",
         "sync": False, "direction": "rx", "client_tcp_connected": True, "bytes_transmitted": 0,
         "bytes_received": 0, "tx_gain_db": 0.0, "tx_peak_dbfs": -120.0, "waterfall": True, "audio_ok": True,
         "audio_error": "", "arq_tx_mode": "", "arq_rx_mode": "", "radio_frequency_hz": 14105000,
         "radio_frequency_age_ms": 800, "peer_snr": -99.9, "peer_snr_valid": False, "peer_hears_mode": "",
         "freq_offset_hz": None, "freq_offset_age_ms": None, "listen_mode": 12, "listen_mode_name": "DATAC3",
         "busy": "", "broadcast": {"state": "idle", "cycle": 0, "cycles_total": 0, "frames_sent": 0},
         "hl2": None, "peer_snr_age_ms": None}
    d.update(kw)
    return d


def frame(op, payload, fin=True):
    n = len(payload)
    head = bytes([(0x80 if fin else 0) | op])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload                       # server frames are never masked


class FakeMercury:
    """Speaks the server side of RFC 6455 like Mercury: status JSON, a binary waterfall, pings."""

    def __init__(self, messages):
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.messages = messages
        self.got = []           # frames the client sent us: (op, masked?, payload)
        self.conns = 0
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            self.conns += 1
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        try:
            req = b""
            while b"\r\n\r\n" not in req:
                req += c.recv(1024)
            key = next(ln.split(b":", 1)[1].strip() for ln in req.split(b"\r\n")
                       if ln.lower().startswith(b"sec-websocket-key:"))
            acc = base64.b64encode(hashlib.sha1(key + ms.GUID.encode()).digest())
            c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      b"Sec-WebSocket-Accept: " + acc + b"\r\n\r\n")
            c.sendall(frame(0x9, b"hi"))                                  # a ping: expect a masked pong
            c.sendall(frame(0x2, b"YRCM" + bytes(8 + 4096)))              # waterfall: must be ignored
            for m in self.messages:
                body = json.dumps(m).encode()
                half = len(body) // 2                                     # fragmented, like a big message can be
                c.sendall(frame(0x1, body[:half], fin=False) + frame(0x0, body[half:]))
                time.sleep(0.05)
            c.settimeout(2)
            data = c.recv(1024)
            while data:
                op, masked = data[0] & 0x0F, bool(data[1] & 0x80)
                n = data[1] & 0x7F
                mask, pl = data[2:6], data[6:6 + n]
                self.got.append((op, masked, bytes(b ^ mask[i % 4] for i, b in enumerate(pl))))
                data = data[6 + n:] or c.recv(1024)
        except OSError:
            pass

    def close(self):
        try:
            self.srv.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.srv.close()


class Client(unittest.TestCase):
    def test_reads_status_ignores_waterfall_answers_ping(self):
        srv = FakeMercury([status(snr=3.0), status(sync=True, snr=7.5, dest_callsign="AG7JC", busy="arq",
                                                   peer_snr=4, peer_snr_valid=True, peer_hears_mode="DATAC3")])
        self.addCleanup(srv.close)
        c = ms.StatusClient(srv.port)
        c.start()
        self.addCleanup(c.stop)
        st = None
        for _ in range(60):
            st = c.latest()
            if st and st.get("sync"):
                break
            time.sleep(0.05)
        self.assertTrue(st and st["sync"])
        self.assertEqual(st["peer_hears_mode"], "DATAC3")
        self.assertTrue(c.connected)
        time.sleep(0.2)
        pongs = [g for g in srv.got if g[0] == 0xA]
        self.assertTrue(pongs, srv.got)
        self.assertTrue(all(m for _op, m, _p in srv.got))                 # every client frame masked
        self.assertEqual(pongs[0][2], b"hi")
        self.assertFalse([g for g in srv.got if g[0] in (0x1, 0x2)])     # no command unless asked
        self.assertTrue(c.set_tx_gain(-13))                              # Dec 28: TX gain, live
        for _ in range(40):
            cmds = [g for g in srv.got if g[0] == 0x1]
            if cmds:
                break
            time.sleep(0.05)
        self.assertEqual(json.loads(cmds[0][2]), {"command": "set_tx_gain", "value": "-13.0"})
        self.assertTrue(cmds[0][1])                                       # masked

    def test_stale_and_stop(self):
        c = ms.StatusClient(1)
        c.feed(json.dumps(status(snr=5.0)), now=100.0)
        self.assertEqual(c.latest(now=101.0)["snr"], 5.0)
        self.assertIsNone(c.latest(now=100.0 + ms.STALE_S + 0.1))
        c.feed("not json")
        c.feed(json.dumps({"type": "history"}))
        c.stop()
        self.assertIsNone(c.latest())
        self.assertFalse(c.set_tx_gain(-13))                             # not connected: not sent

    def test_nobody_listening_keeps_trying_quietly(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        c = ms.StatusClient(port)
        c.start()
        time.sleep(0.3)
        self.assertTrue(c.running)
        self.assertIsNone(c.latest())
        c.stop()

    def test_bad_handshake_is_refused(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def serve():
            cl, _ = srv.accept()
            cl.recv(1024)
            cl.sendall(b"HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: wrong\r\n\r\n"
                       + frame(0x1, json.dumps(status()).encode()))
            time.sleep(0.5)
            cl.close()
        threading.Thread(target=serve, daemon=True).start()
        c = ms.StatusClient(port)
        c.start()
        time.sleep(0.3)
        self.assertIsNone(c.latest())
        c.stop()
        srv.close()


class Port(unittest.TestCase):
    def test_port(self):
        self.assertEqual(ms.ui_port(["mercury", "-G", "-U", "10123"]), 10123)
        self.assertEqual(ms.ui_port(["mercury", "-G"]), 10000)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "mercury.ini")
            with open(p, "w") as f:
                f.write("[main]\nui_enabled = true\nui_port = 10050 ; a comment\n[crypto]\nmode = off\n")
            self.assertEqual(ms.ui_port(["mercury"], p), 10050)
            self.assertEqual(ms.ui_port(["mercury", "-U", "10001"], p), 10001)    # the command line wins
            with open(p, "w") as f:
                f.write("garbage without a section\n")
            self.assertEqual(ms.ui_port([], p), 10000)


class Meaning(unittest.TestCase):
    def test_link_both_ways(self):
        lk = ms.link(status(sync=True, busy="arq", snr=6.4, peer_snr=-3, peer_snr_valid=True,
                            peer_hears_mode="MFSK2K", arq_tx_mode="DATAC4", arq_rx_mode="DATAC3", bitrate=640))
        self.assertEqual((lk["we"], lk["they"], lk["they_mode"], lk["bps"]), (6.4, -3, "MFSK2K", 640))
        self.assertEqual(ms.colour(lk["we"]), "orange")
        self.assertEqual(ms.colour(lk["they"]), "red")
        self.assertEqual(ms.colour(9), "green")
        self.assertEqual(ms.db_text(lk["they"]), "-3 dB")

    def test_outside_a_session(self):
        lk = ms.link(status(snr=12.0, arq_tx_mode="DATAC15", arq_rx_mode="DATAC3", bitrate=300))
        self.assertIsNone(lk["we"])                     # Mercury keeps the last SNR: not a reading now
        self.assertEqual((lk["tx_mode"], lk["rx_mode"], lk["bps"]), ("", "", None))   # its idle modes, not a link
        self.assertIsNone(lk["they"])                   # -99.9 sentinel, not valid
        self.assertIsNone(ms.link(None))

    def test_report_range_ends(self):
        lk = ms.link(status(sync=True, peer_snr=-24, peer_snr_valid=True))
        self.assertEqual(ms.db_text(lk["they"], lk["they_edge"]), "≤-24 dB")
        lk = ms.link(status(sync=True, peer_snr=38, peer_snr_valid=True))
        self.assertEqual(ms.db_text(lk["they"], lk["they_edge"]), "≥+38 dB")

    def test_one_way(self):
        self.assertEqual(ms.one_way(ms.link(status(sync=True, snr=10, peer_snr=-15, peer_snr_valid=True))),
                         "they barely hear us")
        self.assertEqual(ms.one_way(ms.link(status(sync=True, snr=-14, peer_snr=6, peer_snr_valid=True))),
                         "we barely hear them")
        self.assertIsNone(ms.one_way(ms.link(status(sync=True, snr=10))))      # not reported yet
        self.assertIsNone(ms.one_way(ms.link(status(sync=True, snr=4, peer_snr=2, peer_snr_valid=True))))

    def test_freq_audio_peak_offset(self):
        self.assertEqual(ms.freq(status()), (14105000, 0.8))
        self.assertEqual(ms.freq(status(radio_frequency_hz=None)), (None, None))
        self.assertEqual(ms.audio(status()), (True, ""))
        self.assertEqual(ms.audio(status(audio_ok=False, audio_error="capture: no audio")),
                         (False, "capture: no audio"))
        self.assertEqual(ms.audio({}), (None, ""))
        self.assertIsNone(ms.tx_peak(status()))                                  # never sent yet
        self.assertEqual(ms.tx_peak(status(tx_peak_dbfs=-7.53)), -7.5)
        self.assertEqual(ms.tx_level(-7.5)[0], "green")
        self.assertEqual(ms.tx_level(-0.1)[0], "red")
        self.assertEqual(ms.tx_level(-2.0)[0], "orange")
        self.assertEqual(ms.tx_level(-35.0)[0], "orange")
        self.assertIsNone(ms.tx_level(None))
        self.assertEqual(ms.foff(status(freq_offset_hz=-41.6, freq_offset_age_ms=5000)), -42)
        self.assertIsNone(ms.foff(status(freq_offset_hz=-41.6, freq_offset_age_ms=600000)))
        self.assertIsNone(ms.foff(status()))

    def test_progress_counts_from_link_up(self):
        p = ms.Progress()
        self.assertIsNone(p.update(status(bytes_transmitted=5000)))           # no session
        a = p.update(status(sync=True, busy="arq", bytes_transmitted=5000, bytes_received=100,
                            direction="tx", dest_callsign="AG7JC"))
        self.assertEqual((a["tx"], a["rx"], a["dir"], a["peer"]), (0, 0, "tx", "AG7JC"))
        b = p.update(status(sync=True, busy="arq", bytes_transmitted=6260, bytes_received=340))
        self.assertEqual((b["tx"], b["rx"]), (1260, 240))
        self.assertEqual(ms.progress_text(b), "↑1.3 kB ↓240 B")
        c = p.update(status(sync=True, busy="arq", bytes_transmitted=20, bytes_received=0))   # counters reset
        self.assertEqual((c["tx"], c["rx"]), (0, 0))
        self.assertIsNone(p.update(status()))
        self.assertEqual(ms.progress_text(None), "")


if __name__ == "__main__":
    unittest.main()
