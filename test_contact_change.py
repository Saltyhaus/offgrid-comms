"""Signed contact-change requests (Dec 23 2026): the change line is in the signed text."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import outside_auth as oa
import outside_field
import threads


class Auth(unittest.TestCase):
    def setUp(self):
        self.k = oa.new_secret()

    def check(self, text):
        return oa.check(text, lambda s: self.k, lambda s: 0)

    def test_signed_and_checked(self):
        t = oa.build(self.k, "AG7JC-2", 7, "contact", "casey", "Change it.", change="email=Casey@Example.ORG")
        self.assertIn("change: email=casey@example.org", t)
        ok, why, req = self.check(t)
        self.assertTrue(ok, why)
        self.assertEqual(req["change"], "email=casey@example.org")

    def test_change_cant_be_altered(self):
        t = oa.build(self.k, "AG7JC-2", 7, "contact", "casey", "Change it.", change="email=h@example.org")
        ok, why, _ = self.check(t.replace("h@example.org", "evil@example.org"))
        self.assertFalse(ok)
        self.assertIn("bad tag", why)

    def test_only_on_contact(self):
        with self.assertRaises(ValueError):
            oa.build(self.k, "AG7JC-2", 7, "contact", "casey", "x")
        with self.assertRaises(ValueError):
            oa.build(self.k, "AG7JC-2", 7, "email", "casey", "x", change="email=h@example.org")
        e = oa.build(self.k, "AG7JC-2", 8, "email", "casey", "hi", subject="s")
        ok, why, _ = self.check(e.replace("subject: s", "subject: s\nchange: email=h@example.org"))
        self.assertFalse(ok)

    def test_old_requests_sign_the_same(self):
        self.assertEqual(oa.canonical("AG7JC-2", 5, "email", "Sam", "Hi", "text"),
                         "\n".join(["OUTSIDE1", "AG7JC-2", "5", "email", "sam", "Hi", "text"]))

    def test_norm(self):
        self.assertEqual(oa.norm_change("sms = +1 (619) 555-0100"), "sms=+16195550100")
        self.assertEqual(oa.norm_change("name=  Casey   M "), "name=Casey M")
        for bad in ("email=nope", "phone=+1619", "sms=6195550100", "email="):
            with self.assertRaises(ValueError):
                oa.norm_change(bad)


class Field(unittest.TestCase):
    def setUp(self):
        self.st = outside_field.Store(Path(tempfile.mkdtemp()) / "o.json")
        self.st.set_key(oa.pretty(oa.new_secret()))
        self.st.set_contacts(["casey"])
        self.addCleanup(threads.set_aliases, {})

    def test_build_and_thread(self):
        text, seq = self.st.build("AG7JC-2", "contact", "casey", "Change casey's email.",
                                  change="email=h2@example.org")
        import hf_mail
        x = {**hf_mail.parse_message(text), "direction": "out", "time": datetime.now()}
        self.assertEqual(x["change"], "email=h2@example.org")
        self.assertEqual(threads.thread_key(x, "AG7JC", []), "@casey")
        ans = {"direction": "in", "type": "reply", "outside": f"{seq} held", "time": datetime.now()}
        self.assertEqual(threads.thread_key(ans, "AG7JC", [], threads.outside_seqs([x])), "@casey")

    def test_applied_once_home_changes_it(self):
        x = {"direction": "out", "type": "contact", "to": "casey", "change": "email=h2@example.org", "seq": "9"}
        self.assertEqual(outside_field.apply_contact_changes([x], self.st, {9: "held"}), [])
        self.assertEqual(outside_field.apply_contact_changes([x], self.st, {9: "changed"}),
                         [("casey", "h2@example.org")])
        self.assertEqual(self.st.aliases["h2@example.org"], "casey")
        self.assertEqual(outside_field.apply_contact_changes([x], self.st, {9: "changed"}), [])
        self.assertEqual(outside_field.status_of(x, {9: "changed"}), "changed")
        self.assertIn("changed at home", outside_field.STATUS_TEXT["changed"])


if __name__ == "__main__":
    unittest.main()


class HomeRename(unittest.TestCase):
    def test_home_renamed(self):
        st = outside_field.Store(Path(tempfile.mkdtemp()) / "o.json")
        self.addCleanup(threads.set_aliases, {})
        st.set_contacts(["alex"])
        st.rename_contact("alex", "Josh Work")              # here first: home still 'alex'
        self.assertEqual(st.home_name("Josh Work"), "alex")
        x = {"direction": "out", "type": "contact", "to": "alex", "change": "name=Josh Work", "seq": "3"}
        self.assertEqual(outside_field.apply_contact_changes([x], st, {3: "held"}), [])
        self.assertEqual(st.home_name("Josh Work"), "alex")
        outside_field.apply_contact_changes([x], st, {3: "changed"})
        self.assertIsNone(st.home_name("Josh Work"))            # same name at home now
        self.assertEqual(outside_field.apply_contact_changes([x], st, {3: "changed"}), [])
        threads.set_aliases(st.aliases)
        self.assertEqual(threads.contact_key("alex"), "@josh work")   # old messages stay together


class Addresses(unittest.TestCase):
    def test_what_the_station_knows(self):
        st = outside_field.Store(Path(tempfile.mkdtemp()) / "o.json")
        self.addCleanup(threads.set_aliases, {})
        st.set_contacts(["alex"])
        self.assertEqual(st.addresses("alex"), {"email": None, "sms": None})     # home's: not on the air
        x = {"direction": "out", "type": "contact", "to": "alex", "change": "email=fieldop@protonmail.com",
             "seq": "29968727"}
        outside_field.apply_contact_changes([x], st, {29968727: "changed"})
        self.assertEqual(st.addresses("Alex")["email"], "fieldop@protonmail.com")
        y = {"direction": "out", "type": "contact", "to": "alex", "change": "email=new@example.org", "seq": "5"}
        z = {"direction": "out", "type": "contact", "to": "alex", "change": "sms=+16195550100", "seq": "6"}
        outside_field.apply_contact_changes([x, y, z], st, {29968727: "changed", 5: "changed", 6: "changed"})
        self.assertEqual(st.addresses("alex"), {"email": "new@example.org", "sms": "+16195550100"})
        st.rename_contact("alex", "Josh")
        self.assertEqual(st.addresses("Josh")["email"], "new@example.org")
        st.save_alias("Proton", "fieldop@proton.me", "email")
        self.assertEqual(st.addresses("Proton"), {"email": "fieldop@proton.me", "sms": None})


class FromSends(unittest.TestCase):
    def test_address_sent_with_save_as_is_known(self):
        st = outside_field.Store(Path(tempfile.mkdtemp()) / "o.json")
        self.addCleanup(threads.set_aliases, {})
        st.set_contacts(["test 2 outlook"])
        chat = [{"direction": "out", "type": "email", "to": "fieldop.home@outlook.com", "save-as": "test 2 outlook",
                 "seq": "1"}]
        st.rename_contact("test 2 outlook", "AG7JC-Outlook")
        outside_field.learn_home_names(chat, st)
        self.assertEqual(st.addresses("AG7JC-Outlook")["email"], "fieldop.home@outlook.com")

    def test_alex_from_the_dec24_files(self):
        """The real request and answer, through hf_mail's parser."""
        import hf_mail
        st = outside_field.Store(Path(tempfile.mkdtemp()) / "o.json")
        self.addCleanup(threads.set_aliases, {})
        st.set_contacts(["Alex"])
        req = hf_mail.parse_message("type: contact\nto: Alex\nchange: email=fieldop@protonmail.com\n"
                                    "seq: 29968727\nauth: AG7JC-2 29968727 ABCDEFGHIJ\n\n"
                                    "Change Alex's email to fieldop@protonmail.com.")
        ans = hf_mail.parse_message("type: reply\ncallsign: AG7JC-2\noutside: 29968727 changed\n\n"
                                    "Contact change #29968727 approved: alex's email is now "
                                    "fieldop@protonmail.com.")
        chat = [{**req, "direction": "out", "time": datetime(2026, 12, 24, 6, 47)},
                {**ans, "direction": "in", "time": datetime(2026, 12, 24, 6, 53)}]
        outside_field.apply_contact_changes(chat, st, outside_field.statuses(chat))
        self.assertEqual(st.addresses("Alex")["email"], "fieldop@protonmail.com")


class RenameAtHomeSticks(unittest.TestCase):
    def test_old_sent_answer_doesnt_bring_the_old_name_back(self):
        """Dec 24: after home renamed 'outlook' to "AG7JC's Outlook", every refresh learned 'outlook'
        again from an older sent answer and the rename was put back on (and logged) each time."""
        st = outside_field.Store(Path(tempfile.mkdtemp()) / "o.json")
        self.addCleanup(threads.set_aliases, {})
        st.set_contacts(["test outlook"])
        t = lambda m: datetime(2026, 12, 24, 7, m)
        chat = [{"direction": "out", "type": "email", "to": "fieldop.home@outlook.com", "save-as": "test outlook",
                 "seq": "1", "time": t(0)},
                {"direction": "in", "type": "reply", "outside": "1 sent", "time": t(5),
                 "body": 'Email to outlook "hi" sent.'}]
        outside_field.learn_home_names(chat, st)
        self.assertEqual(st.home_name("test outlook"), "outlook")
        st.rename_contact("test outlook", "AG7JC's Outlook")
        chat += [{"direction": "out", "type": "contact", "to": "outlook", "change": "name=AG7JC's Outlook",
                  "seq": "2", "time": t(10)},
                 {"direction": "in", "type": "reply", "outside": "2 changed", "time": t(20),
                  "body": "\"outlook\" is now \"AG7JC's Outlook\"."}]
        for _ in range(2):
            outside_field.learn_home_names(chat, st)
            outside_field.apply_contact_changes(chat, st, outside_field.statuses(chat))
        self.assertIsNone(st.home_name("AG7JC's Outlook"))
        self.assertEqual(outside_field.learn_home_names(chat, st), [])
        self.assertEqual(outside_field.apply_contact_changes(chat, st, outside_field.statuses(chat)), [])
        self.assertIsNone(st.home_name("AG7JC's Outlook"))
