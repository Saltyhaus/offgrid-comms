"""Dec 20: 'encrypted only' messages wait for an encrypted link -- never in the clear on MIXED."""
import os
import tempfile
import unittest
from pathlib import Path

import enc_hold
import hf_mail


def mc():
    d = Path(tempfile.mkdtemp())
    return {"outgoing_dir": str(d / "outgoing"), "sent_dir": str(d / "sent"), "mycall": "AG7JC-3",
            "incoming_dir": str(d / "in")}


MSG = hf_mail.build_message("AG7JC-3", "gate code is the usual", to="AG7JC-2", direct=True)


class Hold(unittest.TestCase):
    def test_held_beside_the_outbox_not_in_it(self):
        m = mc()
        p = enc_hold.hold(m, "AG7JC-2", MSG)
        self.assertNotIn(Path(m["outgoing_dir"]), p.parents)                # the connector never sees it
        self.assertEqual(hf_mail.queued(m["outgoing_dir"], ["AG7JC-2"])["AG7JC-2"], [])
        self.assertIn(enc_hold.HEADER, p.read_text())
        self.assertEqual([x.name for x in enc_hold.held(m, "AG7JC-2")], [p.name])

    def test_only_mixed_holds(self):
        self.assertTrue(enc_hold.needs_hold("optional"))
        self.assertFalse(enc_hold.needs_hold("required"))    # Mercury refuses clear links itself
        self.assertFalse(enc_hold.needs_hold("off"))

    def test_call_for_puts_a_poll_once(self):
        m = mc()
        self.assertTrue(enc_hold.call_for(m, "AG7JC-2"))
        self.assertFalse(enc_hold.call_for(m, "AG7JC-2"))   # something already there: it calls anyway
        q = hf_mail.queued(m["outgoing_dir"], ["AG7JC-2"])["AG7JC-2"]
        self.assertEqual(len(q), 1)
        self.assertIn("type: poll", q[0].read_text())


class Links(unittest.TestCase):
    def test_encrypted_link_releases_its_own_only(self):
        m = mc()
        a = enc_hold.hold(m, "AG7JC-2", MSG)
        b = enc_hold.hold(m, "AG7JC", MSG)
        moved = enc_hold.release(m, "AG7JC-2")
        self.assertEqual(moved, [a.name])
        self.assertTrue((Path(m["outgoing_dir"]) / "AG7JC-2" / a.name).exists())
        self.assertEqual([x.name for x in enc_hold.held(m, "AG7JC")], [b.name])

    def test_link_ends_unsent_go_back(self):
        m = mc()
        a = enc_hold.hold(m, "AG7JC-2", MSG)
        moved = enc_hold.release(m, "AG7JC-2")
        back = enc_hold.take_back(m, moved)                 # still in the outbox when the link ended
        self.assertEqual(back, [a.name])
        self.assertEqual([x.name for x in enc_hold.held(m, "AG7JC-2")], [a.name])
        self.assertFalse((Path(m["outgoing_dir"]) / "AG7JC-2" / a.name).exists())

    def test_sent_ones_stay_sent(self):
        m = mc()
        a = enc_hold.hold(m, "AG7JC-2", MSG)
        moved = enc_hold.release(m, "AG7JC-2")
        os.remove(Path(m["outgoing_dir"]) / "AG7JC-2" / a.name)     # the connector delivered it
        self.assertEqual(enc_hold.take_back(m, moved), [])
        self.assertEqual(enc_hold.held(m), {})

    def test_send_clear_is_the_operators_choice(self):
        m = mc()
        a = enc_hold.hold(m, "AG7JC-2", MSG)
        self.assertTrue(enc_hold.send_clear(m, a.name))
        self.assertTrue((Path(m["outgoing_dir"]) / "AG7JC-2" / a.name).exists())

    def test_same_station(self):
        self.assertTrue(enc_hold.same_station("AG7JC", "ag7jc"))
        self.assertFalse(enc_hold.same_station("AG7JC", "AG7JC-2"))     # home and a field station: two stations
        self.assertTrue(enc_hold.same_station("AG7JC-2", "AG7JC-2"))
        self.assertFalse(enc_hold.same_station("AG7JC-2", "AG7JC-4"))
        self.assertFalse(enc_hold.same_station("", "AG7JC"))


class Polls(unittest.TestCase):
    def test_incoming_polls_never_show(self):
        m = mc()
        Path(m["incoming_dir"]).mkdir(parents=True)
        (Path(m["incoming_dir"]) / "p.txt").write_text(hf_mail.build_poll("AG7JC-2"))
        (Path(m["incoming_dir"]) / "q.txt").write_text(MSG)
        chat = hf_mail.conversation(m["incoming_dir"], m["sent_dir"], set())
        self.assertEqual([x["file"] for x in chat], ["q.txt"])


class AppFlow(unittest.TestCase):
    """The window's side: an ENCRYPTED link releases, a clear one leaves them and says so, the link
    ending takes back what didn't go."""

    def win(self):
        from unittest import mock
        import gtk_app
        w = mock.Mock()
        w.cfg = {"mercury": mc()}
        w._enc_hold_link = gtk_app.OffGridWindow._enc_hold_link.__get__(w)
        w._enc_hold_link_end = gtk_app.OffGridWindow._enc_hold_link_end.__get__(w)
        w._enc_released = set()
        w._standin_release = lambda peer, lines: []        # no stand-in here (test_enc_demand has that)
        w._enc_released_from = {}
        logs = []
        w._log = logs.append
        return w, logs

    def test_encrypted_then_end(self):
        w, logs = self.win()
        m = w.cfg["mercury"]
        a = enc_hold.hold(m, "AG7JC-2", MSG)
        lines = []
        w._enc_hold_link("enc", "AG7JC-2", lines)
        self.assertIn("ENCRYPTED: sending 1 held message", lines[0])
        w._enc_hold_link_end()                               # not delivered in time
        self.assertTrue(any("held again" in ln for ln in logs))
        self.assertEqual([x.name for x in enc_hold.held(m, "AG7JC-2")], [a.name])

    def test_clear_link_keeps_them(self):
        w, logs = self.win()
        m = w.cfg["mercury"]
        enc_hold.hold(m, "AG7JC-2", MSG)
        lines = []
        w._enc_hold_link("clear", "AG7JC-2", lines)
        self.assertIn("IN THE CLEAR: 1 encrypted-only message stays held", lines[0])
        self.assertEqual(len(enc_hold.held(m, "AG7JC-2")), 1)
        self.assertEqual(hf_mail.queued(m["outgoing_dir"], ["AG7JC-2"])["AG7JC-2"], [])

    def test_clear_link_flags_once_mixed_and_drops_unsent(self):
        w, logs = self.win()
        m = w.cfg["mercury"]
        m["crypto"] = {"mode": "optional"}
        w._enc_flagged = None
        enc_hold.hold(m, "AG7JC-2", MSG)
        lines = []
        w._enc_hold_link("clear", "AG7JC-2", lines)
        w._enc_hold_link("clear", "AG7JC-2", lines)                   # Mercury says it twice: one flag
        q = hf_mail.queued(m["outgoing_dir"], ["AG7JC-2"])["AG7JC-2"]
        self.assertEqual(len(q), 1)
        self.assertIn("type: held", q[0].read_text())
        self.assertIn("held: 1", q[0].read_text())
        self.assertTrue(any("told AG7JC-2" in ln for ln in lines))
        w._enc_hold_link_end()
        self.assertEqual(hf_mail.queued(m["outgoing_dir"], ["AG7JC-2"])["AG7JC-2"], [])   # no calling again for it
        self.assertEqual(len(enc_hold.held(m, "AG7JC-2")), 1)
        w._enc_hold_link("clear", "AG7JC-2", lines)                   # next link: may flag again
        self.assertEqual(len(hf_mail.queued(m["outgoing_dir"], ["AG7JC-2"])["AG7JC-2"]), 1)

    def test_off_never_flags(self):
        w, logs = self.win()
        m = w.cfg["mercury"]
        w._enc_flagged = None
        enc_hold.hold(m, "AG7JC-2", MSG)
        w._enc_hold_link("clear", "AG7JC-2", [])
        self.assertEqual(hf_mail.queued(m["outgoing_dir"], ["AG7JC-2"])["AG7JC-2"], [])


class LeavingEncryptedOnly(unittest.TestCase):
    def test_marked_outbox_mail_goes_to_held(self):
        m = mc()
        marked = hf_mail.queue_message(m["outgoing_dir"], "AG7JC", enc_hold.mark(MSG))
        plain = hf_mail.queue_message(m["outgoing_dir"], "AG7JC", hf_mail.build_message("AG7JC-3", "plain"))
        riding = Path(m["outgoing_dir"]) / "AG7JC-2" / "msg_20261220-000000_e.txt"   # released onto the link up now
        riding.parent.mkdir(parents=True, exist_ok=True)
        riding.write_text(enc_hold.mark(MSG))
        moved = enc_hold.secure_outbox(m, keep={riding.name})
        self.assertEqual(moved, [marked.name])
        self.assertTrue(plain.exists() and riding.exists())
        self.assertEqual([p.name for p in enc_hold.held(m, "AG7JC")], [marked.name])
        self.assertEqual(enc_hold.secure_outbox(m, keep={riding.name}), [])


class LockQueued(unittest.TestCase):
    def queued(self, m):
        p = hf_mail.queue_message(m["outgoing_dir"], "AG7JC", hf_mail.build_message("AG7JC-3", "plain"), m["sent_dir"])
        hf_mail.save_sent_copy(m["sent_dir"], p, p.read_text())
        return p

    def test_mixed_holds_and_calls(self):
        m = mc()
        p = self.queued(m)
        new, held = enc_hold.lock_queued(m, p, "optional", m["sent_dir"])
        self.assertTrue(held)
        self.assertNotIn("plain", p.read_text() if p.exists() else "")           # the poll never takes its name
        self.assertIn("encrypt: only", new.read_text())
        self.assertIn("encrypt: only", (Path(m["sent_dir"]) / p.name).read_text())
        left = hf_mail.queued(m["outgoing_dir"], ["AG7JC"])["AG7JC"]
        self.assertEqual([("poll" in x.read_text()) for x in left], [True])        # a call, nothing clear

    def test_encrypted_only_marks_in_place(self):
        m = mc()
        p = self.queued(m)
        new, held = enc_hold.lock_queued(m, p, "required", m["sent_dir"])
        self.assertFalse(held)
        self.assertEqual(new, p)
        self.assertIn("encrypt: only", p.read_text())


class SendClearStays(unittest.TestCase):
    def test_send_clear_survives_the_outbox_guard(self):
        m = mc()
        p = enc_hold.hold(m, "AG7JC", MSG, m["sent_dir"])
        hf_mail.save_sent_copy(m["sent_dir"], p, p.read_text())
        self.assertTrue(enc_hold.send_clear(m, p.name))
        self.assertEqual(enc_hold.secure_outbox(m), [])                 # not pulled back into held
        q = hf_mail.queued(m["outgoing_dir"], ["AG7JC"])["AG7JC"]
        self.assertEqual([x.name for x in q], [p.name])
        self.assertNotIn("encrypt: only", q[0].read_text())
        self.assertNotIn("encrypt: only", (Path(m["sent_dir"]) / p.name).read_text())
