"""Save to contacts / remove from contacts on this station (Dec 20)."""
import os
import tempfile
import unittest

import outside_auth as oa
import outside_field as of


class Alias(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.st = of.Store(os.path.join(self.d, "outside.json"))

    def test_save_shows_name_and_is_pending(self):
        self.st.save_alias("Robin", "robin@example.com", "email")
        self.assertTrue(self.st.has_contact("robin"))
        self.assertEqual(self.st.pending("ROBIN"), ("robin@example.com", "email"))
        self.st.taught("Robin")
        self.assertIsNone(of.Store(self.st.path).pending("Robin"))
        self.assertTrue(of.Store(self.st.path).has_contact("Robin"))

    def test_refuses_bad(self):
        with self.assertRaises(ValueError):
            self.st.save_alias("", "robin@example.com", "email")
        with self.assertRaises(ValueError):
            self.st.save_alias("Robin", "not an address", "email")
        self.st.set_contacts(["sam"])
        with self.assertRaises(ValueError):
            self.st.save_alias("Sam", "x@example.com", "email")   # never renames home's contact

    def test_text_alias(self):
        self.st.save_alias("Dan", "+1 (619) 555-0100", "sms")
        self.assertEqual(self.st.pending("dan")[1], "sms")

    def test_forget(self):
        self.st.save_alias("Robin", "robin@example.com", "email")
        self.st.forget_contact("robin")
        self.assertFalse(self.st.has_contact("Robin"))
        self.assertIsNone(self.st.pending("Robin"))

    def test_first_send_carries_address(self):
        """The page's queue_outside: the first message to a pending name goes to the address with
        save-as, later ones to the name alone."""
        import types
        import page_messages as pm
        self.st.set_key(oa.new_secret())
        self.st.save_alias("Robin", "robin@example.com", "email")
        out, logs = tempfile.mkdtemp(), []
        fake = types.SimpleNamespace(cfg={"mercury": {"mycall": "AG7JC-3", "outgoing_dir": out,
                                                       "sent_dir": tempfile.mkdtemp(), "peers": ["AG7JC"]}},
                                     _home=lambda: "AG7JC", _log=logs.append, toast=lambda *_: None,
                                     _refresh_mail=lambda **_: None, alert=lambda *a: self.fail(a),
                                     outside_settings=lambda: self.fail("no key"))
        real = of.Store
        of.Store = lambda path=None: real(self.st.path)
        try:
            for _ in range(2):
                self.assertTrue(pm.MessagesMixin.queue_outside(fake, "email", "Robin", "hi", "s"))
        finally:
            of.Store = real
        texts = []
        for root, _d, files in os.walk(out):
            texts += [open(os.path.join(root, f)).read() for f in sorted(files)]
        self.assertEqual(len(texts), 2)
        first = [t for t in texts if "save-as: Robin" in t]
        self.assertEqual(len(first), 1)
        self.assertIn("to: robin@example.com", first[0])
        other = [t for t in texts if t is not first[0]][0]
        self.assertIn("to: Robin", other)
        self.assertNotIn("robin@example.com", other)

class OneConversation(unittest.TestCase):
    def tearDown(self):
        import threads
        threads.set_aliases({})

    def test_address_messages_join_the_name(self):
        from datetime import datetime
        import threads
        st = of.Store(os.path.join(tempfile.mkdtemp(), "o.json"))
        st.save_alias("Robin", "Robin@Example.com", "email")
        threads.set_aliases(st.aliases)
        old = {"direction": "out", "type": "email", "to": "robin@example.com", "time": datetime(2026, 12, 1)}
        reply = {"direction": "in", "type": "reply", "outside-from": "Robin", "time": datetime(2026, 12, 2)}
        self.assertEqual(threads.thread_key(old, "AG7JC", []), threads.thread_key(reply, "AG7JC", []))
        rows = [r for r in threads.build([old, reply], "AG7JC", [], st.contacts) if r["kind"] == "contact"]
        self.assertEqual([(r["title"], r["last"] is reply) for r in rows], [("Robin", True)])
        st.forget_contact("robin")
        threads.set_aliases(st.aliases)
        self.assertEqual(threads.thread_key(old, "AG7JC", []), "@robin@example.com")


if __name__ == "__main__":
    unittest.main()
