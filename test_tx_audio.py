"""TX audio light: reading the radio's sound card level (real amixer output) and what it means."""
import subprocess
import unittest

import tx_audio as t

# AG7JC-3 (FZ-M1), Dec 2 2026: the KX3's CM108 card turned down to 0% -- keyed, nothing on the air
CM108_ZERO = """Simple mixer control 'Speaker',0
  Capabilities: pvolume pswitch pswitch-joined
  Playback channels: Front Left - Front Right
  Limits: Playback 0 - 151
  Mono:
  Front Left: Playback 0 [0%] [-28.37dB] [on]
  Front Right: Playback 0 [0%] [-28.37dB] [on]
Simple mixer control 'Mic',0
  Capabilities: pvolume pvolume-joined cvolume cvolume-joined pswitch pswitch-joined cswitch cswitch-joined
  Playback channels: Mono
  Capture channels: Mono
  Limits: Playback 0 - 127 Capture 0 - 16
  Mono: Playback 0 [0%] [0.00dB] [off] Capture 16 [100%] [23.81dB] [on]
Simple mixer control 'Auto Gain Control',0
  Capabilities: pswitch pswitch-joined
  Playback channels: Mono
  Mono: Playback [off]
"""
CM108_70 = CM108_ZERO.replace("Playback 0 [0%] [-28.37dB] [on]", "Playback 106 [70%] [-8.50dB] [on]")

# a radio codec (FT-991A / IC-7300 style): PCM playback, capture-only Mic
CODEC = """Simple mixer control 'PCM',0
  Capabilities: pvolume pswitch pswitch-joined
  Playback channels: Front Left - Front Right
  Limits: Playback 0 - 128
  Mono:
  Front Left: Playback 64 [50%] [-12.00dB] [on]
  Front Right: Playback 64 [50%] [-12.00dB] [off]
Simple mixer control 'Mic',0
  Capabilities: cvolume cvolume-joined cswitch cswitch-joined
  Capture channels: Mono
  Limits: Capture 0 - 16
  Mono: Capture 16 [100%] [23.81dB] [on]
"""


class Reading(unittest.TestCase):
    def test_card_names(self):
        self.assertEqual(t.card_of("plughw:CARD=Device,DEV=0"), "Device")
        self.assertEqual(t.card_of("plughw:CARD=CODEC,DEV=0"), "CODEC")
        self.assertEqual(t.card_of("hw:1,0"), "1")
        self.assertEqual(t.card_of("plughw:2"), "2")
        self.assertIsNone(t.card_of("default"))
        self.assertIsNone(t.card_of(""))

    def test_cm108_at_zero_is_red(self):
        st = t.state("plughw:CARD=Device,DEV=0", run=lambda *a: CM108_ZERO, here=lambda c: True)
        self.assertEqual(st, {"card": "Device", "control": "Speaker", "percent": 0, "muted": False,
                              "rx_control": "Mic", "rx_percent": 100, "rx_muted": False})
        colour, short, detail = t.verdict(st, "balanced", radio="KX3")
        self.assertEqual((colour, short), ("red", "TX audio OFF"))
        self.assertIn("key but send nothing", detail)

    def test_mic_is_never_the_playback_control(self):
        self.assertEqual(t.pick(t.parse_amixer(CM108_ZERO))["name"], "Speaker")
        self.assertEqual(t.pick(t.parse_amixer(CODEC))["name"], "PCM")

    def test_good_level_is_green(self):
        st = t.state("plughw:CARD=Device,DEV=0", run=lambda *a: CM108_70, here=lambda c: True)
        self.assertEqual(t.verdict(st, "balanced")[:2], ("green", "TX audio 70%"))

    def test_one_channel_off_counts_as_muted(self):
        st = t.state("plughw:CARD=CODEC,DEV=0", run=lambda *a: CODEC, here=lambda c: True)
        self.assertTrue(st["muted"])
        self.assertEqual(t.verdict(st)[0], "red")
        self.assertIn("muted", t.verdict(st)[2])

    def test_low_power_saver_and_stall_are_amber(self):
        low = {"card": "Device", "control": "Speaker", "percent": 12, "muted": False}
        ok = dict(low, percent=70)
        self.assertEqual(t.verdict(low)[0], "orange")
        self.assertEqual(t.verdict(ok, "power-saver")[0], "orange")
        self.assertIn("power-saver", t.verdict(ok, "power-saver")[2])
        self.assertEqual(t.verdict(ok, stalled_recently=True)[0], "orange")
        self.assertEqual(t.verdict(ok, "performance")[0], "green")

    def test_a_saved_level_is_the_right_level(self):
        # the Surface: 16% into the KX3 worked on the air -- not 'low' once saved
        st = {"card": "Device", "control": "Speaker", "percent": 16, "muted": False}
        self.assertEqual(t.verdict(st)[0], "orange")                   # nothing saved: check the ALC
        self.assertIn("ALC", t.verdict(st)[2])
        self.assertEqual(t.verdict(st, saved=16)[:2], ("green", "TX audio 16%"))
        self.assertIn("saved level", t.verdict(st, saved=16)[2])
        self.assertEqual(t.verdict(st, saved=15)[0], "green")         # within a few %
        self.assertEqual(t.verdict(dict(st, percent=5), saved=16)[0], "red")      # still dead is dead
        self.assertEqual(t.verdict(dict(st, percent=40), saved=70)[0], "orange")  # well below what's saved
        self.assertIn("Not the 70%", t.verdict(dict(st, percent=80), saved=70)[2])
        self.assertEqual(t.verdict(dict(st, percent=80), saved=70)[0], "green")

    def test_card_not_plugged_in_is_red(self):
        # the Surface, Dec 2: Mercury still on the KX3's card ('Device') after the KX3 left
        st = t.state("plughw:CARD=Device,DEV=0", run=lambda *a: self.fail("not read"), here=lambda c: False)
        self.assertTrue(st["missing"])
        colour, short, detail = t.verdict(st, radio="FT-991A")
        self.assertEqual((colour, short), ("red", "No sound card"))
        self.assertIn("isn't plugged in", detail)
        self.assertIn("Radio profiles", detail)

    def test_card_here(self):
        import os, tempfile
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "card1"))
        os.symlink("card1", os.path.join(d, "CODEC"))
        self.assertTrue(t.card_here("CODEC", d))
        self.assertTrue(t.card_here("1", d))
        self.assertFalse(t.card_here("Device", d))
        self.assertFalse(t.card_here("2", d))
        self.assertFalse(t.card_here(None, d))

    def test_input_muted_is_red(self):
        deaf = CM108_70.replace("Capture 16 [100%] [23.81dB] [on]", "Capture 16 [100%] [23.81dB] [off]")
        st = t.state("plughw:CARD=Device,DEV=0", run=lambda *a: deaf, here=lambda c: True)
        self.assertTrue(st["rx_muted"])
        colour, short, detail = t.verdict(st, radio="KX3")
        self.assertEqual((colour, short), ("red", "RX audio OFF"))
        self.assertIn("can't hear the radio", detail)
        zero = CM108_70.replace("Capture 16 [100%]", "Capture 0 [0%]")
        self.assertEqual(t.verdict(t.state("plughw:CARD=Device,DEV=0", run=lambda *a: zero,
                                           here=lambda c: True))[1], "RX audio OFF")

    def test_set_capture(self):
        calls = []
        t.set_capture("Device", "Mic", 50, run=lambda *a: calls.append(a) or "")
        self.assertEqual(calls[0], ("-c", "Device", "sset", "Mic", "50%", "cap"))

    def test_cant_read(self):
        def boom(*a):
            raise OSError("amixer: Invalid card number")
        st = t.state("plughw:CARD=Gone,DEV=0", run=boom, here=lambda c: True)
        self.assertIn("can't read card Gone", st["error"])
        self.assertEqual(t.verdict(st)[0], "gray")
        self.assertEqual(t.verdict(t.state("default"))[0], "gray")
        self.assertEqual(t.verdict(None)[0], "gray")

    def test_set_level_sends_and_reads_back(self):
        calls = []

        def run(*a):
            calls.append(a)
            return CM108_70
        self.assertEqual(t.set_level("Device", "Speaker", 150, run=run), 70)
        self.assertEqual(calls[0], ("-c", "Device", "sset", "Speaker", "100%", "unmute"))

    def test_capture_stall_line(self):
        self.assertTrue(t.stalled("2026-12-02 10:39:29.534 [WRN] [audio-cap] capture stalled 2002 ms, "
                                  "reopening device (reopen #1)"))
        self.assertFalse(t.stalled("[INF] [radio] TX enabled (PTT ON)"))

    def test_power_profile(self):
        ok = lambda *a, **k: subprocess.CompletedProcess(a, 0, "power-saver\n", "")
        if t.shutil.which("powerprofilesctl"):
            self.assertEqual(t.power_profile(run=ok), "power-saver")
        self.assertEqual(t.set_power_profile("balanced", run=ok), "")
        bad = lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "Not Authorized")
        self.assertEqual(t.set_power_profile("balanced", run=bad), "Not Authorized")


if __name__ == "__main__":
    unittest.main()
