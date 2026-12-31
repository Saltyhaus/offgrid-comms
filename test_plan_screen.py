"""Patch 104: the Console Plan & Nets screen (pure parts)."""

import os
import time
import unittest
from datetime import datetime, timedelta, timezone

import comm_plans as cp

NOW = datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc)      # Thu 12:00 local (PST)


def setUpModule():
    global _tz
    _tz = os.environ.get("TZ")
    os.environ["TZ"] = "America/Los_Angeles"                  # 'today' is a local day
    time.tzset()


def tearDownModule():
    if _tz is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = _tz
    time.tzset()


def plan(*nets, enabled=True):
    return {"name": "Family", "enabled": enabled, "nets": list(nets)}


def net(name, windows, mode="Voice", freq=7.24, min_level=1):
    return {"name": name, "mode": mode, "freq_mhz": freq, "windows": cp.parse_windows(windows),
            "min_level": min_level}


class Today(unittest.TestCase):
    def test_states_in_order(self):
        p = plan(net("Morning", "daily 16:00-16:30"), net("Noon", "daily 19:45-20:15"),
                 net("Evening", "fri 03:30-04:30"), net("Late", "fri 05:00-05:30"))
        got = [(x["net"]["name"], x["state"]) for x in cp.today_windows([p], now=NOW)]
        self.assertEqual(got, [("Morning", "done"), ("Noon", "live"), ("Evening", "next"), ("Late", "later")])

    def test_only_enabled_and_level(self):
        self.assertEqual(cp.today_windows([plan(net("X", "daily 22:00-23:00"), enabled=False)], now=NOW), [])
        p = plan(net("Quiet", "daily 22:00-23:00", min_level=3))
        self.assertEqual(cp.today_windows([p], now=NOW, level=1), [])
        self.assertEqual(len(cp.today_windows([p], now=NOW, level=3)), 1)

    def test_not_tomorrow(self):
        p = plan(net("Tomorrow", "sat 18:00-19:00"))        # Sat 10:00 local -- tomorrow
        self.assertEqual(cp.today_windows([p], now=NOW), [])


class Bits(unittest.TestCase):
    def test_voice(self):
        self.assertTrue(cp.is_voice("Voice") and cp.is_voice("lsb"))
        self.assertFalse(cp.is_voice("JS8") or cp.is_voice("Mercury"))

    def test_countdown(self):
        self.assertEqual(cp.countdown(NOW + timedelta(hours=2, minutes=50, seconds=12), NOW), "02:50:12")
        self.assertEqual(cp.countdown(NOW - timedelta(minutes=1), NOW), "00:00:00")
        self.assertEqual(cp.countdown(NOW + timedelta(hours=30), NOW), "30:00:00")


if __name__ == "__main__":
    unittest.main()
