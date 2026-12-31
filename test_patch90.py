"""Patch 90: who a message is from and how it came; home heard while standing in;
the radio check; a take-over notice with a note."""
import datetime as dt
import os
import subprocess
import tempfile
import unittest

import radio_check
import standin


class Labels(unittest.TestCase):
    def test_relayed_direct_and_standing_in(self):
        standing = {"AG7JC": "AG7JC-4"}
        self.assertEqual(standin.who_label({"callsign": "AG7JC-2", "route": "direct"}, "AG7JC", {}),
                         "AG7JC-2 · direct")
        self.assertEqual(standin.who_label({"callsign": "AG7JC-2", "relayed_by": "AG7JC"}, "AG7JC", {}),
                         "AG7JC-2 · relayed by AG7JC (home)")
        self.assertEqual(standin.who_label({"callsign": "AG7JC-2", "relayed_by": "AG7JC-4"}, "AG7JC", standing),
                         "AG7JC-2 · relayed by AG7JC-4 (standing in for AG7JC)")
        self.assertEqual(standin.who_label({"callsign": "AG7JC-4"}, "AG7JC", standing),
                         "AG7JC-4 (answering as AG7JC)")
        self.assertEqual(standin.who_label({"callsign": "ag7jc-3"}, "AG7JC", None), "AG7JC-3")

    def test_home_heard_after_the_take_over(self):
        since = dt.datetime(2026, 12, 2, 14, 0).timestamp()
        old = {"callsign": "AG7JC", "time": dt.datetime(2026, 12, 2, 13, 0)}
        relayed = {"callsign": "AG7JC", "relayed_by": "AG7JC-2", "time": dt.datetime(2026, 12, 2, 15, 0)}
        new = {"callsign": "AG7JC", "time": dt.datetime(2026, 12, 2, 15, 0), "file": "m.txt"}
        other = {"callsign": "AG7JC-2", "time": dt.datetime(2026, 12, 2, 15, 0)}
        self.assertIsNone(standin.home_heard([old, relayed, other], "AG7JC", since))
        self.assertIs(standin.home_heard([old, other, new], "AG7JC", since), new)


CM108 = """Simple mixer control 'Speaker',0
  Capabilities: pvolume pswitch pswitch-joined
  Front Left: Playback 106 [70%] [-8.50dB] [on]
  Front Right: Playback 106 [70%] [-8.50dB] [on]
Simple mixer control 'Mic',0
  Capabilities: pvolume pvolume-joined cvolume cvolume-joined pswitch pswitch-joined cswitch cswitch-joined
  Mono: Playback 0 [0%] [0.00dB] [off] Capture 16 [100%] [23.81dB] [on]
"""


class Check(unittest.TestCase):
    def setUp(self):
        self.dev = tempfile.NamedTemporaryFile(delete=False).name
        self.cfg = {"mercury": {"audio_device": "plughw:CARD=Device,DEV=0"},
                    "radios": {"KX3": {"hamlib_model": 2045, "device": self.dev, "baud": 38400,
                                       "rigctld_port": 4534, "mercury_audio": "plughw:CARD=Device,DEV=0",
                                       "tx_audio_level": 70},
                               "FT-991A": {"hamlib_model": 1035, "device": "/dev/nope", "baud": 38400,
                                           "rigctld_port": 4532}}}
        import tx_audio
        self.state = lambda d: tx_audio.state(d, run=lambda *a: CM108, here=lambda c: c == "Device")

        from unittest import mock
        p = mock.patch.object(radio_check.shutil, "which", lambda n: "/usr/bin/" + n)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        os.unlink(self.dev)

    def rig(self, out, rc=0):
        return lambda *a, **k: subprocess.CompletedProcess(a, rc, out, "")

    def test_all_good(self):
        rows = radio_check.items(self.cfg, "KX3", run=self.rig("14105000\nPKTUSB\n2400\n"), state=self.state,
                                 profile="balanced", mercury_cmd=["mercury", "-i", "plughw:CARD=Device,DEV=0"])
        d = {r["what"]: r for r in rows}
        self.assertTrue(d["CAT port"]["ok"])
        self.assertEqual(d["Radio answers"]["detail"], "14.1050 MHz · PKTUSB")
        self.assertTrue(d["Sound card"]["ok"])
        self.assertIn("out 70%", d["Sound card"]["detail"])
        self.assertIn("in 100%", d["Sound card"]["detail"])
        self.assertTrue(d["Mercury"]["ok"])
        self.assertIsNone(d["Power mode"]["ok"])

    def test_todays_three_problems(self):
        # the Surface: 991 with no card of its own, on the KX3's card that had left; power-saver
        rows = radio_check.items(self.cfg, "FT-991A", rigctld_up=True, run=self.rig("14105000\nUSB\n3000\n"),
                                 state=lambda d: {"card": "Device", "missing": True, "error": "gone"},
                                 profile="power-saver",
                                 mercury_cmd=["mercury", "-i", "plughw:CARD=CODEC,DEV=0"])
        d = {r["what"]: r for r in rows}
        self.assertFalse(d["CAT port"]["ok"])                      # /dev/nope -- but rigctld answers
        self.assertIn("not a data mode", d["Radio answers"]["detail"])
        self.assertFalse(d["Sound card"]["ok"])
        self.assertIn("station's default card", d["Sound card"]["detail"])
        self.assertFalse(d["Mercury"]["ok"])
        self.assertFalse(d["Power mode"]["ok"])

    def test_radio_not_answering(self):
        rows = radio_check.items(self.cfg, "KX3", run=self.rig("", 1), state=self.state, profile="")
        self.assertFalse({r["what"]: r for r in rows}["Radio answers"]["ok"])

    def test_data_modes(self):
        for m in ("PKTUSB", "PKTLSB", "DIG"):
            self.assertTrue(radio_check.data_mode(m))
        for m in ("USB", "LSB", "FM", ""):
            self.assertFalse(radio_check.data_mode(m))


class NoteOnHomeNotice(unittest.TestCase):
    def test_note_is_signed_in_and_read_out(self):
        import notices
        store = {"seq": 0, "items": []}
        n = notices._clean({"kind": "home", "from": "AG7JC-4", "seq": 1, "t": 1, "home": "AG7JC", "acting": True,
                            "note": "shack has no power, back by 18:00"})
        self.assertEqual(n["note"], "shack has no power, back by 18:00")
        self.assertTrue(notices.sentence(n).endswith("back by 18:00"))


if __name__ == "__main__":
    unittest.main()
