import tempfile
import unittest
from pathlib import Path

import aprs
import chat_delete


def mc_in(d):
    d = Path(d)
    mc = {"incoming_dir": str(d / "in"), "sent_dir": str(d / "sent"), "outgoing_dir": str(d / "out"),
          "peers": ["AG7JC", "AG7JC-2", "AG7JC-4"], "mycall": "AG7JC-3"}
    for k in ("incoming_dir", "sent_dir", "outgoing_dir"):
        Path(mc[k]).mkdir(parents=True)
    return mc


class Delete(unittest.TestCase):
    def test_delete_keeps_unsent_and_undo_puts_back(self):
        mc = mc_in(tempfile.mkdtemp())
        inc, sent, out = (Path(mc[k]) for k in ("incoming_dir", "sent_dir", "outgoing_dir"))
        (inc / "a.txt").write_text("callsign: AG7JC-2\nto: AG7JC-3\n\nhello")
        (inc / "b.txt").write_text("callsign: AG7JC-4\nto: AG7JC-3\n\nother")
        (sent / "s1.txt").write_text("callsign: AG7JC-3\nto: AG7JC-2\n\nback")
        (sent / "s2.txt").write_text("callsign: AG7JC-3\nto: AG7JC-2\n\nstill going")
        (out / "AG7JC").mkdir()
        (out / "AG7JC" / "s2.txt").write_text("callsign: AG7JC-3\nto: AG7JC-2\n\nstill going")
        st = ["AG7JC-2", "AG7JC-4"]
        got_in, got_sent, unsent = chat_delete.files_for("AG7JC-2", mc, st)
        self.assertEqual(([p.name for p in got_in], sorted(p.name for p in got_sent), [p.name for p in unsent]),
                         (["a.txt"], ["s1.txt", "s2.txt"], ["s2.txt"]))
        man, n, kept = chat_delete.delete("AG7JC-2", mc, st)
        self.assertEqual((n, kept), (2, 1))
        self.assertFalse((inc / "a.txt").exists())
        self.assertTrue((inc / "b.txt").exists() and (sent / "s2.txt").exists() and (out / "AG7JC" / "s2.txt").exists())
        self.assertEqual(chat_delete.undo(man), 2)
        self.assertTrue((inc / "a.txt").exists() and (sent / "s1.txt").exists())
        # cancelling unsent takes it out of the outbox too
        man, n, kept = chat_delete.delete("AG7JC-2", mc, st, cancel_unsent=True)
        self.assertEqual((n, kept), (4, 0))
        self.assertFalse((out / "AG7JC" / "s2.txt").exists())
        self.assertEqual(chat_delete.purge(mc, now=10 ** 12), 1)


class AprsDelete(unittest.TestCase):
    def test_remove_and_restore(self):
        s = aprs.Store(Path(tempfile.mkdtemp()))
        s.queue("N6CALL-9", "hi", now=100)
        s.m["items"].append({"dir": "in", "peer": "N6CALL-9", "text": "yo", "t": 101})
        s.m["items"][0]["state"] = "acked"
        s.queue("N6CALL-9", "pending", now=102)
        gone = s.remove_peer("N6CALL-9")
        self.assertEqual(len(gone), 2)
        self.assertEqual([it["text"] for it in s.thread("N6CALL-9")], ["pending"])
        s.restore(gone)
        self.assertEqual([it["text"] for it in s.thread("N6CALL-9")], ["hi", "yo", "pending"])


if __name__ == "__main__":
    unittest.main()
