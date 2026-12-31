"""Signal history from the connector's own lines."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hf_mail  # noqa: E402
import signal_log as sl  # noqa: E402


def utc(h):
    return datetime(2026, 11, 18, h, 5, tzinfo=timezone.utc).timestamp()


class Feed(unittest.TestCase):
    def setUp(self):
        self.log = sl.SignalLog("AG7JC-3", Path(tempfile.mkdtemp()) / "s.jsonl")

    def feed(self, lines, now):
        out = []
        for line in lines:
            st = hf_mail.link_state_from_line(line)
            if st:
                r = self.log.on_state(*st, now=now)
                if r:
                    out.append(r)
            act = hf_mail.activity_from_line(line)
            if act:
                self.log.on_activity(*act)
        return out

    def test_a_contact_from_real_lines(self):
        self.log.set_freq(7106500)
        self.feed(["CONNECTING... CONNECT AG7JC-3 AG7JC", "TNC: CONNECTED AG7JC-3 AG7JC",
                   "SN 4.5", "BITRATE (16) 30 BPS", "SN 7.5", "BITRATE (100) 63 BPS"], utc(15))
        recs = self.feed(["TNC: DISCONNECTED"], utc(15) + 95)
        r = recs[0]
        self.assertEqual((r["peer"], r["band"], r["result"], r["bps"], r["snr"], r["snr_best"], r["dur"]),
                         ("AG7JC", "40m", "contact", 63, 6.0, 7.5, 95))
        self.assertEqual(self.log.records(peer="ag7jc"), [r])

    def test_unanswered_call(self):
        self.log.set_freq(14105000)
        recs = self.feed(["Call to AG7JC failed, retrying in 143 s (2 unanswered in a row)."], utc(3))
        self.assertEqual((recs[0]["result"], recs[0]["band"], recs[0]["peer"]), ("no answer", "20m", "AG7JC"))

    def test_summary_best_band_first(self):
        w = self.log._write
        for h, bps in ((15, 63), (16, 63), (2, 30)):
            w({"t": utc(h), "peer": "AG7JC", "freq": 7106500, "result": "contact", "snr": 5.0, "bps": bps})
        w({"t": utc(4), "peer": "AG7JC", "freq": 7106500, "result": "no answer"})
        w({"t": utc(20), "peer": "AG7JC", "freq": 14105000, "result": "no answer"})
        w({"t": utc(21), "peer": "AG7JC", "freq": 14105000, "result": "contact", "bps": 30})
        rows = sl.summary(self.log.records())
        self.assertEqual(rows[0][0], "40m")                      # 3 of 4 beats 1 of 2
        self.assertIn("3/4 got through", rows[0][1])
        self.assertIn("up to 63 bps", rows[0][1])
        self.assertIn("best 15z, 16z", rows[0][1])
        self.assertIn("1/2 got through", rows[1][1])
        self.assertIn("AG7JC on 20m", sl.last_contact(self.log.records()))     # 21z is the newest
        w({"t": utc(1), "peer": "AG7JC", "freq": 7106500, "result": "contact", "bps": 30})   # older, written last
        self.assertIn("AG7JC on 20m", sl.last_contact(self.log.records()))

    def test_bands(self):
        self.assertEqual(sl.band_of(7106500), "40m")
        self.assertEqual(sl.band_of(0), "?")
        self.assertEqual(sl.band_of(27185000), "27.185 MHz")

    def test_trimmed(self):
        for i in range(sl.KEEP + 120):
            self.log._write({"t": i, "peer": "AG7JC", "result": "no answer"})
        self.assertLessEqual(len(self.log.records(limit=10_000)), sl.KEEP + 100)


if __name__ == "__main__":
    unittest.main()
