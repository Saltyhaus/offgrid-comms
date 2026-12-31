"""Delete (undo), cancel, ask home again, ages, and the 'no answer' status."""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hf_mail  # noqa: E402
import outside_auth as oa  # noqa: E402
import outside_field as of  # noqa: E402

HOME_SIDE = os.path.join(HERE, "..", "outside-mail")


class Dirs(unittest.TestCase):
    def setUp(self):
        t = Path(tempfile.mkdtemp())
        self.out, self.sent, self.inc, self.trash = t / "out", t / "sent", t / "in", t / "trash"
        for d in (self.out, self.sent, self.inc):
            d.mkdir()

    def queue(self, text="hi\n", peer="AG7JC"):
        p = hf_mail.queue_message(self.out, peer, text, self.sent)
        hf_mail.save_sent_copy(self.sent, p, text)
        return p


class Trash(Dirs):
    def test_delete_and_undo(self):
        p = self.queue()
        sent = self.sent / p.name
        moves = hf_mail.to_trash([sent, p], self.trash)
        self.assertFalse(sent.exists() or p.exists())
        self.assertEqual(len(moves), 2)
        hf_mail.restore(moves)
        self.assertTrue(sent.exists() and p.exists())
        self.assertEqual(p.read_text(), "hi\n")

    def test_undo_never_overwrites(self):
        p = self.queue()
        moves = hf_mail.to_trash([p], self.trash)
        p.write_text("newer\n")
        hf_mail.restore(moves)
        self.assertEqual(p.read_text(), "newer\n")

    def test_missing_files_skipped(self):
        self.assertEqual(hf_mail.to_trash([self.sent / "nope.txt"], self.trash), [])

    def test_purge_after_30_days(self):
        p = self.queue()
        hf_mail.to_trash([p], self.trash)
        batch = next(self.trash.iterdir())
        old = time.time() - 31 * 86400
        os.utime(batch, (old, old))
        self.queue("second\n")
        hf_mail.to_trash([next((self.out / "AG7JC").iterdir())], self.trash)
        self.assertEqual(hf_mail.purge_trash(self.trash), 1)
        self.assertEqual(len(list(self.trash.iterdir())), 1)


class OutboxAndRequeue(Dirs):
    def test_outbox_path(self):
        p = self.queue()
        self.assertEqual(hf_mail.outbox_path(self.out, p.name), p)
        p.unlink()
        self.assertIsNone(hf_mail.outbox_path(self.out, p.name))
        self.assertIsNone(hf_mail.outbox_path(self.out / "missing", "x"))

    def test_requeue_same_name_same_bytes(self):
        p = self.queue("exact bytes\n")
        p.unlink()                                            # delivered
        q = hf_mail.requeue(self.out, "AG7JC", self.sent, p.name)
        self.assertEqual((q.name, q.read_text()), (p.name, "exact bytes\n"))
        names = {Path(f).name for f in hf_mail.queued(self.out, ["AG7JC"]).get("AG7JC", [])}
        self.assertIn(p.name, names)                          # its bubble shows queued again

    def test_age(self):
        self.assertEqual(hf_mail.age_text(59), "0 min")
        self.assertEqual(hf_mail.age_text(3 * 3600 + 5), "3 h")
        self.assertEqual(hf_mail.age_text(2 * 86400), "2 d")


class NoAnswer(unittest.TestCase):
    def test_after_30_minutes(self):
        now = datetime(2026, 11, 18, 12, 0)
        msg = {"seq": "5", "status": "sent", "time": now - timedelta(minutes=10)}
        self.assertEqual(of.status_of(msg, {}, now=now), "sent")
        msg["time"] = now - timedelta(minutes=31)
        self.assertEqual(of.status_of(msg, {}, now=now), "noanswer")
        self.assertEqual(of.status_of(msg, {5: "sent"}, now=now), "done")       # home answered after all
        self.assertEqual(of.status_of({**msg, "status": "queued"}, {}, now=now), "queued")


@unittest.skipUnless(os.path.exists(os.path.join(HOME_SIDE, "outside_mail.py")), "home side not alongside")
class AskAgainRoundTrip(Dirs):
    """Home sends the email, its answer is lost; the station asks again with
    the very same file: home repeats 'sent', the email isn't sent twice."""

    def test_round_trip(self):
        sys.path.insert(0, HOME_SIDE)
        import outside_mail as om
        etc, var = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        key = oa.new_secret()
        (etc / "keys.json").write_text(json.dumps({"AG7JC-3": key}))
        (etc / "addressbook.json").write_text(json.dumps({"contacts": {"alex": {"email": "j@x"}}}))
        st = of.Store(Path(tempfile.mkdtemp()) / "o.json")
        st.set_key(key)
        text, seq = st.build("AG7JC-3", "email", "alex", "HF test")
        p = self.queue(text)
        sent, replies = [], []
        senders = {"email": lambda c, s, r, a, n: sent.append(a)}
        om.handle(p.read_text(), lambda c, f, b: replies.append(b), etc=etc, var=var, senders=senders)
        p.unlink()                                            # went out; home's answer never arrives
        q = hf_mail.requeue(self.out, "AG7JC", self.sent, p.name)
        om.handle(q.read_text(), lambda c, f, b: replies.append(b), etc=etc, var=var, senders=senders,
                  now=time.time() + 60)
        self.assertEqual(sent, ["j@x"])                       # once
        last = hf_mail.parse_message(replies[-1])
        self.assertEqual(of.statuses([{**last, "time": datetime.now()}]), {seq: "sent"})


if __name__ == "__main__":
    unittest.main()
