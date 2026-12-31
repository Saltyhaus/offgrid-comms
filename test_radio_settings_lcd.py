"""Radio settings as LCDs (Dec 20): the header tags, a missing sound card in red, every note fits."""
import unittest
from unittest import mock

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Gtk
    import radio_settings_gtk as rsg
    HAVE = Gtk.init_check() if hasattr(Gtk, "init_check") else True
except (ImportError, ValueError):
    HAVE = False


def labels(widget):
    out = []
    if isinstance(widget, Gtk.Label):
        out.append(widget)
    c = widget.get_first_child()
    while c:
        out += labels(c)
        c = c.get_next_sibling()
    return out


@unittest.skipUnless(HAVE, "GTK not available")
class Panel(unittest.TestCase):
    def make(self, rc=None):
        w = mock.Mock()
        w.cfg = {"mercury": {"mycall": "AG7JC-3"}, "radios": {"FT-991A": rc or {"hamlib_model": 1035, "device": "/dev/x",
                 "baud": 38400}}, "rig_display": {}}
        w._radio = "FT-991A"
        w.stack.mercury_running = False
        w.stack.modem73_running = False
        w.stack.mercury_audio_device.return_value = "Device"
        w.stack._find_bin.return_value = None
        w.systems = None
        w.rig_display._source = None
        w.home_state.return_value = {"state": "away"}
        r = rsg.RadioSettings(w)
        r.radio = "FT-991A"
        with mock.patch("tx_audio.state", return_value={"error": "the sound card Device isn't plugged in here"}), \
             mock.patch("features.on", return_value=False), \
             mock.patch("mercury_crypto.station_pub", return_value=None), \
             mock.patch("mercury_crypto.peers", return_value=[]):
            r.fill()
        return r

    def test_header_and_red_card(self):
        r = self.make()
        self.assertEqual(r.title.get_label(), "FT-991A")
        tags = [l.get_label() for l in labels(r.tags)]
        self.assertEqual(tags[:2], ["HF OFF", "CAT --"])
        red = [l for l in labels(r.audio) if l.has_css_class("lit-red")]
        self.assertEqual([l.get_label() for l in red], ["NOT PLUGGED IN"])

    def test_notes_fit_and_cards(self):
        r = self.make()
        for l in labels(r.body):
            if l.get_wrap():
                self.assertLessEqual(l.get_max_width_chars(), rsg.NOTE_CHARS, l.get_label())
        mode = [l for l in labels(r.enc_lcd) if l.has_css_class("rig-tag")]
        self.assertEqual(mode[0].get_label(), "OFF")

    def test_long_interface_stays_short_on_the_header(self):
        r = self.make({"hamlib_model": 2050, "device": "/dev/x", "interface": "aioc", "ptt": "cat",
                       "rts": "OFF", "dtr": "OFF"})
        tags = [l.get_label() for l in labels(r.tags)]
        self.assertEqual(tags[2], "AIOC")                    # not the whole summary: the width stays put
        conn = [l.get_label() for l in labels(r.conn)]
        self.assertIn("PTT CAT · RTS/DTR held off", conn)


if __name__ == "__main__":
    unittest.main()
