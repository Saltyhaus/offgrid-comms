"""Editing a net's time shows in the overlap at once: reminders and the Today list (Dec 20)."""
import types
import unittest
from datetime import datetime, timedelta, timezone

import comm_plans

NOW = datetime(2026, 12, 21, 4, 0, tzinfo=timezone.utc)


def hm(m):
    return (NOW + timedelta(minutes=m)).strftime("%H:%M")


def plan(name, a, b):
    return comm_plans.validate({"name": name, "enabled": True, "remind_min": 15, "nets": [
        {"name": name + " net", "freq_mhz": 146.52, "mode": "FM",
         "windows": [{"day": "daily", "start": hm(a), "end": hm(b)}]}]})


class Reminders(unittest.TestCase):
    def page(self):
        import page_plan
        asked = []
        w = types.SimpleNamespace(log_buf=1, _reminded=set(), _emcon=1, _log=lambda *_: None,
                                  ask=lambda title, body, *a, **k: asked.append((title, body)),
                                  app=types.SimpleNamespace(send_notification=lambda *a: None))
        cls = next(c for c in vars(page_plan).values() if isinstance(c, type) and hasattr(c, "_due_reminders"))
        run = lambda plans: cls._due_reminders(w, plans, 1)
        return run, asked

    def test_edit_to_overlap_reminds_again_with_it(self):
        from unittest import mock
        run, asked = self.page()
        with mock.patch("page_plan.datetime") as dt:
            dt.now.return_value = NOW
            run([plan("Alpha", 10, 40), plan("Bravo", 60, 90)])
            self.assertEqual(len(asked), 1)
            self.assertNotIn("Also on", asked[0][1])
            run([plan("Alpha", 10, 40), plan("Bravo", 60, 90)])        # nothing new: no second box
            self.assertEqual(len(asked), 1)
            run([plan("Alpha", 10, 40), plan("Bravo", 20, 50)])        # Bravo edited into Alpha's time
            self.assertEqual(len(asked), 2)
            self.assertIn("Also on during it: Bravo net", asked[1][1])
            run([plan("Alpha", 10, 40), plan("Bravo", 20, 50)])
            self.assertEqual(len(asked), 2)

    def test_overlapping(self):
        plans = [plan("Alpha", 10, 40), plan("Bravo", 20, 50), plan("Charlie", 45, 60)]
        a = [x for x in comm_plans.next_windows(plans, now=NOW) if x["plan"]["name"] == "Alpha"][0]
        self.assertEqual([y["net"]["name"] for y in comm_plans.overlapping(a, plans, now=NOW)], ["Bravo net"])


if __name__ == "__main__":
    unittest.main()
