"""Patch 95: the Console VHF screen."""

import unittest

import vhf_state as v

NOW = 1_800_000_000.0


def log(*items):
    """Like aprs_stats['log']: oldest first."""
    return sorted(({"t": NOW - ago, "dir": d, "line": line} for ago, d, line in items), key=lambda e: e["t"])


class Lines(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(v.parse_line("N0CALL-9>APDR16,WIDE1*,WIDE2-1:!3245.00N/11710.00W>"), ("N0CALL-9", "WIDE1"))
        self.assertEqual(v.parse_line("N0CALL>APRS,N6DEMO-10*,WIDE2*:>hi"), ("N0CALL", "WIDE2"))
        self.assertEqual(v.parse_line("N0CALL>APRS:>hi"), ("N0CALL", "direct"))


class Model(unittest.TestCase):
    def base(self, **kw):
        s = {"state": "aprs", "tnc": "TNC4", "call": "AG7JC-3", "freq_mhz": 144.39, "now": NOW,
             "started_at": NOW - 3600}
        s.update(kw)
        return v.model(s)

    def test_packets_in_last_ten_minutes(self):
        m = self.base(log=log((30, "rx", "A>B:x"), (300, "rx", "C>D,WIDE1*:x"), (900, "rx", "E>F:x")))
        self.assertEqual((m["packets"], m["lit"]), (2, 2))
        self.assertEqual(m["line2"], "LAST HEARD A VIA DIRECT")
        self.assertEqual(m["rx"], "rx")

    def test_off_is_dark(self):
        m = self.base(state="off", log=log((30, "rx", "A>B:x")))
        self.assertEqual((m["lit"], m["rx"]), (0, "ghost"))
        self.assertEqual(m["tags"][-1]["label"], "VHF OFF")

    def test_reminder(self):
        self.assertEqual(self.base()["reminder"]["text"], "SET ON RADIO · NOT CHECKED YET")
        m = self.base(checked_at=NOW - 60)
        self.assertTrue(m["reminder"]["text"].startswith("SET ON RADIO · CHECKED "))
        self.assertEqual(m["freq_hz"], 144390000)

    def test_quiet_warning(self):
        # sending for an hour, nothing heard in 20 minutes
        m = self.base(log=log((1200, "rx", "A>B:x"), (60, "tx", "AG7JC-3>APRS:>x")))
        self.assertEqual(m["reminder"]["look"], "warn")
        self.assertIn("IS THE RADIO ON 144.390?", m["reminder"]["text"])
        self.assertIn("20 MIN", m["reminder"]["text"])

    def test_no_warning_without_sending_or_soon_after_start(self):
        self.assertEqual(self.base(log=log((1200, "rx", "A>B:x")))["reminder"]["look"], "note")
        m = self.base(started_at=NOW - 300, log=log((60, "tx", "AG7JC-3>APRS:>x")))
        self.assertEqual(m["reminder"]["look"], "note")

    def test_tx_flash(self):
        self.assertEqual(self.base(log=log((1, "tx", "AG7JC-3>APRS:>x")))["tx"], "tx")
        self.assertEqual(self.base(log=log((10, "tx", "AG7JC-3>APRS:>x")))["tx"], "ghost")

    def test_beacon_and_next(self):
        m = self.base(pos_mode="auto", every_min=10, pos_at=NOW - 200)
        self.assertEqual(m["beacon"], {"label": "BEACON 10 MIN", "look": "lit-cyan"})
        self.assertTrue(m["line1"].endswith("· NEXT 6:40"))
        self.assertEqual(self.base(pos_mode="off")["beacon"]["label"], "BEACON OFF")

    def test_beacon_says_grid(self):
        m = self.base(pos_mode="auto", every_min=10, grid_only=True)
        self.assertEqual(m["beacon"], {"label": "BEACON 10 MIN · GRID", "look": "lit-cyan"})
        self.assertEqual(self.base(pos_mode="manual", grid_only=True)["beacon"]["label"], "BEACON BY HAND · GRID")
        # nothing going out: no GRID
        self.assertEqual(self.base(pos_mode="off", grid_only=True)["beacon"]["label"], "BEACON OFF")

    def test_bottom_row(self):
        m = self.base(gps=True, queued=2, igate=True, path="WIDE1-1")
        labels = {b["label"]: b["look"] for b in m["bottom"]}
        self.assertEqual(labels["GPS FIX"], "lit-green")
        self.assertEqual(labels["MSG 2"], "lit-amber")
        self.assertEqual(labels["IGATE"], "lit-cyan")
        self.assertIn("PATH WIDE1-1", labels)
        self.assertEqual(labels["NO CAT"], "dim")

    def test_tab_light(self):
        self.assertEqual(v.tab_light("aprs"), "green")
        self.assertEqual(v.tab_light("off", wanted=True), "orange")
        self.assertEqual(v.tab_light("off"), "gray")


if __name__ == "__main__":
    unittest.main()


class OffIsCalm(unittest.TestCase):
    """Dec 18: VHF off showed SET ON RADIO · NOT CHECKED YET with CONFIRM, and VHF OFF twice."""

    def test_no_reminder_when_off(self):
        m = v.model({"state": "off", "tnc": "UV-PRO", "freq_mhz": 144.39, "now": NOW})
        self.assertEqual(m["reminder"]["text"], "")
        self.assertIsNone(m["reminder"]["action"])
