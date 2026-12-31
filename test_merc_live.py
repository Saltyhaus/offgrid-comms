"""Mercury's live status in OffGrid: Signal history both ways, the TX-audio light, the dial's
question during a session, and what the window does with each status."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import mercury_status as ms
import signal_log
import tx_audio
from test_mercury_status import status


class History(unittest.TestCase):
    def test_both_directions_saved_and_summarised(self):
        with tempfile.TemporaryDirectory() as d:
            sl = signal_log.SignalLog("AG7JC-4", path=Path(d) / "s.jsonl")
            sl.set_freq(14105000)
            sl.on_state("connected", "CONNECTED AG7JC-4 AG7JC 2300", now=1000)
            for v in (6.0, 8.0):
                sl.on_activity("snr", v)
            for v in (3, -2, 5):
                sl.on_activity("peer_snr", v)
            for m in ("MFSK2K", "DATAC3", "DATAC4"):
                sl.on_activity("peer_mode", m)
            sl.on_activity("foff", -41)
            sl.on_activity("bps", 640)
            rec = sl.on_state("idle", "DISCONNECTED", now=1090)
            self.assertEqual((rec["peer_snr"], rec["peer_snr_low"], rec["peer_mode"], rec["foff"]),
                             (3, -2, "DATAC3", -41))           # the fastest mode they said they could take
            text = signal_log.last_contact(sl.records())
            self.assertIn("hear +7 / heard +3 dB", text)
            self.assertIn("their dial -41 Hz off", text)
            self.assertIn("hear +7 / heard +3 dB", signal_log.summary(sl.records())[0][1])

    def test_old_records_still_read(self):
        recs = [{"t": 1000, "peer": "AG7JC", "band": "20m", "result": "contact", "snr": 5.0, "bps": 300}]
        self.assertIn("SNR +5 dB", signal_log.last_contact(recs))
        self.assertIn("SNR +5 dB", signal_log.summary(recs)[0][1])


class Light(unittest.TestCase):
    ST = {"card": "Device", "control": "Speaker", "percent": 60, "muted": False}

    def test_mercury_audio_failure_is_red(self):
        c, short, detail = tx_audio.verdict(self.ST, merc=(False, "capture: the capture device delivers no audio", None))
        self.assertEqual((c, short), ("red", "Audio failed"))
        self.assertIn("delivers no audio", detail)

    def test_peak(self):
        self.assertEqual(tx_audio.verdict(self.ST, merc=(True, "", -7.5))[0], "green")
        c, short, detail = tx_audio.verdict(self.ST, merc=(True, "", -0.2))
        self.assertEqual((c, short), ("orange", "TX clipping"))
        self.assertIn("clipping", detail)
        self.assertEqual(tx_audio.verdict(self.ST, merc=(True, "", -2.0))[1], "TX hot")
        self.assertEqual(tx_audio.verdict(self.ST, merc=(True, "", -40.0))[1], "TX quiet")
        self.assertEqual(tx_audio.verdict(self.ST, merc=(True, "", None))[0], "green")   # not sent yet

    def test_card_problems_still_win(self):
        muted = dict(self.ST, muted=True)
        self.assertEqual(tx_audio.verdict(muted, merc=(True, "", -7.5))[1], "TX audio OFF")
        self.assertEqual(tx_audio.verdict(None, merc=(False, "x", None))[0], "gray")       # HF off


class FakeWin:
    """Just enough of the window for _apply_merc_status, _hf_session and set_frequency."""

    def __init__(self, tmp):
        import gtk_app
        self.App = gtk_app.OffGridWindow
        self.DIAL_HOLD_S = self.App.DIAL_HOLD_S
        self._signal = {"snr": None, "bps": None}
        self.signal_log = signal_log.SignalLog("AG7JC-4", path=Path(tmp) / "s.jsonl")
        self.freq_readout = mock.Mock()
        self.rig_display = mock.Mock()
        self.rig_display.dial.tuning.return_value = False
        self.tx_audio = mock.Mock()
        self._merc_prog = ms.Progress()
        self._merc_last = {}
        self._update_status_line = mock.Mock()
        self.stack = mock.Mock(mercury_running=True)
        self._link_state = "idle"
        self._link_peer = None
        self._radio = "KX3"
        self._home = lambda: "AG7JC"
        self.asked = []
        self.ask = lambda heading, body, cb, responses, default=None, **k: self.asked.append((heading, body, cb))
        self.logged = []
        self._log = self.logged.append

    def apply(self, st):
        self.App._apply_merc_status(self, st)


try:
    import gi  # noqa: F401
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    import gtk_app  # noqa: F401
    HAVE_GTK = True
except (ImportError, ValueError):
    HAVE_GTK = False


@unittest.skipUnless(HAVE_GTK, "GTK not available")
class Window(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.w = FakeWin(self.tmp)

    def test_session_fills_the_signal_and_the_history(self):
        w = self.w
        w.signal_log.on_state("connected", "CONNECTED AG7JC-4 AG7JC 2300", now=1000)
        w.apply(status(sync=True, busy="arq", snr=9.0, peer_snr=-4, peer_snr_valid=True, peer_hears_mode="MFSK2K",
                       bitrate=300, dest_callsign="AG7JC", bytes_transmitted=10, freq_offset_hz=-33.0,
                       freq_offset_age_ms=1000, tx_peak_dbfs=-7.5))
        s = w._signal
        self.assertEqual((s["snr"], s["they"], s["they_mode"], s["bps"], s["foff"]), (9.0, -4, "MFSK2K", 300, -33))
        self.assertTrue(s["live"])
        w.tx_audio.on_status.assert_called_with(True, "", -7.5)
        w.rig_display.live.assert_called()
        w.apply(status(sync=True, busy="arq", snr=9.0, peer_snr=-4, peer_snr_valid=True))     # same: not again
        self.assertEqual(w.signal_log.cur["peer_snr"], [-4])
        self.assertEqual(w.signal_log.cur["peer_mode"], "MFSK2K")

    def test_outside_a_session_no_stale_snr(self):
        w = self.w
        w.apply(status(snr=25.0, arq_tx_mode="DATAC15", bitrate=0))
        self.assertIsNone(w._signal["snr"])
        self.assertIsNone(w._signal["they"])

    def test_dial_follows_mercury_unless_you_just_set_it(self):
        w = self.w
        w.apply(status(radio_frequency_hz=7100000))
        w.freq_readout.set_hz.assert_called_with(7100000)
        self.assertEqual(w.signal_log.freq, 7100000)
        w.freq_readout.reset_mock()
        w._dial_at, w._dial_hz = time.monotonic(), 7105000       # you turned it a moment ago
        w.apply(status(radio_frequency_hz=7101000))              # Mercury's cached reading lags
        w.freq_readout.set_hz.assert_not_called()
        w.apply(status(radio_frequency_hz=7105000))              # caught up: fine to show
        w.freq_readout.set_hz.assert_called_with(7105000)

    def test_session_detection(self):
        import page_radio
        w = self.w
        hf = page_radio.RadioMixin._hf_session
        self.assertIsNone(hf(w))
        w._link_state = "connected"
        w._link_peer = "AG7JC"
        self.assertEqual(hf(w), "AG7JC")
        w._link_state, w._link_peer = "idle", None
        w._merc_st = status(busy="arq", dest_callsign="AG7JC-2")          # Mercury says a call is on
        self.assertEqual(hf(w), "AG7JC-2")
        w.stack.mercury_running = False
        self.assertIsNone(hf(w))

    def test_dial_asks_during_a_session_and_puts_itself_back(self):
        import page_radio
        w = self.w
        w._link_state, w._link_peer = "connected", "AG7JC"
        w.signal_log.set_freq(14105000)
        w.modem_client = None
        sent = []
        w._rig_args = lambda: (sent.append("rig") and None)        # would go on to tune
        w.set_frequency = lambda *a, **k: page_radio.RadioMixin.set_frequency(w, *a, **k)
        w._hf_session = lambda: page_radio.RadioMixin._hf_session(w)
        w._ask_qsy = lambda hz, quiet: page_radio.RadioMixin._ask_qsy(w, hz, quiet)
        w.alert = mock.Mock()
        page_radio.RadioMixin.set_frequency(w, 14108000, quiet=True)
        self.assertEqual(len(w.asked), 1)
        self.assertIn("session with AG7JC", w.asked[0][1])
        self.assertIn("14.1050 MHz", w.asked[0][1])
        self.assertEqual(sent, [])                                  # nothing sent yet
        w.asked[0][2]("stay")
        w.freq_readout.set_hz.assert_called_with(14105000, force=True)
        w.rig_display.dial.set_hz.assert_called_with(14105000, force=True)
        self.assertEqual(sent, [])
        w.asked[0][2]("go")                                         # change anyway: it tunes, no second question
        self.assertEqual(sent, ["rig"])
        self.assertEqual(len(w.asked), 1)
        self.assertFalse(getattr(w, "_qsy_ok", False))


if __name__ == "__main__":
    unittest.main()
