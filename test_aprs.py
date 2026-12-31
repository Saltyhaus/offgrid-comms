"""APRS: frames, messages and acks, positions, the store."""

import tempfile
import unittest

import aprs
import tnc


def rx(src, info, dst="APRS", path=("WIDE1-1",)):
    """A received packet as the TNC hands it over (KISS-unwrapped frame)."""
    frames, _ = tnc.kiss_frames(aprs.kiss(aprs.ax25_ui(src, dst, list(path), info)))
    return aprs.parse_frame(frames[0])


class Aprs(unittest.TestCase):
    def test_frame_round_trip(self):
        k = aprs.ui_frame("ag7jc-2", ":N7CALL   :hello{001", path="WIDE1-1,WIDE2-1")
        frames, _ = tnc.kiss_frames(k)
        p = aprs.parse_frame(frames[0])
        self.assertEqual((p["src"], p["dst"], p["path"]), ("AG7JC-2", "APZOGC", ["WIDE1-1", "WIDE2-1"]))
        self.assertEqual(aprs.parse_message(p["info"]), {"to": "N7CALL", "text": "hello", "msgid": "001"})
        with self.assertRaises(aprs.Bad):
            aprs.ui_frame("not a call", ">x")

    def test_split_and_clean(self):
        parts = aprs.split_text("word " * 30 + "end|~{")
        self.assertTrue(all(len(x) <= 67 for x in parts))
        self.assertEqual(parts[-1][-3:], "end")
        self.assertEqual(aprs.parse_message(":AG7JC-2  :ack12"), {"to": "AG7JC-2", "text": "", "msgid": None,
                                                                  "ack": "12"})
        self.assertEqual(aprs.parse_message(":AG7JC-2  :hi{AB}CD")["msgid"], "AB")

    def test_positions(self):
        p = rx("N6CALL-9", "!3242.12N/11709.50W>mobile")
        self.assertAlmostEqual(aprs.position(p)[0], 32.702, places=3)
        self.assertAlmostEqual(aprs.position(p)[1], -117.158, places=3)
        ts = rx("N6CALL", "@092345z3242.12N/11709.50W_wx")
        self.assertAlmostEqual(aprs.position(ts)[1], -117.158, places=3)
        comp = rx("N0CALL", "!/5L!!<*e7>7P[")              # spec example 49.5N 72.75W
        la, lo = aprs.position(comp)
        self.assertAlmostEqual(la, 49.5, places=2)
        self.assertAlmostEqual(lo, -72.75, places=2)
        # Mic-E: 33 25.64 N, 112 07.74 W (longitude 100+ flagged in the 5th character)
        me = rx("N7DEMO", "`(_fn\"Oj/", dst="S32UVT")
        la, lo = aprs.position(me)
        self.assertAlmostEqual(la, 33.4273, places=3)
        self.assertAlmostEqual(lo, -112.129, places=3)
        self.assertEqual(aprs.bearing((32.7, -117.1), (33.7, -117.1)), "N")
        self.assertAlmostEqual(aprs.distance_km((32.7, -117.1), (33.7, -117.1)), 111.2, places=0)

    def test_messages_acks_retries(self):
        s = aprs.Store(tempfile.mkdtemp())
        out = s.queue("n7call", "Meet at rally 2", now=1000)
        self.assertEqual(len(out), 1)
        self.assertEqual([it["tries"] for it in s.due(now=1000)], [1])
        self.assertEqual(s.due(now=1010), [])
        self.assertEqual(len(s.due(now=1031)), 1)              # retry after 30 s
        # the TNC echoing what we sent (no digipeater used): not "heard", not digipeated
        ev = s.heard_packet(rx("AG7JC-2", aprs.message_info("N7CALL", "Meet at rally 2", out[0]["msgid"]),
                               path=("WIDE1-1", "WIDE2-1")), "AG7JC-2", now=1031)
        self.assertIsNone(ev)
        self.assertNotIn("AG7JC-2", s.heard)
        self.assertEqual(out[0]["state"], "sending")
        # a digipeater repeats ours
        ev = s.heard_packet(rx("AG7JC-2", aprs.message_info("N7CALL", "Meet at rally 2", out[0]["msgid"]),
                               path=("WIDE1*",)), "AG7JC-2", now=1032)
        self.assertEqual(ev[0], "digi")
        ev = s.heard_packet(rx("N7CALL", aprs.ack_info("AG7JC-2", out[0]["msgid"])), "AG7JC-2", now=1040)
        self.assertEqual((ev[0], ev[1]["state"]), ("ack", "acked"))
        self.assertEqual(s.due(now=5000), [])
        # five tries, then failed
        o2 = s.queue("N7CALL", "anyone?", now=2000)[0]
        t = 2000
        for _ in range(6):
            s.due(now=t)
            t += 300
        self.assertEqual(o2["state"], "failed")
        self.assertEqual(s.retry(o2["id"], now=t)["state"], "sending")

    def test_incoming_acked_once(self):
        s = aprs.Store(tempfile.mkdtemp())
        p = rx("N7CALL", ":AG7JC-2  :Copy, all OK{42")
        kind, it, ack = s.heard_packet(p, "AG7JC-2", here=(32.7, -117.1), now=100)
        self.assertEqual((kind, it["text"], ack), ("message", "Copy, all OK", ":N7CALL   :ack42"))
        kind, _it, ack = s.heard_packet(p, "AG7JC-2", now=130)
        self.assertEqual((kind, ack), ("repeat", ":N7CALL   :ack42"))   # ack again, shown once
        self.assertEqual(s.conversations()[0][0], "N7CALL")
        self.assertEqual(s.conversations()[0][2], 1)
        s.mark_read("N7CALL")
        self.assertEqual(s.conversations()[0][2], 0)
        self.assertIsNone(s.heard_packet(rx("N7CALL", ":N6TEST    :not for us{1"), "AG7JC-2"))
        s.save()
        self.assertEqual(len(aprs.Store(s.dir).thread("N7CALL")), 1)

    def test_third_party(self):
        p = rx("N6IGAT", "}N7CALL>APDR16,TCPIP,N6IGAT*::AG7JC-2  :via igate{7")
        s = aprs.Store(tempfile.mkdtemp())
        kind, it, ack = s.heard_packet(p, "AG7JC-2", now=1)
        self.assertEqual((kind, it["peer"], ack), ("message", "N7CALL", ":N7CALL   :ack7"))
        self.assertEqual(s.heard["N7CALL"]["via"], "N6IGAT")




class Position(unittest.TestCase):
    def test_encode_and_read_back(self):
        info = aprs.position_info(32.70203, -117.15833, "/;", "OffGrid AG7JC-2")
        self.assertTrue(info.startswith("!3242.12N/11709.50W;"))
        p = rx("AG7JC-2", info)
        la, lo = aprs.position(p)
        self.assertAlmostEqual(la, 32.702, places=3)
        self.assertAlmostEqual(lo, -117.158, places=3)
        # grid only: the square's middle as a normal position, decimals blank (ambiguity), square in the comment
        g = aprs.position_info(32.7, -117.1, "/-", grid="DM12lr", comment="x")
        self.assertEqual(g, "!3243.  N/11702.  W-DM12lr x")
        lat, lon = aprs.position({"info": g, "dst": "APZOGC"})
        self.assertAlmostEqual(lat, 32.72, places=2)
        self.assertAlmostEqual(lon, -117.03, places=2)

    def test_follow_the_plan(self):
        self.assertEqual(aprs.may_send_position(1, 1, 1, True, False), (True, ""))
        self.assertFalse(aprs.may_send_position(2, 1, 1, True, False)[0])
        self.assertFalse(aprs.may_send_position(1, 2, 1, True, False)[0])
        self.assertEqual(aprs.may_send_position(1, 1, 3, True, True)[0], "ask")
        self.assertEqual(aprs.may_send_position(3, 1, 1, False, False), (True, ""))
        self.assertFalse(aprs.may_send_position(4, 1, 1, False, True)[0])


class IGateLines(unittest.TestCase):
    def test_tnc2_and_passcode(self):
        import aprs_is
        self.assertEqual(aprs_is.passcode("N0CALL-5"), 13023)
        p = rx("N7CALL-7", "!3242.12N/11709.50W>", path=("WIDE1*", "WIDE2-1"))
        self.assertEqual(aprs_is.tnc2(p, "AG7JC-2"),
                         "N7CALL-7>APRS,WIDE1*,WIDE2-1,qAR,AG7JC-2:!3242.12N/11709.50W>")
        self.assertIsNone(aprs_is.tnc2(rx("X1AB", ">hi", path=("TCPIP*",)), "AG7JC-2"))
        self.assertIsNone(aprs_is.tnc2(rx("X1AB", ">hi", path=("NOGATE",)), "AG7JC-2"))
        self.assertIsNone(aprs_is.tnc2(rx("X1AB", "?APRS?"), "AG7JC-2"))
        self.assertIsNone(aprs_is.tnc2(rx("N6IGAT", "}N7CALL>APDR16,TCPIP,N6IGAT*::AG7JC-2  :hi"), "AG7JC-2"))

    def test_igate_talks_to_a_server(self):
        import socket
        import threading
        import time
        import aprs_is
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        got = []

        def serve():
            c, _ = srv.accept()
            c.settimeout(3)
            buf = b""
            try:
                c.sendall(b"# aprsc test\r\n")
                while b"qAR" not in buf or b"TCPIP*" not in buf:
                    buf += c.recv(4096)
            except OSError:
                pass
            got.append(buf.decode())
            c.close()
        threading.Thread(target=serve, daemon=True).start()
        g = aprs_is.IGate("AG7JC-2", "127.0.0.1", srv.getsockname()[1], log=lambda *_a: None)
        time.sleep(0.5)
        g.gate(rx("N7CALL-7", ">on the trail"))
        g.send_own(aprs.position_info(32.7157, -117.1611, symbol="R&", comment="OffGrid RX iGate"))
        for _ in range(30):
            if got:
                break
            time.sleep(0.2)
        g.stop()
        self.assertIn("user AG7JC-2 pass", got[0])
        self.assertIn("N7CALL-7>APRS,WIDE1-1,qAR,AG7JC-2:>on the trail", got[0])
        self.assertIn("AG7JC-2>APZOGC,TCPIP*:!3242.94NR11709.67W&OffGrid RX iGate", got[0])
        self.assertEqual((g.gated, g.own_sent), (1, 1))          # its own position isn't counted as gated


class PartsTest(unittest.TestCase):
    def test_long_message_parts_go_one_at_a_time(self):
        s = aprs.Store(tempfile.mkdtemp())
        parts = s.queue("AG7JC-9", "word " * 30, now=1000)
        self.assertEqual(len(parts), 3)
        self.assertEqual([it["msgid"] for it in s.due(now=1000)], [parts[0]["msgid"]])
        self.assertEqual(s.due(now=1005), [])                   # part 2 waits for part 1's ack
        s.heard_packet(rx("AG7JC-9", aprs.ack_info("AG7JC-2", parts[0]["msgid"])), "AG7JC-2", now=1006)
        self.assertEqual(s.due(now=1007), [])                   # a short gap after the ack
        self.assertEqual([it["msgid"] for it in s.due(now=1012)], [parts[1]["msgid"]])
        # another station isn't held up
        other = s.queue("N7CALL", "hi", now=1013)[0]
        self.assertEqual([it["msgid"] for it in s.due(now=1013)], [other["msgid"]])


    def test_failed_part_holds_the_rest_and_retry_resends_in_order(self):
        s = aprs.Store(tempfile.mkdtemp())
        p1, p2 = s.queue("AG7JC-9", "word " * 20, now=1000)
        self.assertEqual((p1["part"], p1["of"], p2["part"]), (1, 2, 2))
        t = 1000
        for _ in range(8):                                   # part 1 never acked
            s.due(now=t)
            t += 300
        self.assertEqual((p1["state"], p2["state"]), ("failed", "held"))
        self.assertEqual(s.due(now=t), [])                    # held parts don't go by themselves
        s.retry(p1["id"], now=t)
        self.assertEqual([x["id"] for x in s.due(now=t)], [p1["id"]])   # part 1 first, alone
        s.heard_packet(rx("AG7JC-9", aprs.ack_info("AG7JC-2", p1["msgid"])), "AG7JC-2", now=t + 2)
        self.assertEqual(s.due(now=t + 3), [])                # a short gap after the ack
        self.assertEqual([x["id"] for x in s.due(now=t + 8)], [p2["id"]])

    def test_delete_and_undo(self):
        s = aprs.Store(tempfile.mkdtemp())
        a = s.queue("AG7JC-9", "one", now=1000)[0]
        s.queue("AG7JC-9", "two", now=1001)
        s.queue("N7CALL", "other", now=1002)
        gone = s.delete(a["id"])
        self.assertEqual([x["text"] for x in s.thread("AG7JC-9")], ["two"])
        s.undelete(gone)
        self.assertEqual([x["text"] for x in s.thread("AG7JC-9")], ["one", "two"])
        gone = s.delete_conversation("AG7JC-9")
        self.assertEqual(len(gone), 2)
        self.assertEqual([p for p, _l, _u in s.conversations()], ["N7CALL"])
        s.undelete(gone)
        self.assertEqual([x["text"] for x in s.m["items"]], ["one", "two", "other"])

    def test_positions_in_the_conversation(self):
        s = aprs.Store(tempfile.mkdtemp())
        here = (32.7157, -117.1611)
        # a station we haven't talked to: only Heard
        self.assertIsNone(s.heard_packet(rx("N7CALL", aprs.position_info(32.75, -117.2)), "AG7JC-2", here=here))
        s.queue("AG7JC-9", "hi", now=1000)
        ev = s.heard_packet(rx("AG7JC-9", aprs.position_info(32.80, -117.16)), "AG7JC-2", here=here, now=1100)
        self.assertEqual(ev[0], "position")
        self.assertIn("km N", ev[1]["text"])
        # the next one updates the same line
        ev2 = s.heard_packet(rx("AG7JC-9", aprs.position_info(32.81, -117.16)), "AG7JC-2", here=here, now=1200)
        self.assertIs(ev2[1], ev[1])
        self.assertEqual(len([x for x in s.thread("AG7JC-9") if x.get("kind") == "pos"]), 1)
        # a grid-square beacon
        ev3 = s.heard_packet(rx("AG7JC-9", aprs.position_info(0, 0, grid="DM12lr")), "AG7JC-2", here=here, now=1300)
        self.assertIn("DM12lr", ev3[1]["text"] + str(s.heard.get("AG7JC-9", {}).get("last", "")))
        lat, lon = aprs.grid_center("DM12lr")
        self.assertAlmostEqual(lat, 32.73, places=1)
        self.assertAlmostEqual(lon, -117.04, places=1)
        # ours, sent from the conversation
        it = s.note_position("AG7JC-9", "out", {"pos": here, "grid": None}, now=1400)
        self.assertEqual((it["dir"], it["text"]), ("out", "📍 Position sent"))

    def test_acks_from_the_radio_itself_are_flagged(self):
        s = aprs.Store(tempfile.mkdtemp())
        m = s.queue("AG7JC-9", "test", now=1000)[0]
        # AG7JC-9 is OffGrid (APZOGC) on a radio whose own APRS (APAT81) acks
        s.heard_packet(rx("AG7JC-9", ">OffGrid", dst="APZOGC"), "AG7JC-4", now=1001)
        self.assertEqual(s.radio_ack_warning("AG7JC-9"), "")
        s.heard_packet(rx("AG7JC-9", aprs.ack_info("AG7JC-4", m["msgid"]), dst="APAT81"), "AG7JC-4", now=1002)
        self.assertEqual(m["state"], "acked")
        self.assertIn("APAT81", s.radio_ack_warning("AG7JC-9"))
        # an ack from OffGrid itself clears it
        m2 = s.queue("AG7JC-9", "again", now=1003)[0]
        s.heard_packet(rx("AG7JC-9", aprs.ack_info("AG7JC-4", m2["msgid"]), dst="APZOGC"), "AG7JC-4", now=1010)
        self.assertEqual(s.radio_ack_warning("AG7JC-9"), "")

if __name__ == "__main__":
    unittest.main()
