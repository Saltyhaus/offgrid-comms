"""Standing in for home: a caller's wrong key on home's callsign is expected, not a key to compare (Dec 22)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import gtk_app
import mercury_crypto as mcr


def win(acting=True):
    mc = {"mycall": "AG7JC-4", "peers": ["AG7JC"], "field_stations": ["AG7JC-2", "AG7JC-4"]}
    if acting:
        mc.update(acting_home="AG7JC", acting_since=1)
    w = SimpleNamespace(cfg={"mercury": mc, "mercury_crypto": {}}, toast=mock.Mock())
    w._crypto_event = gtk_app.OffGridWindow._crypto_event.__get__(w)
    w._home_key_applies = lambda peer: False
    return w


class BadKey(unittest.TestCase):
    def feed(self, w, *lines):
        out = []
        for ln in lines:
            ev = mcr.event_from_line(ln)
            if ev:
                w._crypto_event(ev, out)
        return out

    def test_expected_while_standing_in(self):
        w = win()
        out = self.feed(w, "Incoming connection from AG7JC-2 on AG7JC (pending)",
                        "Connected to AG7JC-2; encryption handshake started as responder",
                        "[WRN] [crypto] handshake failed: wrong key, tampered or replayed")
        self.assertTrue(any("expected while answering as AG7JC" in ln for ln in out), out)
        w.toast.assert_not_called()

    def test_on_its_own_call_still_says_compare(self):
        w = win()
        out = self.feed(w, "Incoming connection from AG7JC-2 on AG7JC-4 (pending)",
                        "Connected to AG7JC-2; encryption handshake started as responder",
                        "[WRN] [crypto] handshake failed: wrong key, tampered or replayed")
        self.assertTrue(any("Compare fingerprints" in ln for ln in out), out)


if __name__ == "__main__":
    unittest.main()
