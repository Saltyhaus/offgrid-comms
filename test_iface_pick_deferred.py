"""Dec 26: picking an interface for a radio (TX-500 -> LiNK500) crashed the app: the
pick refilled the same Interface list from inside its own notify::selected, and GTK
segfaulted. The switch now waits until GTK has finished the pick."""
import unittest
from unittest import mock

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
import profiles_gtk  # noqa: E402


class Deferred(unittest.TestCase):
    def test_switch_waits_for_gtk(self):
        fake = mock.Mock(_filling=False)
        with mock.patch.object(profiles_gtk.GLib, "idle_add") as idle:
            profiles_gtk.ProfilesWindow._iface_picked(fake, "TX-500")
        idle.assert_called_once_with(fake._iface_switch, "TX-500")
        fake._iface_switch_now.assert_not_called()            # nothing refilled inside the signal

    def test_refill_itself_isnt_a_pick(self):
        fake = mock.Mock(_filling=True)
        with mock.patch.object(profiles_gtk.GLib, "idle_add") as idle:
            profiles_gtk.ProfilesWindow._iface_picked(fake, "TX-500")
        idle.assert_not_called()

    def test_runs_once(self):
        fake = mock.Mock()
        self.assertFalse(profiles_gtk.ProfilesWindow._iface_switch(fake, "TX-500"))
        fake._iface_switch_now.assert_called_once_with("TX-500")


if __name__ == "__main__":
    unittest.main()
