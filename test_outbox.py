"""Outbox: list, change route (same name, list keeps tracking it), delete."""

import tempfile
import unittest
from pathlib import Path

import hf_mail
import outbox


class Outbox(unittest.TestCase):
    def setUp(self):
        r = Path(tempfile.mkdtemp())
        self.out, self.sent = str(r / "outgoing"), str(r / "sent")
        self.peers = ["AG7JC", "AG7JC-3", "AG7JC-4"]

    def q(self, peer, **kw):
        c = hf_mail.build_message("AG7JC-2", kw.pop("body", "hello"), **kw)
        p = hf_mail.queue_message(self.out, peer, c, self.sent)
        hf_mail.save_sent_copy(self.sent, p, c)
        return p

    def test_routes_listed(self):
        self.q("AG7JC-3", to="AG7JC-3", direct=True, body="direct one")
        self.q("AG7JC", to="AG7JC-3", body="via home")
        self.q("AG7JC-4", to="AG7JC-3", relay="AG7JC-4", body="via relay")
        self.q("AG7JC", body="for home")
        got = {i["summary"]: (i["route"], i["how"]) for i in outbox.items(self.out, self.peers, "AG7JC")}
        self.assertEqual(got, {"direct one": ("direct", "direct"), "via home": ("home", "via AG7JC"),
                               "via relay": ("relay", "via AG7JC-4 (relay)"), "for home": ("home", "to AG7JC")})

    def test_choices(self):
        self.q("AG7JC", to="AG7JC-3", body="x")
        self.q("AG7JC", body="home only")
        it = {i["summary"]: i for i in outbox.items(self.out, self.peers, "AG7JC")}
        self.assertEqual([c[0] for c in outbox.choices(it["x"], "AG7JC-2", "AG7JC", "AG7JC-4")], ["direct", "relay"])
        self.assertEqual(outbox.choices(it["home only"], "AG7JC-2", "AG7JC", "AG7JC-4"), [])
        self.assertEqual([c[0] for c in outbox.choices(it["x"], "AG7JC-2", "AG7JC", "")], ["direct"])

    def test_move_keeps_name_and_list(self):
        p = self.q("AG7JC", to="AG7JC-3", body="move me")
        it = outbox.items(self.out, self.peers, "AG7JC")[0]
        new = outbox.move(it, "relay", "AG7JC-4", self.out, self.sent)
        self.assertEqual((new.name, new.parent.name), (p.name, "AG7JC-4"))
        self.assertFalse(p.exists())
        m = hf_mail.parse_message(new.read_text())
        self.assertEqual((m["relay"], m["to"], m["body"]), ("AG7JC-4", "AG7JC-3", "move me"))
        self.assertIn("relay: AG7JC-4", (Path(self.sent).expanduser() / p.name).read_text())   # list follows
        it = outbox.items(self.out, self.peers, "AG7JC")[0]
        d = outbox.move(it, "direct", "AG7JC-3", self.out, self.sent)
        m = hf_mail.parse_message(d.read_text())
        self.assertEqual((m.get("relay"), m["route"]), (None, "direct"))

    def test_delete(self):
        p = self.q("AG7JC", to="AG7JC-3")
        outbox.delete(outbox.items(self.out, self.peers, "AG7JC")[0], self.sent)
        self.assertFalse(p.exists())
        self.assertFalse((Path(self.sent) / p.name).exists())
        self.assertEqual(outbox.items(self.out, self.peers, "AG7JC"), [])

    def test_summary_of_notice(self):
        self.assertEqual(outbox.summary("DRILL: MARSEC 2\nOFFGRID-NOTICE 1\n{...}"), "DRILL: MARSEC 2")


if __name__ == "__main__":
    unittest.main()
