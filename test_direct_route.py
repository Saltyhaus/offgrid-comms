"""Calling a field station directly instead of via home."""

import unittest

import hf_mail
import threads


class Direct(unittest.TestCase):
    MC = {"mycall": "AG7JC-2", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-3", "ag7jc-4"],
          "direct_peers": ["N6DEMO", "AG7JC-3"]}

    def test_all_peers_home_first_no_self_no_repeats(self):
        self.assertEqual(hf_mail.all_peers(self.MC), ["AG7JC", "AG7JC-3", "AG7JC-4", "N6DEMO"])
        self.assertEqual(hf_mail.all_peers({"mycall": "AG7JC-4"}), [])        # no home set: never a made-up one on the air

    def test_direct_header_and_back_to_via_home(self):
        c = hf_mail.build_message("AG7JC-2", "hello", to="AG7JC-4", direct=True)
        m = hf_mail.parse_message(c)
        self.assertEqual((m["to"], m["route"]), ("AG7JC-4", "direct"))
        v = hf_mail.parse_message(hf_mail.without_direct(c))
        self.assertEqual(v["to"], "AG7JC-4")
        self.assertNotIn("route", v)
        self.assertEqual(v["body"], "hello")
        self.assertNotIn("route", hf_mail.build_message("AG7JC-2", "x", to="AG7JC-4"))
        self.assertNotIn("route", hf_mail.build_message("AG7JC-2", "x", direct=True))   # no 'to': home

    def test_threads(self):
        st = ["AG7JC-2", "AG7JC-3", "AG7JC-4"]
        # at AG7JC-4: a message straight from AG7JC-2 goes in AG7JC-2's conversation
        x = {"direction": "in", "type": "report", "callsign": "AG7JC-2", "to": "AG7JC-4", "route": "direct"}
        self.assertEqual(threads.thread_key(x, "AG7JC", st), "AG7JC-2")
        # relayed ones as before; home's own and its replies in HOME
        self.assertEqual(threads.thread_key({"direction": "in", "type": "report", "callsign": "AG7JC-3",
                                             "relayed_by": "AG7JC"}, "AG7JC", st), "AG7JC-3")
        self.assertEqual(threads.thread_key({"direction": "in", "type": "report", "callsign": "AG7JC"},
                                            "AG7JC", st), "AG7JC")
        self.assertEqual(threads.thread_key({"direction": "in", "type": "reply", "callsign": "AG7JC-2"},
                                            "AG7JC", st), "AG7JC")
        self.assertEqual(threads.thread_key({"direction": "in", "type": "report", "callsign": "N1CALL"},
                                            "AG7JC", st), "AG7JC")
        # at AG7JC-2: my direct message sits in AG7JC-4's conversation
        self.assertEqual(threads.thread_key({"direction": "out", "to": "AG7JC-4", "route": "direct"},
                                            "AG7JC", st), "AG7JC-4")


if __name__ == "__main__":
    unittest.main()
