"""Patch 111: standing in for home holds a station's email/text for the outside."""

import tempfile
import unittest
from pathlib import Path

import standin


class HoldsOutside(unittest.TestCase):
    def test_email_and_text_are_for_home(self):
        for kind, to in (("email", "someone@example.com"), ("sms", "+15555550100")):
            m = {"callsign": "AG7JC-3", "type": kind, "to": to}
            self.assertTrue(standin.holds_for_home(m, "AG7JC-4", "AG7JC"), kind)

    def test_others_unchanged(self):
        self.assertTrue(standin.holds_for_home({"callsign": "AG7JC-3", "type": "report"}, "AG7JC-4", "AG7JC"))
        self.assertFalse(standin.holds_for_home({"callsign": "AG7JC-3", "type": "report", "to": "AG7JC-2"},
                                                "AG7JC-4", "AG7JC"))
        self.assertFalse(standin.holds_for_home({"callsign": "AG7JC-3", "type": "poll"}, "AG7JC-4", "AG7JC"))
        self.assertFalse(standin.holds_for_home({"callsign": "AG7JC-4", "type": "email", "to": "x@y.z"},
                                                "AG7JC-4", "AG7JC"))        # our own

    def test_pass_on_holds_the_email(self):
        with tempfile.TemporaryDirectory() as d:
            inc, out = Path(d, "in"), Path(d, "out")
            inc.mkdir()
            out.mkdir()
            text = ("type: email\ncallsign: AG7JC-3\nto: someone@example.com\nsubject: Arrived\n"
                    "seq: 7\ntag: abc\n\nMade camp.\n")
            (inc / "msg_1.txt").write_text(text)
            mc = {"acting_home": "AG7JC", "incoming_dir": str(inc), "outgoing_dir": str(out), "peers": ["AG7JC"]}
            m = {"file": "msg_1.txt", "callsign": "AG7JC-3", "type": "email", "to": "someone@example.com",
                 "subject": "Arrived"}
            log = {}
            done = standin.pass_on([m], "AG7JC-4", mc, log)
            self.assertEqual(len(done), 1)
            self.assertEqual((done[0][1], done[0][3]), ("AG7JC", True))
            held = standin.held(mc)
            self.assertEqual(len(held), 1)
            body = held[0].read_text()
            for line in ("type: email", "to: someone@example.com", "subject: Arrived", "Made camp."):
                self.assertIn(line, body)                              # what home checks is untouched
            self.assertEqual(log["msg_1.txt"]["held"], True)


if __name__ == "__main__":
    unittest.main()
