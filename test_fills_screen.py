"""A saved window about as wide as the screen opens maximized (Dec 22: the tablet ran off the right edge)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import gtk_app


def mons(*sizes):
    items = [SimpleNamespace(get_geometry=lambda w=w, h=h: SimpleNamespace(width=w, height=h)) for w, h in sizes]
    lm = SimpleNamespace(get_n_items=lambda: len(items), get_item=lambda i: items[i])
    return SimpleNamespace(get_monitors=lambda: lm)


class FillsScreen(unittest.TestCase):
    def check(self, w, h, *screens):
        with mock.patch.object(gtk_app.Gdk.Display, "get_default", return_value=mons(*screens)):
            return gtk_app.OffGridWindow._fills_screen(w, h)

    def test_tablet(self):
        self.assertTrue(self.check(1280, 760, (1280, 800)))      # saved with the dock hidden
        self.assertFalse(self.check(1000, 700, (1280, 800)))

    def test_laptop_default_left_alone(self):
        self.assertFalse(self.check(900, 1000, (1920, 1080)))
        self.assertTrue(self.check(900, 1200, (1920, 1080)))     # taller than the screen


if __name__ == "__main__":
    unittest.main()
