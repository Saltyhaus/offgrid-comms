"""Dec 20: Messages -- one row design, a badge per kind, HF in two groups, the header's tags."""
import unittest
from datetime import datetime, timedelta

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

import msg_rows  # noqa: E402


class Kinds(unittest.TestCase):
    def test_contact_kinds(self):
        self.assertEqual(msg_rows.contact_kind({"kind": "home"}), "home")
        self.assertEqual(msg_rows.contact_kind({"kind": "station"}), "station")
        self.assertEqual(msg_rows.contact_kind({"kind": "contact", "note": "Email"}), "email")
        self.assertEqual(msg_rows.contact_kind({"kind": "contact", "note": "Text"}), "text")

    def test_paths(self):
        self.assertEqual({msg_rows.PATH[k] for k in ("home", "station")}, {"hf"})
        self.assertEqual({msg_rows.PATH[k] for k in ("email", "text")}, {"out"})
        self.assertEqual({msg_rows.PATH[k] for k in ("aprs", "pos")}, {"vhf"})

    def test_when(self):
        now = datetime(2026, 12, 20, 10, 0)
        self.assertEqual(msg_rows.when_text(now - timedelta(hours=1), now), "09:00")
        self.assertEqual(msg_rows.when_text(now - timedelta(days=2), now), "Fri")


class Crypto(unittest.TestCase):
    def test_off_says_nothing(self):
        self.assertEqual(msg_rows.crypto_tags({}), [])

    def test_mixed_and_link(self):
        cfg = {"mercury": {"crypto": {"mode": "optional"}}}
        self.assertEqual(msg_rows.crypto_tags(cfg), [("MIXED", "lit-amber")])
        self.assertEqual(msg_rows.crypto_tags(cfg, "connected", "clear", "AG7JC-2", "AG7JC-2")[1],
                         ("LINK CLEAR", "lit-red"))
        self.assertEqual(msg_rows.crypto_tags(cfg, "connected", "enc", "AG7JC-2", "AG7JC-2")[1],
                         ("LINK ENC", "lit-green"))
        # linked with someone else: this conversation's header says only the mode
        self.assertEqual(len(msg_rows.crypto_tags(cfg, "connected", "enc", "N6TEST", "AG7JC-2")), 1)


class Widgets(unittest.TestCase):
    def setUp(self):
        if not Gtk.init_check():
            self.skipTest("no display")

    def test_position_preview_drops_the_pin(self):
        b = msg_rows.body("pos", "AG7JC-2", "📍 Position · 3.7 km SE", datetime.now())
        labels = []
        def walk(w):
            if isinstance(w, Gtk.Label):
                labels.append(w.get_label())
            c = w.get_first_child()
            while c:
                walk(c)
                c = c.get_next_sibling()
        walk(b)
        self.assertIn("Position · 3.7 km SE", labels)

    def test_tags_clip_never_widen(self):
        box = msg_rows.tag_box()
        msg_rows.set_tags(box, [("HF", "lit-cyan"), ("MIXED", "lit-amber"), ("LINK ENC", "lit-green")])
        n, c = 0, box.tags.get_first_child()
        while c:
            n, c = n + 1, c.get_next_sibling()
        self.assertEqual(n, 3)
        self.assertLess(box.measure(Gtk.Orientation.HORIZONTAL, -1)[0], 60)     # its minimum stays small

    def test_caption_rows_cant_be_picked(self):
        r = msg_rows.caption_row("STATIONS")
        self.assertFalse(r.get_selectable())
        self.assertFalse(r.get_activatable())
        self.assertIsNone(r._key)
