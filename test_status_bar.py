"""Patch 91: the Console theme -- its icon status bar, palette and bundled font."""

import os
import unittest
from datetime import datetime, timedelta, timezone

import app_fonts
import status_bar
import themes

NOW = datetime(2026, 12, 3, 0, 40, tzinfo=timezone.utc)


def items(m):
    return {it["key"]: it for g in m["groups"] for it in g}


class StatusBarModel(unittest.TestCase):
    def test_all_quiet_when_fine(self):
        m = status_bar.model({"hf_on": True, "radio": "KX3", "cat": True,
                              "mercury": {"running": True, "link": "green", "text": "HF: Linked AG7JC"},
                              "now": NOW})
        it = items(m)
        self.assertEqual(it["cat"]["colour"], "green")
        self.assertEqual(it["mercury"]["colour"], "green")
        self.assertTrue(all(not x["words"] for x in it.values()))     # no words while fine
        self.assertEqual(m["lamp"], ("RX", "rx"))

    def test_only_red_gets_words(self):
        m = status_bar.model({"hf_on": True, "radio": "FT-991A", "cat": False,
                              "mercury": {"running": True, "link": "orange", "text": "Calling AG7JC…"},
                              "now": NOW})
        it = items(m)
        self.assertEqual(it["cat"]["colour"], "red")
        self.assertEqual(it["cat"]["words"], "No CAT")
        self.assertIn("FT-991A", it["cat"]["detail"])
        self.assertEqual(it["mercury"]["colour"], "orange")
        self.assertEqual(it["mercury"]["words"], "")

    def test_listening_counts_as_fine_and_failed_link_is_red(self):
        m = items(status_bar.model({"hf_on": True, "mercury": {"running": True, "link": "gray"}, "now": NOW}))
        self.assertEqual(m["mercury"]["colour"], "green")
        m = items(status_bar.model({"hf_on": True, "mercury": {"running": True, "link": "red"}, "now": NOW}))
        self.assertEqual((m["mercury"]["colour"], m["mercury"]["words"]), ("red", "Link failed"))

    def test_hf_off_is_gray_and_lamp_off(self):
        m = status_bar.model({"now": NOW})
        it = items(m)
        self.assertEqual(it["cat"]["colour"], "gray")
        self.assertEqual(it["mercury"]["colour"], "gray")
        self.assertEqual(m["lamp"], ("OFF", "off"))

    def test_tx_lamp(self):
        self.assertEqual(status_bar.model({"hf_on": True, "tx": True, "now": NOW})["lamp"], ("TX", "tx"))

    def test_outbox_badge(self):
        it = items(status_bar.model({"outbox": 2, "now": NOW}))
        self.assertEqual(it["outbox"]["badge"], 2)
        self.assertEqual(it["outbox"]["page"], "outbox")
        self.assertIsNone(items(status_bar.model({"now": NOW}))["outbox"]["badge"])

    def test_optional_icons(self):
        it = items(status_bar.model({"now": NOW}))
        for k in ("vhf", "gps", "battery"):
            self.assertNotIn(k, it)
        it = items(status_bar.model({"vhf": {"state": "aprs", "text": "APRS 144.390"}, "gps": "DM12",
                                     "battery": {"colour": "red", "label": "battery 8%"}, "now": NOW}))
        self.assertEqual(it["vhf"]["colour"], "green")
        self.assertIn("DM12", it["gps"]["detail"])
        self.assertEqual(it["battery"]["words"], "Battery 8%")

    def test_next_net(self):
        nw = {"net": {"name": "Evening net"}, "start": NOW + timedelta(hours=2, minutes=50), "live": False}
        m = status_bar.model({"net": nw, "now": NOW})
        self.assertTrue(m["net"]["text"].endswith("· 2:50"))
        self.assertIn("Evening net", m["net"]["title"])
        live = dict(nw, live=True)
        self.assertEqual(status_bar.model({"net": live, "now": NOW})["net"]["text"], "ON NOW")
        far = dict(nw, start=NOW + timedelta(days=3))
        self.assertIsNone(status_bar.model({"net": far, "now": NOW})["net"])

    def test_clock_has_local_and_utc(self):
        c = status_bar.clock(NOW)
        self.assertTrue(c.endswith("00:40 Z"))
        self.assertIn(" L · ", c)

    def test_emcon(self):
        m = status_bar.model({"emcon": 3, "emcon_name": "Reduced", "now": NOW})
        self.assertEqual((m["emcon"], m["emcon_name"]), (3, "Reduced"))


class Patch99(unittest.TestCase):
    def test_gps_always_shown(self):
        it = items(status_bar.model({"gps": {"present": False, "grid": None}, "now": NOW}))
        self.assertEqual(it["gps"]["colour"], "gray")
        it = items(status_bar.model({"gps": {"present": True, "grid": None}, "now": NOW}))
        self.assertEqual((it["gps"]["colour"], it["gps"]["detail"]), ("orange", "Searching for a fix."))
        it = items(status_bar.model({"gps": {"present": True, "grid": "DM12"}, "now": NOW}))
        self.assertEqual(it["gps"]["colour"], "green")

    def test_home_icon(self):
        it = items(status_bar.model({"home": {"call": "AG7JC", "colour": "green", "detail": "Heard 4 min ago."},
                                     "now": NOW}))
        self.assertEqual((it["home"]["colour"], it["home"]["title"]), ("green", "Home (AG7JC)"))
        self.assertNotIn("home", items(status_bar.model({"now": NOW})))

    def test_our_icons_ship(self):
        import os
        import status_bar_gtk as sbg
        for names in sbg.ICONS.values():
            path = os.path.join(sbg.ICON_DIR, "hicolor", "scalable", "actions", names[0] + ".svg")
            self.assertTrue(os.path.exists(path), path)


class ConsoleTheme(unittest.TestCase):
    def test_listed_and_default(self):
        self.assertIn("console", dict(themes.CHOICES))
        self.assertEqual(themes.DEFAULT, "console")           # Dec 31: the look in the README is the default

    def test_amber_was_ag7jc(self):
        self.assertEqual(dict(themes.CHOICES)["amber"], "Amber")
        self.assertNotIn("ag7jc", dict(themes.CHOICES))
        self.assertEqual(themes.name_of("ag7jc"), "amber")     # a station that picked AG7JC keeps its look
        self.assertIs(themes.resolve("ag7jc"), themes.THEMES["amber"])
        self.assertEqual(themes.name_of(None), "console")

    def test_palette_complete(self):
        need = set(themes.THEMES["dark"]) - {"console"}
        self.assertFalse(need - set(themes.THEMES["console"]))

    def test_css(self):
        c = themes.css(themes.THEMES["console"])
        self.assertIn("Share Tech Mono", c)
        self.assertIn("linear-gradient(#2D3137", c)          # graphite buttons
        self.assertIn(".sb-lamp.tx", c)
        other = themes.css(themes.THEMES["dark"])
        self.assertNotIn("linear-gradient(#2D3137", other)   # only Console gets the graphite buttons
        self.assertIn(".sbar", other)                        # the bar's own styles are in every theme


class Fonts(unittest.TestCase):
    def test_font_ships_with_licence(self):
        self.assertTrue(any(p.endswith("ShareTechMono-Regular.ttf") for p in app_fonts.files()))
        self.assertTrue(os.path.exists(os.path.join(app_fonts.FONT_DIR, "ShareTechMono-OFL.txt")))

    def test_register_counts_and_survives(self):
        calls = []

        class FC:
            class F:
                def __call__(self, cfg, path):
                    calls.append(path)
                    return 1
            FcConfigAppFontAddFile = F()
        self.assertEqual(app_fonts.register(loader=FC), len(app_fonts.files()))
        self.assertTrue(calls)

        def broken():
            raise OSError("no fontconfig")
        self.assertEqual(app_fonts.register(loader=broken), 0)
        self.assertEqual(app_fonts.register(folder="/nonexistent"), 0)


if __name__ == "__main__":
    unittest.main()
