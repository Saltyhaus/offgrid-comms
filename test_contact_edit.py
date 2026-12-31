"""Edit contact (rename on this station) and home's own names for contacts (Dec 23)."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import outside_field
import threads


class Rename(unittest.TestCase):
    def setUp(self):
        self.st = outside_field.Store(Path(tempfile.mkdtemp()) / "outside.json")
        self.st.set_contacts(["alex", "casey"])
        self.addCleanup(threads.set_aliases, {})

    def key(self, name):
        threads.set_aliases(self.st.aliases)
        return threads.contact_key(name)

    def test_rename_a_home_contact(self):
        self.st.rename_contact("alex", "Josh Work")
        self.assertIn("Josh Work", self.st.contacts)
        self.assertNotIn("alex", self.st.contacts)
        self.assertEqual(self.st.home_name("Josh Work"), "alex")      # mail still goes to home as alex
        self.assertEqual(self.key("alex"), self.key("Josh Work"))     # old messages and replies follow
        self.st.rename_contact("Josh Work", "JW")                       # again: home's name stays
        self.assertEqual(self.st.home_name("JW"), "alex")
        self.assertEqual(self.key("alex"), "@jw")
        self.assertEqual(self.key("Josh Work"), "@jw")

    def test_rename_before_home_learns_it(self):
        self.st.save_alias("Alex Proton", "fieldop@proton.me", "email")
        self.st.rename_contact("Alex Proton", "Proton")
        self.assertEqual(self.st.pending("Proton"), ("fieldop@proton.me", "email"))   # home learns 'Proton'
        self.assertIsNone(self.st.home_name("Proton"))
        self.assertEqual(self.key("fieldop@proton.me"), "@proton")
        self.assertEqual(self.st.address_of("Proton"), "fieldop@proton.me")

    def test_refusals_and_case(self):
        with self.assertRaises(ValueError):
            self.st.rename_contact("alex", "casey")
        with self.assertRaises(ValueError):
            self.st.rename_contact("nobody", "x")
        self.st.rename_contact("alex", "Alex")
        self.assertIn("Alex", self.st.contacts)
        self.assertIsNone(self.st.home_name("Alex"))

    def test_home_name_learned_is_used_for_sending(self):
        t = datetime(2026, 12, 23, 21, 41)
        chat = [{"direction": "out", "type": "email", "to": "fieldop.home@outlook.com", "save-as": "test 2 outlook",
                 "seq": "29968181", "body": "x", "time": t},
                {"direction": "in", "type": "reply", "outside": "29968181 sent",
                 "body": 'Email to outlook "test 2" sent.', "time": t.replace(minute=42)}]
        self.st.set_contacts(self.st.contacts + ["test 2 outlook"])
        outside_field.learn_home_names(chat, self.st)
        self.assertEqual(self.st.home_name("test 2 outlook"), "outlook")
        self.assertEqual(outside_field.learn_home_names(chat, self.st), [])

    def test_forget_drops_home_name(self):
        self.st.rename_contact("alex", "JW")
        self.st.forget_contact("JW")
        self.assertIsNone(self.st.home_name("JW"))


if __name__ == "__main__":
    unittest.main()


def dec23_chat():
    t = datetime(2026, 12, 23, 21, 41)
    return [
        {"direction": "out", "type": "email", "to": "fieldop.home@outlook.com", "save-as": "test 2 outlook",
         "seq": "29968181", "body": "x", "time": t},
        {"direction": "in", "type": "reply", "outside": "29968181 sent",
         "body": 'Email to outlook "test 2" sent.', "time": t.replace(minute=42)},
        {"direction": "in", "type": "reply", "outside-from": "outlook", "body": "Got number 2",
         "time": t.replace(minute=46)},
        {"direction": "out", "type": "email", "to": "fieldop@proton.me", "save-as": "Alex Proton",
         "seq": "29968234", "body": "test 4", "time": t.replace(hour=22, minute=34)},
        {"direction": "in", "type": "reply", "outside": "29968234 sent", "time": t.replace(hour=22, minute=38),
         "body": 'Email to fieldop@proton.me "test 4" sent (new address; saved as contact "alex proton").'},
        {"direction": "in", "type": "reply", "outside-from": "alex proton", "body": "ok got number 4",
         "time": t.replace(hour=22, minute=41)},
    ]


class RenameAfterLearning(unittest.TestCase):
    """Dec 23 log: renaming 'test 2 outlook' to 'AG7JC Outlook' split the conversation, and
    'Alex Proton' was learned as 'fieldop@proton.me' from home's answer."""

    def setUp(self):
        self.st = outside_field.Store(Path(tempfile.mkdtemp()) / "outside.json")
        self.addCleanup(threads.set_aliases, {})
        self.chat = dec23_chat()
        self.st.set_contacts(["test 2 outlook"])
        self.st.save_alias("Alex Proton", "fieldop@proton.me", "email")
        self.st.taught("Alex Proton")

    def keys(self):
        threads.set_aliases(self.st.aliases)
        seqs = threads.outside_seqs(self.chat)
        return {threads.thread_key(x, "AG7JC", [], seqs) for x in self.chat}

    def test_saved_as_name_from_homes_answer(self):
        outside_field.learn_home_names(self.chat, self.st)
        self.assertIsNone(self.st.home_name("Alex Proton"))         # home's 'alex proton': same name
        self.assertEqual(self.st.home_name("test 2 outlook"), "outlook")

    def test_rename_keeps_one_conversation_each(self):
        outside_field.learn_home_names(self.chat, self.st)
        self.st.rename_contact("test 2 outlook", "AG7JC Outlook")
        self.st.rename_contact("Alex Proton", "Alex's Proton")
        for _ in range(3):                                             # every redraw after the rename
            outside_field.learn_home_names(self.chat, self.st)
        self.assertEqual(self.keys(), {"@ag7jc outlook", "@alex's proton"})
        self.assertEqual(self.st.home_name("AG7JC Outlook"), "outlook")
        self.assertEqual(self.st.home_name("Alex's Proton"), "alex proton")
        self.assertIsNone(self.st.home_name("test 2 outlook"))
        self.assertEqual(outside_field.learn_home_names(self.chat, self.st), [])

    def test_removed_contact_stays_removed(self):
        outside_field.learn_home_names(self.chat, self.st)
        self.st.forget_contact("test 2 outlook")
        outside_field.learn_home_names(self.chat, self.st)
        self.assertNotIn("test 2 outlook", [c.lower() for c in self.st.contacts])
        self.assertIsNone(self.st.home_name("test 2 outlook"))


class HealsTheSplit(unittest.TestCase):
    """The state -2 was left in on Dec 23 after the renames, before the fix: one redraw puts it right."""

    def test_heals(self):
        st = outside_field.Store(Path(tempfile.mkdtemp()) / "outside.json")
        self.addCleanup(threads.set_aliases, {})
        st.set_contacts(["alex", "AG7JC Outlook", "Alex's Proton"])
        st.d["aliases"] = {"outlook": "test 2 outlook", "test 2 outlook": "AG7JC Outlook",
                           "fieldop@proton.me": "Alex Proton", "alex proton": "Alex's Proton"}
        st.d["home_names"] = {"test 2 outlook": "outlook", "alex proton": "fieldop@proton.me"}
        chat = dec23_chat()
        outside_field.learn_home_names(chat, st)
        threads.set_aliases(st.aliases)
        seqs = threads.outside_seqs(chat)
        self.assertEqual({threads.thread_key(x, "AG7JC", [], seqs) for x in chat},
                         {"@ag7jc outlook", "@alex's proton"})
        self.assertEqual(st.home_name("AG7JC Outlook"), "outlook")
        self.assertEqual(st.home_name("Alex's Proton"), "alex proton")
        self.assertEqual(set(st.d["home_names"]), {"ag7jc outlook", "alex's proton"})
