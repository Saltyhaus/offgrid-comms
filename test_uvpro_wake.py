"""The UV-PRO refuses its KISS port (channel 4) until channel 1 has been opened since it powered
up (Dec 15: straight to 4 refused; 1, close, then 4 worked and keyed). OffGrid wakes it that way,
and Set up uses channel 4 for it instead of sweeping channels."""
import errno
import unittest
from unittest import mock

import tnc
import tnc_rfcomm


class Radio:
    """A fake UV-PRO: channel 4 opens only after channel 1 has."""
    def __init__(self, woken=False, wakes=True):
        self.woken, self.wakes, self.log = woken, wakes, []

    def open(self, mac, ch, timeout):
        self.log.append(int(ch))
        if int(ch) == 1:
            self.woken = self.wakes
            return mock.Mock()
        if int(ch) == 4 and self.woken:
            return "sock4"
        raise OSError(errno.ECONNREFUSED, "Connection refused")


class Wake(unittest.TestCase):
    def test_refused_then_wakes_through_channel_1(self):
        r = Radio()
        self.assertEqual(tnc_rfcomm.connect("m", 4, opener=r.open, pause=0), "sock4")
        self.assertEqual(r.log, [4, 1, 4])

    def test_no_wake_when_it_opens_first_time(self):
        r = Radio(woken=True)
        self.assertEqual(tnc_rfcomm.connect("m", 4, opener=r.open, pause=0), "sock4")
        self.assertEqual(r.log, [4])

    def test_wake_off(self):
        r = Radio()
        with self.assertRaises(OSError):
            tnc_rfcomm.connect("m", 4, wake=0, opener=r.open, pause=0)
        self.assertEqual(r.log, [4])

    def test_still_refused_reports_refused(self):
        r = Radio(wakes=False)
        with self.assertRaises(OSError) as cm:
            tnc_rfcomm.connect("m", 4, opener=r.open, pause=0)
        self.assertEqual(cm.exception.errno, errno.ECONNREFUSED)
        self.assertEqual(r.log, [4, 1, 4])                      # one retry, not a loop

    def test_other_errors_are_not_retried(self):
        def down(mac, ch, timeout):
            raise OSError(errno.EHOSTDOWN, "Host is down")
        with self.assertRaises(OSError) as cm:
            tnc_rfcomm.connect("m", 4, opener=down, pause=0)
        self.assertEqual(cm.exception.errno, errno.EHOSTDOWN)

    def test_wake_channel_same_as_channel(self):
        with self.assertRaises(OSError):
            tnc_rfcomm.connect("m", 1, wake=1, opener=lambda m, c, t: (_ for _ in ()).throw(
                OSError(errno.ECONNREFUSED, "x")), pause=0)


class StuckAfterClose(unittest.TestCase):
    """Dec 15: after any connection closed, the UV-PRO refused every channel until the MSI's
    Bluetooth was switched off and on."""

    def test_reset_then_wake_again(self):
        r = Radio(wakes=False)
        resets = []

        def reset():
            resets.append(1)
            r.wakes = True
        self.assertEqual(tnc_rfcomm.connect("m", 4, opener=r.open, pause=0, reset=reset), "sock4")
        self.assertEqual(resets, [1])
        self.assertEqual(r.log, [4, 1, 4, 4, 1, 4])

    def test_one_reset_only(self):
        r = Radio(wakes=False)
        resets = []
        with self.assertRaises(OSError):
            tnc_rfcomm.connect("m", 4, opener=r.open, pause=0, reset=lambda: resets.append(1))
        self.assertEqual(resets, [1])

    def test_no_reset_when_it_connects(self):
        r = Radio()
        resets = []
        tnc_rfcomm.connect("m", 4, opener=r.open, pause=0, reset=lambda: resets.append(1))
        self.assertEqual(resets, [])

    def test_reset_adapter_runs_bluetoothctl(self):
        ran = []
        tnc_rfcomm.reset_adapter(run=lambda argv, **kw: ran.append(argv), sleep=lambda s: None)
        self.assertEqual(ran, [["bluetoothctl", "power", "off"], ["bluetoothctl", "power", "on"]])

    def test_bluetooth_serial_tncs_reset_by_default(self):
        self.assertTrue(tnc.resets_adapter({"kind": "rfcomm", "preset": "uvpro-bt"}))
        self.assertTrue(tnc.resets_adapter({"kind": "rfcomm", "preset": "tnc4-bt"}))
        self.assertTrue(tnc.resets_adapter({"kind": "rfcomm", "preset": "anytone"}))
        self.assertFalse(tnc.resets_adapter({"kind": "rfcomm", "reset_adapter": False}))
        self.assertFalse(tnc.resets_adapter({"kind": "ble"}))
        self.assertFalse(tnc.resets_adapter({"kind": "serial"}))

    def test_wake_open_has_a_short_timeout(self):
        seen = []

        def opener(mac, ch, timeout):
            seen.append((ch, timeout))
            raise OSError(errno.ECONNREFUSED, "x")
        with self.assertRaises(OSError):
            tnc_rfcomm.connect("m", 4, timeout=20, opener=opener, pause=0)
        self.assertEqual(seen, [(4, 20), (1, tnc_rfcomm.WAKE_TIMEOUT_S)])

    def test_connect_allows_time_for_a_reset(self):
        cfg = {"tncs": {"TNC4": {"kind": "rfcomm", "preset": "tnc4-bt", "mac": "AA:BB:CC:DD:EE:FF",
                                 "channel": 1, "device": "rfcomm1"}}}
        with mock.patch.object(tnc, "DIRECT", True):
            t = tnc.Tnc(cfg)
            with mock.patch.object(t, "_bridge_start", return_value=(True, "ok")) as bs:
                t.connect()
        self.assertEqual(bs.call_args[0][0][-1], "reset")
        self.assertGreaterEqual(bs.call_args[0][1], tnc.RESET_CONNECT_S)


class SetUp(unittest.TestCase):
    def test_uvpro_preset_is_channel_4(self):
        p = next(b for k, _l, b in tnc.PRESETS if k == "uvpro-bt")
        self.assertEqual(p["channel"], 4)

    def test_set_up_uses_channel_4_without_probing(self):
        probe = mock.Mock(return_value=1)
        with mock.patch.object(tnc, "_run") as run:
            self.assertEqual(tnc.rfcomm_channel("38:D2:00:01:D9:D5", probe=probe, preset="uvpro-bt"), 4)
        probe.assert_not_called()
        run.assert_not_called()

    def test_bridge_gets_the_wake_channel(self):
        cfg = {"tncs": {"UV-PRO": {"kind": "rfcomm", "preset": "uvpro-bt", "mac": "38:D2:00:01:D9:D5",
                                   "channel": 4, "device": "rfcomm2"}}}
        with mock.patch.object(tnc, "DIRECT", True):
            t = tnc.Tnc(cfg)
            with mock.patch.object(t, "_bridge_start", return_value=(True, "ok")) as bs:
                t.connect()
        argv = bs.call_args[0][0]
        self.assertEqual(argv[1:], ["38:D2:00:01:D9:D5", "4", str(tnc.LINK), "1", "reset", f"ctl={tnc.CTL}"])


if __name__ == "__main__":
    unittest.main()
