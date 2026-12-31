"""Relay: one hop, never twice, never back, never on to home."""

import tempfile
import unittest
from pathlib import Path

import hf_mail
import relay


def msg(text):
    return hf_mail.parse_message(text)


class Relay(unittest.TestCase):
    def setUp(self):
        r = Path(tempfile.mkdtemp())
        self.mc = {"incoming_dir": str(r / "incoming"), "outgoing_dir": str(r / "outgoing")}
        Path(self.mc["incoming_dir"]).mkdir()

    def arrive(self, name, text):
        (Path(self.mc["incoming_dir"]) / name).write_text(text)
        m = msg(text)
        m["file"] = name
        return m

    def test_header_and_switching_routes(self):
        t = hf_mail.build_message("AG7JC-2", "hello", to="AG7JC-3", relay="ag7jc-4")
        self.assertEqual(msg(t)["relay"], "AG7JC-4")
        d = hf_mail.build_message("AG7JC-2", "hello", to="AG7JC-3", direct=True)
        v = msg(hf_mail.via_relay(d, "AG7JC-4"))
        self.assertEqual((v.get("route"), v["relay"], v["body"]), (None, "AG7JC-4", "hello"))
        self.assertNotIn("relay", msg(hf_mail.build_message("AG7JC-2", "x", relay="AG7JC-4")))   # no 'to': nothing to relay

    def test_relays_once_one_hop(self):
        m = self.arrive("msg_1.txt", hf_mail.build_message("AG7JC-2", "Meet at rally 2", category="status",
                                                           to="AG7JC-3", relay="AG7JC-4"))
        log = {}
        done = relay.relay_all([m], "AG7JC-4", self.mc, log)
        self.assertEqual([(to, p.parent.name) for _m, to, p in done], [("AG7JC-3", "AG7JC-3")])
        out = msg(done[0][2].read_text())
        self.assertEqual((out["callsign"], out["to"], out["relayed_by"], out["body"]),
                         ("AG7JC-2", "AG7JC-3", "AG7JC-4", "Meet at rally 2"))
        self.assertNotIn("relay", out)
        self.assertEqual(relay.relay_all([m], "AG7JC-4", self.mc, log), [])                 # only once
        self.assertEqual(relay.status(log["msg_1.txt"], {done[0][2].name}), "relaying")
        self.assertEqual(relay.status(log["msg_1.txt"], set()), "relayed")

    def test_not_relayed(self):
        cases = [
            hf_mail.build_message("AG7JC-2", "for me", to="AG7JC-4"),                       # it's for the relay
            hf_mail.build_message("AG7JC-2", "for home"),                                  # no 'to': home's
            hf_mail.build_message("AG7JC-2", "back", to="AG7JC-2"),                        # back to the sender
            hf_mail.build_message("AG7JC-2", "x", to="AG7JC-3", relay="AG7JC-9"),          # another relay named
            relay.forwarded(hf_mail.build_message("AG7JC-2", "x", to="AG7JC-3"), "AG7JC-9"),  # already relayed
            "type: poll\ncallsign: AG7JC-2\n\ncheck mail\n",
        ]
        ms = [self.arrive(f"m{i}.txt", t) for i, t in enumerate(cases)]
        self.assertEqual(relay.relay_all(ms, "AG7JC-4", self.mc, {}), [])

    def test_log_round_trip(self):
        relay.save_log(self.mc["incoming_dir"], {"a": {"to": "AG7JC-3"}})
        self.assertEqual(relay.load_log(self.mc["incoming_dir"]), {"a": {"to": "AG7JC-3"}})


if __name__ == "__main__":
    unittest.main()
