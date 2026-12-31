"""A missed call reads as a retry in amber, red only after three in a row (Dec 22)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import hf_mail
import page_plan
import status_bar


class Words(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(hf_mail.noanswer_from_text("NO ANSWER AG7JC -- retry 121 s"), ("AG7JC", 121))
        self.assertIsNone(hf_mail.noanswer_from_text("LOST MERCURY"))

    def test_first_miss_with_key_change(self):
        text, sentence, soft = hf_mail.noanswer_words("AG7JC", 1, "home's", 137)
        self.assertEqual(text, "AG7JC: TRYING HOME'S KEY · retry 2:17")
        self.assertEqual(sentence, "Trying home's key on AG7JC · next call in 2:17")
        self.assertTrue(soft)

    def test_counts_then_red(self):
        self.assertEqual(hf_mail.noanswer_words("AG7JC", 1, None, 60)[0], "NO ANSWER AG7JC · retry 1:00")
        self.assertTrue(hf_mail.noanswer_words("AG7JC", 2, None, 60)[2])
        text, _s, soft = hf_mail.noanswer_words("AG7JC", 3, "home's", 5)
        self.assertEqual(text, "NO ANSWER AG7JC ×3 · retry 0:05")
        self.assertFalse(soft)

    def test_status_bar_word(self):
        m = status_bar.model({"hf_on": True, "mercury": {"running": True, "link": "red",
                                                           "text": "HF: No answer from AG7JC ×3 · next call in 1:00"}})
        words = [i["words"] for grp in m["groups"] for i in grp]
        self.assertIn("No answer", words)


class Panel(unittest.TestCase):
    def win(self):
        lab = SimpleNamespace(text="", set_label=lambda t: setattr(lab, "text", t))
        lights = {"link": SimpleNamespace(c=None, set_color=lambda c: setattr(lights["link"], "c", c)),
                  "tx": SimpleNamespace(set_color=lambda c: None)}
        w = SimpleNamespace(cfg={"mercury": {"mycall": "AG7JC-3"}}, mail_link_label=lab,
                            mail_signal_label=SimpleNamespace(set_label=lambda t: None), lights=lights,
                            _update_status_line=lambda: None, _retry_timer=1)
        for name in ("_set_mail_link", "_retry_tick", "_retry_timer_start"):
            setattr(w, name, getattr(page_plan.PlanMixin, name).__get__(w))
        return w

    def test_three_misses(self):
        w = self.win()
        with mock.patch.object(page_plan, "set_text_color"):
            w._retry_key = "home's"
            w._set_mail_link("failed", "NO ANSWER AG7JC -- retry 121 s")
            self.assertIn("TRYING HOME'S KEY", w.mail_link_label.text)
            self.assertEqual(w.lights["link"].c, "orange")
            w._set_mail_link("idle", "IDLE")
            w._set_mail_link("failed", "NO ANSWER AG7JC -- retry 121 s")
            self.assertEqual(w.lights["link"].c, "orange")
            w._set_mail_link("failed", "NO ANSWER AG7JC -- retry 121 s")
            self.assertEqual(w.lights["link"].c, "red")
            self.assertIn("×3", w.mail_link_label.text)
            w._set_mail_link("connected", "CONNECTED AG7JC-3 ↔ AG7JC")
            w._set_mail_link("failed", "NO ANSWER AG7JC -- retry 121 s")
            self.assertEqual(w.lights["link"].c, "orange")          # answered in between: starts over

    def test_other_failures_stay_red(self):
        w = self.win()
        with mock.patch.object(page_plan, "set_text_color"):
            w._set_mail_link("failed", "LOST MERCURY")
        self.assertEqual(w.lights["link"].c, "red")
        self.assertEqual(w.mail_link_label.text, "LOST MERCURY")


if __name__ == "__main__":
    unittest.main()
