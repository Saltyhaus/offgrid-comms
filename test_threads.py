"""Conversations on the Messages tab."""

import unittest
from datetime import datetime, timedelta

import threads

T0 = datetime(2026, 11, 18, 12, 0)


def m(minutes, **kw):
    kw["time"] = T0 + timedelta(minutes=minutes)
    return kw


CHAT = [
    m(0, direction="out", type="email", to="Sam", seq="500", body="Made camp."),
    m(5, direction="in", type="reply", outside="500 sent", body='Email to sam "Arrived" sent.'),
    m(9, direction="in", type="reply", **{"outside-from": "sam"}, body="Glad you made it!"),
    m(10, direction="out", type="status", to="AG7JC-2", body="On 40m at 1800."),
    m(11, direction="in", type="status", callsign="AG7JC-2", relayed_by="AG7JC", body="Copy."),
    m(12, direction="in", type="reply", body="WX: clear."),
    m(13, direction="in", type="status", callsign="N4TEST", relayed_by="AG7JC", body="hello"),
    m(14, direction="out", type="sms", to="desk@example.org", seq="501", body="hi"),
]
ST = ["AG7JC", "AG7JC-2"]


class Threads(unittest.TestCase):
    def key(self, x):
        return threads.thread_key(x, "AG7JC", ST, threads.outside_seqs(CHAT))

    def test_where_messages_go(self):
        self.assertEqual([self.key(x) for x in CHAT],
                         ["@sam", "@sam", "@sam", "AG7JC-2", "AG7JC-2", "AG7JC", "AG7JC", "@desk@example.org"])

    def test_build(self):
        rows = threads.build(CHAT, "AG7JC", ST, contacts=["sam", "Casey"])
        self.assertEqual([r["key"] for r in rows],
                         ["AG7JC", "AG7JC-2", "@desk@example.org", "@sam", "@casey"])
        sam = rows[3]
        self.assertEqual((sam["title"], sam["note"], sam["last"]["body"]), ("sam", "Email", "Glad you made it!"))
        self.assertEqual(rows[2]["note"], "Text")
        self.assertIsNone(rows[4]["last"])                      # a contact with nothing yet still shows

    def test_preview(self):
        self.assertEqual(threads.preview(CHAT[3]), "You: On 40m at 1800.")
        self.assertTrue(threads.preview({"body": "x" * 200}).endswith("…"))


class Themes(unittest.TestCase):
    def test_every_theme_makes_css(self):
        import themes
        for key, _label in themes.CHOICES:
            css = themes.css(themes.resolve(key, system_dark=(key != "light")))
            self.assertIn("@define-color accent_color", css)
            self.assertNotIn("{p[", css)
        self.assertEqual(themes.resolve("system", False)["scheme"], "light")
        self.assertEqual(themes.resolve("nope")["label"], "Console (graphite)")   # unknown: the default


class Names(unittest.TestCase):
    def test_station_names(self):
        rows = threads.build(CHAT, "AG7JC", ST, names={"ag7jc-2": "MSI"})
        st = rows[1]
        self.assertEqual((st["key"], st["title"], st["note"]), ("AG7JC-2", "MSI", "AG7JC-2"))
        self.assertEqual(rows[0]["title"], "HOME")


class SaveAs(unittest.TestCase):
    def test_new_address_saved_as_a_contact_lands_in_that_conversation(self):
        from datetime import datetime
        import threads
        x = {"direction": "out", "type": "email", "to": "drew@example.org", "save-as": "Drew", "seq": "7",
             "time": datetime(2026, 12, 6, 12)}
        self.assertEqual(threads.thread_key(x, "AG7JC", []), "@drew")
        reply = {"direction": "in", "type": "reply", "outside": "7 sent", "time": datetime(2026, 12, 6, 12, 5)}
        self.assertEqual(threads.thread_key(reply, "AG7JC", [], threads.outside_seqs([x])), "@drew")
        rows = threads.build([x, reply], "AG7JC", [], contacts=["Drew"])
        drew = [r for r in rows if r["key"] == "@drew"]
        self.assertEqual(len(drew), 1)
        self.assertIs(drew[0]["last"], reply)
