"""Outbox and the lock (Dec 20): held mail listed apart, ENC ONLY marked, deleting takes it out of the
chat too; a lock with encryption OFF holds instead of sending in the clear."""
import tempfile
import types
import unittest
from pathlib import Path

import enc_hold
import hf_mail
import outbox


def mc():
    r = Path(tempfile.mkdtemp())
    m = {"incoming_dir": str(r / "in"), "outgoing_dir": str(r / "out"), "sent_dir": str(r / "sent"),
         "mycall": "AG7JC-3", "peers": ["AG7JC"]}
    for k in ("incoming_dir", "outgoing_dir", "sent_dir"):
        Path(m[k]).mkdir()
    return m


class Lists(unittest.TestCase):
    def test_held_apart_and_marked(self):
        m = mc()
        p = enc_hold.hold(m, "AG7JC", hf_mail.build_message("AG7JC-3", "secret"), m["sent_dir"])
        hf_mail.save_sent_copy(m["sent_dir"], p, p.read_text())
        q = hf_mail.queue_message(m["outgoing_dir"], "AG7JC", enc_hold.mark(hf_mail.build_message("AG7JC-3", "x")))
        hf_mail.queue_message(m["outgoing_dir"], "AG7JC", hf_mail.build_message("AG7JC-3", "plain"))
        enc_hold.send_flag(m, "AG7JC", 1)
        held = outbox.held_items(m, "AG7JC")
        self.assertEqual([h["summary"] for h in held], ["secret"])
        items = outbox.items(m["outgoing_dir"], ["AG7JC"], "AG7JC")
        self.assertEqual(sorted((i["summary"], i["enc_only"]) for i in items), [("plain", False), ("x", True)])
        # deleting a held one takes its chat copy too
        outbox.delete(held[0], m["sent_dir"])
        self.assertEqual(outbox.held_items(m, "AG7JC"), [])
        self.assertFalse((Path(m["sent_dir"]) / p.name).exists())
        self.assertTrue(q.exists())


class LockOff(unittest.TestCase):
    def test_lock_with_encryption_off_holds(self):
        import page_messages as pm
        m = mc()
        asked, logs = [], []
        w = types.SimpleNamespace(cfg={"mercury": dict(m, crypto={"mode": "off"})}, _enc_only_next=True,
                                  _log=logs.append, toast=lambda *_: None, _refresh_mail=lambda **_: None,
                                  _ensure_peer=lambda *_: None, reset_location_pins=lambda: None,
                                  ask=lambda t, b, cb, *a, **k: asked.append((t, b, cb)),
                                  systems=types.SimpleNamespace(gps={}),
                                  stack=types.SimpleNamespace(connector_running=False, mail_paused=False))
        w.enc_toggle = types.SimpleNamespace(set_active=lambda *_: None)
        w.compose_entry = types.SimpleNamespace(set_text=lambda *_: None)
        # just the queueing step: reach do_queue through the confirmation
        pm.MessagesMixin._mail_ready(w, "secret", None, None, False, None, True)
        self.assertIn("encryption is OFF here", asked[-1][1])
        asked[-1][2]("yes")
        self.assertEqual(hf_mail.queued(m["outgoing_dir"], ["AG7JC"])["AG7JC"], [])
        self.assertEqual(len(enc_hold.held(w.cfg["mercury"], "AG7JC")), 1)

    def test_encrypted_only_mode_marks_every_message(self):
        """ENCRYPTED ONLY: the lock is lit and fixed, so every message is marked and goes straight out."""
        import page_messages as pm
        m = mc()
        asked = []
        w = types.SimpleNamespace(cfg={"mercury": dict(m, crypto={"mode": "required"})}, _enc_only_next=True,
                                  _log=lambda *_: None, toast=lambda *_: None, _refresh_mail=lambda **_: None,
                                  _ensure_peer=lambda *_: None, reset_location_pins=lambda: None,
                                  ask=lambda t, b, cb, *a, **k: asked.append((t, b, cb)),
                                  systems=types.SimpleNamespace(gps={}),
                                  stack=types.SimpleNamespace(connector_running=True, mail_paused=False))
        w.enc_toggle = types.SimpleNamespace(set_active=lambda *_: None)
        w.compose_entry = types.SimpleNamespace(set_text=lambda *_: None)
        pm.MessagesMixin._mail_ready(w, "ok", None, None, False, None, True)
        asked[-1][2]("yes")
        q = hf_mail.queued(m["outgoing_dir"], ["AG7JC"])["AG7JC"]
        self.assertEqual(len(q), 1)
        self.assertIn("encrypt: only", q[0].read_text())
        self.assertEqual(enc_hold.held(w.cfg["mercury"]), {})


class Toggle(unittest.TestCase):
    def test_lock_fixed_on_in_encrypted_only(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            self.skipTest("no GTK")
        import page_messages as pm
        t = Gtk.ToggleButton()
        w = types.SimpleNamespace(enc_toggle=t, _enc_tip="tip", cfg={"mercury": {"crypto": {"mode": "required"}}})
        run = lambda: pm.MessagesMixin._show_compose_lock(w, False)
        run()
        self.assertTrue(t.get_active())
        w.toast = lambda *_: None
        pm.MessagesMixin._enc_toggled(w, t.set_active(False) or t)       # a tap can't unlight it
        self.assertTrue(t.get_active())
        w.cfg["mercury"]["crypto"]["mode"] = "optional"
        run()
        self.assertFalse(t.get_active())                 # not left lit from ENCRYPTED ONLY
        t.set_active(True)
        w.cfg["mercury"]["crypto"]["mode"] = "off"
        run()
        self.assertFalse(t.get_active())
        self.assertFalse(t.get_visible())


if __name__ == "__main__":
    unittest.main()
