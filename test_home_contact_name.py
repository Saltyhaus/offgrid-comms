"""A reply lands in the conversation you started, even when home saved the contact under its own
name (Dec 23: 'test outlook' sent, home saved and answered as 'outlook')."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import outside_field
import threads


def chat():
    t = datetime(2026, 12, 23, 21, 9)
    return [
        {"direction": "out", "type": "email", "to": "fieldop.home@outlook.com", "save-as": "test outlook",
         "seq": "29968149", "body": "contact save", "time": t},
        {"direction": "in", "type": "reply", "outside": "29968149 sent",
         "body": 'Email to outlook "contact save" sent.', "time": t.replace(minute=10)},
        {"direction": "in", "type": "reply", "outside-from": "outlook", "body": "Roger all went through.",
         "time": t.replace(minute=16)},
    ]


class HomeName(unittest.TestCase):
    def setUp(self):
        self.st = outside_field.Store(Path(tempfile.mkdtemp()) / "outside.json")
        self.st.set_contacts(["test outlook", "test 2 outlook"])     # sending with save-as adds them
        self.addCleanup(threads.set_aliases, {})

    def keys(self, c):
        threads.set_aliases(self.st.aliases)
        seqs = threads.outside_seqs(c)
        return [threads.thread_key(x, "AG7JC", ["AG7JC-2"], seqs) for x in c]

    def test_split_before(self):
        k = self.keys(chat())
        self.assertNotEqual(k[0], k[2])                   # what happened on the air

    def test_learned_from_the_sent_answer(self):
        self.assertEqual(outside_field.learn_home_names(chat(), self.st), [("outlook", "test outlook")])
        k = self.keys(chat())
        self.assertEqual(k, ["@test outlook"] * 3)
        self.assertEqual(outside_field.learn_home_names(chat(), self.st), [])     # once
        self.assertEqual(outside_field.Store(self.st.path).aliases["outlook"], "test outlook")

    def test_same_name_learns_nothing(self):
        c = chat()
        c[1]["body"] = 'Email to test outlook "contact save" sent.'
        self.assertEqual(outside_field.learn_home_names(c, self.st), [])

    def test_text_and_no_subject(self):
        c = chat()
        c[0]["type"], c[1]["body"] = "sms", "Text to outlook sent."
        self.assertEqual(outside_field.learn_home_names(c, self.st), [("outlook", "test outlook")])

    def test_other_answers_ignored(self):
        c = chat()
        c[1]["outside"], c[1]["body"] = "29968149 failed", "Email to outlook failed: bounced."
        self.assertEqual(outside_field.learn_home_names(c, self.st), [])

    def test_two_of_yours_for_one_address_no_flapping(self):
        c = chat()
        t = c[2]["time"]
        c += [{"direction": "out", "type": "email", "to": "fieldop.home@outlook.com", "save-as": "test 2 outlook",
               "seq": "29968181", "body": "test 2", "time": t.replace(minute=41)},
              {"direction": "in", "type": "reply", "outside": "29968181 sent",
               "body": 'Email to outlook "test 2" sent.', "time": t.replace(minute=42)}]
        self.assertEqual(outside_field.learn_home_names(c, self.st), [("outlook", "test 2 outlook")])
        for _ in range(3):                                # every redraw: nothing more to learn
            self.assertEqual(outside_field.learn_home_names(c, self.st), [])


if __name__ == "__main__":
    unittest.main()
