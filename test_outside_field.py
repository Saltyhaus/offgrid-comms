"""Outside mail from the field: key store, message numbers, statuses, and a
round trip through home's outside_mail (from ../outside-mail) when present."""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hf_mail  # noqa: E402
import outside_auth as oa  # noqa: E402
import outside_field as of  # noqa: E402

HOME_SIDE = os.environ.get("OUTSIDE_MAIL_SRC", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                            "..", "outside-mail"))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.p = Path(tempfile.mkdtemp()) / "outside.json"
        self.st = of.Store(self.p)

    def test_key_once_private(self):
        self.assertFalse(self.st.has_key)
        with self.assertRaises(ValueError):
            self.st.set_key("ABCD")
        k = oa.new_secret()
        self.st.set_key(oa.pretty(k).lower())                 # pasted with dashes, lowercase
        self.assertEqual(of.Store(self.p).d["key"], k)
        self.assertEqual(oct(self.p.stat().st_mode & 0o777), "0o600")

    def test_numbers_only_go_up_and_survive(self):
        self.st.set_key(oa.new_secret())
        a = self.st.take_seq()
        b = of.Store(self.p).take_seq()
        self.assertEqual(b, a + 1)
        self.assertGreaterEqual(a, oa.first_seq() - 1)

    def test_build_checks(self):
        with self.assertRaises(ValueError):
            self.st.build("AG7JC-3", "email", "sam", "hi")     # no key
        self.st.set_key(oa.new_secret())
        for kind, to, body in (("email", "", "hi"), ("email", "sam", "  \n "), ("sms", "sam", "x" * 500)):
            with self.assertRaises(ValueError):
                self.st.build("AG7JC-3", kind, to, body)
        text, seq = self.st.build("AG7JC-3", "email", "sam", "Made camp", subject="Arrived")
        h, _ = oa.parse(text)
        self.assertEqual(h["callsign"], "AG7JC-3")
        self.assertEqual(h["seq"], str(seq))
        ok, why, _ = oa.check(text, lambda s: self.st.d["key"], lambda s: 0)
        self.assertTrue(ok, why)

    def test_contacts(self):
        self.st.set_contacts([" Sam ", "alex", "sam", ""])
        self.assertEqual(of.Store(self.p).contacts, ["Sam", "alex"])


class Status(unittest.TestCase):
    def test_from_home_replies(self):
        msgs = [{"outside": "100 held", "time": datetime(2026, 1, 1, 10)},
                {"outside": "100 sent", "time": datetime(2026, 1, 1, 11)},
                {"outside": "101 refused", "time": datetime(2026, 1, 1, 9)},
                {"body": "plain reply", "time": datetime(2026, 1, 1, 8)}]
        st = of.statuses(msgs)
        self.assertEqual(st, {100: "sent", 101: "refused"})
        self.assertEqual(of.status_of({"seq": "100"}, st), "done")
        self.assertEqual(of.status_of({"seq": "101"}, st), "refused")
        self.assertEqual(of.status_of({"seq": "102", "status": "sent"}, st), "sent")
        self.assertEqual(of.status_of({"seq": "103", "status": "queued"}, st), "queued")


class SameSecond(unittest.TestCase):
    def test_never_overwrites_a_saved_copy(self):
        out, sent = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        p1 = hf_mail.queue_message(out, "AG7JC", "one\n", sent)
        hf_mail.save_sent_copy(sent, p1, "one\n")
        p1.unlink()                                       # delivered
        p2 = hf_mail.queue_message(out, "AG7JC", "two\n", sent)
        self.assertNotEqual(p1.name, p2.name)


class Poll(unittest.TestCase):
    def test_poll_file(self):
        self.assertEqual(hf_mail.parse_message(hf_mail.build_poll("ag7jc-3"))["type"], "poll")


@unittest.skipUnless(os.path.exists(os.path.join(HOME_SIDE, "outside_mail.py")), "home side not alongside")
class RoundTrip(unittest.TestCase):
    """The field station's file, read by home's real code."""

    def test_field_to_home_and_back(self):
        sys.path.insert(0, HOME_SIDE)
        import outside_mail as om
        etc, var = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        key = oa.new_secret()
        (etc / "keys.json").write_text(json.dumps({"AG7JC-3": key}))
        (etc / "addressbook.json").write_text(json.dumps({"contacts": {"sam": {"email": "sam@example.com"}}}))
        st = of.Store(Path(tempfile.mkdtemp()) / "o.json")
        st.set_key(oa.pretty(key))
        text, seq = st.build("AG7JC-3", "email", "Sam", "Made camp at the lake.\n", subject="Arrived")
        sent, replies = [], []
        out = om.handle(text, lambda c, f, body: replies.append(body), etc=etc, var=var,
                        senders={"email": lambda c, s, r, a, n: sent.append((a, r["subject"]))})
        self.assertEqual(sent, [("sam@example.com", "Arrived")], out)
        reply = hf_mail.parse_message(replies[0])
        self.assertEqual(of.statuses([{**reply, "time": datetime.now()}]), {seq: "sent"})

    def test_byte_identical_auth_module(self):
        a = Path(HOME_SIDE, "outside_auth.py").read_bytes()
        b = Path(os.path.dirname(os.path.abspath(__file__)), "outside_auth.py").read_bytes()
        self.assertEqual(a, b, "the two copies of outside_auth.py differ -- keep them identical")


if __name__ == "__main__":
    unittest.main()


class EmailReplies(unittest.TestCase):
    MSG = ("type: reply\ncallsign: AG7JC-3\noutside-from: sam\noutside-kind: email\noutside-re: 2954131\n"
           "outside-subject: Re: [AG7JC-3 via HF] Arrived\n\nGlad you made it!\n")

    def test_parsed_and_shown_as_from_the_contact(self):
        import hf_mail
        m = hf_mail.parse_message(self.MSG)
        self.assertEqual(of.from_outside(m), "sam")
        self.assertEqual(m["body"], "Glad you made it!")
        self.assertEqual(of.statuses([m]), {})          # not a status reply
        from datetime import datetime
        m["time"] = datetime(2026, 11, 18, 14, 0)
        self.assertIn("✉ sam via HOME: Glad you made it!", hf_mail.format_inbox_line(m))

    def test_reply_subject(self):
        rs = of.reply_subject
        self.assertEqual(rs("Re: [AG7JC-3 via HF] Arrived"), "Re: Arrived")
        self.assertEqual(rs("RE: Re: [AG7JC-3 via HF] Re: Arrived"), "Re: Arrived")
        self.assertEqual(rs(""), "")
        self.assertEqual(rs(None), "")

    def test_ordinary_home_reply_is_not_from_outside(self):
        import hf_mail
        self.assertIsNone(of.from_outside(hf_mail.parse_message("type: reply\ncallsign: X\n\nhi")))


class Addresses(unittest.TestCase):
    def test_is_address(self):
        self.assertTrue(of.is_address("email", "desk@example.org"))
        self.assertFalse(of.is_address("email", "sam"))
        self.assertTrue(of.is_address("sms", "+1 (619) 555-0100"))
        self.assertFalse(of.is_address("sms", "sam"))

    def test_save_as_header_only_for_addresses(self):
        d = tempfile.mkdtemp()
        st = of.Store(Path(d) / "o.json")
        st.set_key(oa.new_secret())
        text, _ = st.build("AG7JC-3", "email", "desk@example.org", "hi", subject="s", save_as="Ranger  Desk")
        self.assertIn("\nsave-as: Ranger Desk\n", text)
        self.assertIn("Ranger Desk", st.contacts)
        text, _ = st.build("AG7JC-3", "email", "sam", "hi", save_as="x")
        self.assertNotIn("save-as", text)
