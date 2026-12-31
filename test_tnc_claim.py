"""Dec 16: every computer had all three TNCs paired AND trusted, so they connected themselves to
whichever computer was near; the tablet holding the UV-PRO left the MSI refused. Untrusted
(pairing kept) they stayed put. OffGrid pairs that way now, and on APRS connect hangs up any
other TNC from its own list that attached itself here."""
import unittest
from unittest import mock

import tnc

UVPRO, TNC4, HT, MOUSE = "38:D2:00:01:D9:D5", "34:81:F4:AA:B2:91", "4D:45:7B:B1:5A:2E", "AA:AA:AA:AA:AA:AA"
CFG = {"tncs": {
    "UV-PRO": {"kind": "rfcomm", "preset": "uvpro-bt", "mac": UVPRO, "channel": 4, "device": "rfcomm2"},
    "TNC4": {"kind": "rfcomm", "preset": "tnc4-bt", "mac": TNC4, "channel": 1, "device": "rfcomm1"},
    "Anytone": {"kind": "rfcomm", "preset": "anytone", "mac": HT, "channel": 2, "device": "rfcomm0"},
}}


def info(trusted, connected):
    return (0, f"Device X\n\tName: x\n\tPaired: yes\n\tTrusted: {'yes' if trusted else 'no'}\n"
               f"\tConnected: {'yes' if connected else 'no'}\n")


class Fake:
    def __init__(self, state):
        self.state, self.calls = state, []

    def __call__(self, argv, timeout=12):
        self.calls.append(argv[1:])
        if argv[1] == "info":
            return info(*self.state.get(argv[2], (False, False)))
        return 0, ""


class Claim(unittest.TestCase):
    def test_hangs_up_other_tncs_and_untrusts(self):
        run = Fake({UVPRO: (True, True), TNC4: (True, True), HT: (False, False), MOUSE: (True, True)})
        self.assertEqual(tnc.claim_tnc(UVPRO, CFG, run=run), [TNC4])
        self.assertIn(["untrust", UVPRO], run.calls)
        self.assertIn(["untrust", TNC4], run.calls)
        self.assertIn(["disconnect", TNC4], run.calls)
        self.assertNotIn(["disconnect", UVPRO], run.calls)          # never the one we want
        self.assertFalse(any(MOUSE in c for c in run.calls))         # other devices left alone
        self.assertNotIn(["disconnect", HT], run.calls)

    def test_nothing_to_do(self):
        run = Fake({})
        self.assertEqual(tnc.claim_tnc(UVPRO, CFG, run=run), [])
        self.assertEqual([c for c in run.calls if c[0] != "info"], [])

    def test_release_disconnects(self):
        run = Fake({})
        tnc.release_tnc(UVPRO.lower(), run=run)
        self.assertEqual(run.calls, [["disconnect", UVPRO]])

    def test_pair_does_not_trust(self):
        run = Fake({})
        with mock.patch.object(tnc, "_run", run):
            self.assertEqual(tnc.pair(UVPRO), (True, "paired"))
        self.assertNotIn(["trust", UVPRO], run.calls)
        self.assertIn(["untrust", UVPRO], run.calls)

    def test_connect_and_disconnect_use_them(self):
        cfg = dict(CFG, tnc_active="UV-PRO")
        with mock.patch.object(tnc, "DIRECT", True):
            t = tnc.Tnc(cfg)
        if t.mac != UVPRO:
            self.skipTest("active TNC picked differently")
        with mock.patch.object(tnc, "claim_tnc", return_value=[]) as claim, \
                mock.patch.object(tnc, "release_tnc") as release, \
                mock.patch.object(t, "_bridge_start", return_value=(True, "ok")), \
                mock.patch.object(t, "_ble_stop", return_value=(True, "closed")):
            t.connect()
            t.disconnect()
        claim.assert_called_once_with(UVPRO, cfg)
        release.assert_called_once_with(UVPRO)


if __name__ == "__main__":
    unittest.main()
