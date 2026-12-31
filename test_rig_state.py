"""Patch 92: the rig display -- Hamlib capabilities, rigctld replies, what the screen shows."""

import unittest

import rig_state

# shaped like Hamlib 4.x `rigctl -m 2045 -u` (trimmed)
KX3_CAPS = """Caps dump for model: 2045
Model name:	KX3
Mfg name:	Elecraft
Mode list: AM CW USB LSB RTTY FM CWR RTTYR PKTUSB PKTLSB
Max RIT: -9.990kHz/+9.990kHz
Max XIT: -9.990kHz/+9.990kHz
Can set Split VFO: Y
Get functions: NB NR ANF LOCK
Set functions: NB NR ANF LOCK
Get level: PREAMP(0..0/0) ATT(0..0/0) AF(0..1/0.0039) RF(0..1/0.0039) AGC(0..0/0) STRENGTH(0..0/0) RFPOWER(0..1/0)
Set level: PREAMP(0..0/0) ATT(0..0/0) AF(0..1/0) RF(0..1/0) AGC(0..0/0) RFPOWER(0..1/0)
"""

# an older/simpler radio: no notch, no RIT/XIT, no split, old list style
SIMPLE_CAPS = """Model name:	Something
Max RIT: 0Hz
Max XIT: 0Hz
Can set Split VFO: N
Get functions: NB
Get level: AF RF STRENGTH
"""

REPLY = """get_freq:
Frequency: 14105000
RPRT 0
get_mode:
Mode: PKTUSB
Passband: 2700
RPRT 0
get_ptt:
PTT: 0
RPRT 0
get_level: STRENGTH
STRENGTH: -6
RPRT 0
get_func: NB
Func Status: 0
RPRT 0
get_func: NR
Func Status: 1
RPRT 0
get_func: ANF
RPRT -11
get_level: ATT
ATT: 0
RPRT 0
get_level: PREAMP
PREAMP: 1
RPRT 0
get_level: AGC
AGC: 3
RPRT 0
get_rit:
RIT: 0
RPRT 0
get_xit:
XIT: 0
RPRT 0
get_split_vfo:
Split: 0
TX VFO: VFOA
RPRT 0
"""


class Caps(unittest.TestCase):
    def test_kx3(self):
        c = rig_state.parse_caps(KX3_CAPS)
        self.assertEqual(c["model"], "KX3")
        self.assertIn("ANF", c["get_funcs"])
        self.assertIn("STRENGTH", c["get_levels"])
        self.assertTrue(c["rit"] and c["xit"] and c["split"])
        self.assertIn("PKTUSB", c["modes"])

    def test_simple_radio(self):
        c = rig_state.parse_caps(SIMPLE_CAPS)
        self.assertEqual(c["get_levels"], {"AF", "RF", "STRENGTH"})
        self.assertFalse(c["rit"] or c["xit"] or c["split"])

    def test_nothing_usable(self):
        self.assertIsNone(rig_state.parse_caps(""))
        self.assertIsNone(rig_state.parse_caps("rigctl: unknown model"))


class Query(unittest.TestCase):
    def test_only_asks_what_the_radio_has(self):
        q = rig_state.query(rig_state.parse_caps(SIMPLE_CAPS))
        self.assertEqual(q, ["+f", "+m", "+t", "+l STRENGTH", "+u NB"])

    def test_kx3_full_set(self):
        q = rig_state.query(rig_state.parse_caps(KX3_CAPS))
        for c in ("+u ANF", "+l PREAMP", "+l AGC", "+j", "+z", "+s"):
            self.assertIn(c, q)

    def test_unknown_caps_asks_basics(self):
        q = rig_state.query(None)
        self.assertIn("+l STRENGTH", q)
        self.assertNotIn("+j", q)


class Replies(unittest.TestCase):
    def test_parse_and_state(self):
        caps = rig_state.parse_caps(KX3_CAPS)
        cmds = rig_state.query(caps)
        st = rig_state.state(cmds, rig_state.parse_reply(REPLY))
        self.assertEqual(st["freq"], 14105000)
        self.assertEqual((st["mode"], st["passband"]), ("PKTUSB", 2700))
        self.assertFalse(st["ptt"])
        self.assertEqual(st["strength"], -6)
        self.assertTrue(st["nr"])
        self.assertFalse(st["nb"])
        self.assertNotIn("notch", st)           # the radio said no -> unknown, not 'off'
        self.assertEqual((st["preamp"], st["agc"]), (1, 3))
        self.assertFalse(st["split"])

    def test_bare_values_too(self):
        # some rigctld builds print bare values without 'Name:'
        r = rig_state.parse_reply("get_freq:\n7074000\nRPRT 0\n")
        self.assertEqual(r, [["7074000"]])


class Meter(unittest.TestCase):
    def test_s_units(self):
        self.assertEqual(rig_state.s_meter(-54), ("S0", 0))
        self.assertEqual(rig_state.s_meter(-6), ("S8", 8))
        self.assertEqual(rig_state.s_meter(0), ("S9", 9))
        self.assertEqual(rig_state.s_meter(20), ("S9+20", 11))
        self.assertEqual(rig_state.s_meter(80)[1], 15)
        self.assertEqual(rig_state.s_meter(None), ("S -", 0))


class Screen(unittest.TestCase):
    def setUp(self):
        self.caps = rig_state.parse_caps(KX3_CAPS)
        self.st = rig_state.state(rig_state.query(self.caps), rig_state.parse_reply(REPLY))

    def tags(self, scr):
        return {t["key"]: t for t in scr["tags"]}

    def test_lit_dim(self):
        scr = rig_state.screen(self.caps, self.st, radio="KX3")
        t = self.tags(scr)
        self.assertEqual((t["preamp"]["label"], t["preamp"]["look"]), ("PRE 1", "lit-amber"))
        self.assertEqual(t["nr"]["look"], "lit-amber")
        self.assertEqual(t["nb"]["look"], "dim")
        self.assertEqual(t["att"]["look"], "dim")
        self.assertEqual((t["agc"]["label"], t["agc"]["look"]), ("AGC SLOW", "lit-cyan"))
        offs = {o["key"]: o for o in scr["offsets"]}
        self.assertEqual(offs["rit"]["look"], "dim")
        self.assertEqual(offs["rit"]["value"], "+0.00 kHz")
        self.assertEqual(scr["bw"], "BW2.7K")
        self.assertEqual(scr["setup"]["label"], "DATA")
        self.assertEqual((scr["s_label"], scr["s_lit"]), ("S8", 8))

    def test_hidden_when_radio_cant(self):
        caps = rig_state.parse_caps(SIMPLE_CAPS)
        scr = rig_state.screen(caps, {"nb": True}, radio="X")
        self.assertEqual(set(self.tags(scr)), {"nb"})       # no ATT/PRE/NR/NOTCH/AGC
        self.assertEqual(scr["offsets"], [])                 # no RIT/XIT/SPLIT

    def test_unknown_caps_shows_basics_dim(self):
        scr = rig_state.screen(None, {}, radio="X", polled=False)
        self.assertTrue({"att", "preamp", "nb", "nr", "notch", "agc"} <= set(self.tags(scr)))
        self.assertTrue(all(t["look"] == "dim" for t in scr["tags"]))
        self.assertEqual(scr["s_lit"], 0)

    def test_saved_setup_wins(self):
        scr = rig_state.screen(self.caps, self.st, setup="voice")
        self.assertEqual(scr["setup"]["label"], "VOICE")

    def test_rit_on(self):
        scr = rig_state.screen(self.caps, dict(self.st, rit=150))
        o = {x["key"]: x for x in scr["offsets"]}["rit"]
        self.assertEqual((o["look"], o["value"]), ("lit-cyan", "+0.15 kHz"))


if __name__ == "__main__":
    unittest.main()


class Talking(unittest.TestCase):
    def test_caps_cached_and_failures_remembered(self):
        import rig_display_gtk as rd
        rd._caps_cache.clear()
        calls = []

        class R:
            stdout = KX3_CAPS

        def run(args, **_k):
            calls.append(args)
            return R()
        self.assertEqual(rd.caps_for(2045, run=run)["model"], "KX3")
        rd.caps_for(2045, run=run)
        self.assertEqual(len(calls), 1)                         # asked Hamlib once

        def broken(*_a, **_k):
            raise OSError("no rigctl")
        self.assertIsNone(rd.caps_for(9999, run=broken))
        rd._caps_cache.clear()

    def test_ask_rigctld(self):
        import rig_display_gtk as rd
        sent = []

        class S:
            def __init__(self):
                self.out = [REPLY.encode()[:100], REPLY.encode()[100:], b""]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def sendall(self, b):
                sent.append(b.decode())

            def recv(self, _n):
                return self.out.pop(0)
        cmds = rig_state.query(rig_state.parse_caps(KX3_CAPS))
        text = rd.ask_rigctld(4532, cmds, connect=lambda *_a, **_k: S())
        self.assertEqual(sent[0].splitlines(), cmds)
        self.assertEqual(rig_state.state(cmds, rig_state.parse_reply(text))["freq"], 14105000)

        def refused(*_a, **_k):
            raise ConnectionRefusedError()
        self.assertEqual(rd.ask_rigctld(4532, cmds, connect=refused), "")


class TX500Panel(unittest.TestCase):
    """Patch 93: the TX-500 side panel's reading feeds the main display while HF is off."""

    def test_from_tx500(self):
        s = {"id": ("TX-500 DISCOVERY", True), "freq": 7074000, "mode": "DIG", "tx": False,
             "nr": True, "nb": False, "notch": None, "pre": True, "att": False, "agc": 3}
        st = rig_state.from_tx500(s)
        self.assertEqual((st["freq"], st["mode"], st["ptt"]), (7074000, "DIG", False))
        self.assertNotIn("notch", st)                       # didn't answer -> unknown
        scr = rig_state.screen(None, st, radio="TX-500")
        t = {x["key"]: x for x in scr["tags"]}
        self.assertEqual((t["preamp"]["label"], t["preamp"]["look"]), ("PRE", "lit-amber"))   # on/off: no number
        self.assertEqual(t["att"]["look"], "dim")
        self.assertEqual((t["agc"]["label"], t["agc"]["look"]), ("AGC 3", "lit-cyan"))
        self.assertEqual(scr["freq"], 7074000)
        self.assertEqual(scr["setup"]["label"], "DATA")

    def test_unknown_mode_dropped(self):
        self.assertNotIn("mode", rig_state.from_tx500({"mode": "?"}))


class SetupWidth(unittest.TestCase):
    """Patch 94: a setup saved with GT03 on a radio that now answers GT003 isn't 'partly' loaded."""

    def test_same_value(self):
        import radio_profile as rp
        self.assertTrue(rp.same_value("03", "003"))
        self.assertTrue(rp.same_value("PKTUSB", "PKTUSB"))
        self.assertFalse(rp.same_value("03", "004"))
        self.assertFalse(rp.same_value("", "0"))

    def test_write_pads_to_the_radio_width(self):
        import radio_profile as rp
        sent = []

        class Cat:
            def ask(self, cmd, expect):
                sent.append(cmd)
                return "GT003"
        spec = {"family": "kenwood", "mode": ("MD;", "MD", "mode"), "state": [("GT;", "GT", "AGC time")]}
        rp.write(Cat(), spec, ("state", "GT", "005", "03"))
        self.assertEqual(sent, ["GT003;GT;"])


class Pressing(unittest.TestCase):
    """Patch 97: NB / NR / NOTCH / PRE / ATT pressed on the main screen."""

    def test_steps_from_caps(self):
        caps = rig_state.parse_caps(KX3_CAPS + "Preamp: 10dB 20dB\nAttenuator: 12dB\n")
        self.assertEqual((caps["preamp_db"], caps["att_db"]), (10, 12))

    def test_commands(self):
        caps = {"preamp_db": 20, "att_db": None}
        self.assertEqual(rig_state.set_command("nb", True), "+U NB 1")
        self.assertEqual(rig_state.set_command("notch", False), "+U ANF 0")
        self.assertEqual(rig_state.set_command("preamp", True, caps), "+L PREAMP 20")
        self.assertEqual(rig_state.set_command("att", True, caps), "+L ATT 10")     # Hamlib didn't say: 10 dB
        self.assertEqual(rig_state.set_command("att", False, caps), "+L ATT 0")
        self.assertIsNone(rig_state.set_command("agc", True))


class Fit(unittest.TestCase):
    def test_fit_for(self):
        import rig_display_gtk as rd
        self.assertEqual(rd.fit_for(1076), "wide")
        self.assertEqual(rd.fit_for(900), "compact")      # e.g. the TX-500 panel open on a laptop
        self.assertEqual(rd.fit_for(1040), "compact")     # a little more room before the large-screen layout
        self.assertEqual(rd.fit_for(560), "tight")


class Ranges(unittest.TestCase):
    """Patch 105: TUNE TO IT picks a radio that can transmit on the net's frequency."""

    DUMP = """Model name:	TX-500
TX ranges #1 for TX-500:
	1800000 Hz - 2000000 Hz
		AM CW USB LSB
	3500000 Hz - 4000000 Hz
		AM CW USB LSB
	50000000 Hz - 54000000 Hz
		AM CW USB LSB
RX ranges #1 for TX-500:
	500000 Hz - 56000000 Hz
		AM CW USB LSB
Get level: STRENGTH(0..0/0)
"""

    def test_parse_and_cover(self):
        c = rig_state.parse_caps(self.DUMP)
        self.assertEqual(c["tx_ranges"], [(1800000, 2000000), (3500000, 4000000), (50000000, 54000000)])
        self.assertTrue(rig_state.covers(c, 3_850_000))
        self.assertFalse(rig_state.covers(c, 146_520_000))       # 2 m: not on a TX-500
        self.assertTrue(rig_state.covers(c, 7_000_000, tx=False))
        self.assertIsNone(rig_state.covers(None, 7_000_000))
        self.assertIsNone(rig_state.covers(rig_state.parse_caps(KX3_CAPS), 7_000_000))   # no ranges listed

    def test_old_style_header(self):
        c = rig_state.parse_caps("TX ranges status, region 2: OK\n1800000 Hz - 2000000 Hz\nGet level: AF\n")
        self.assertEqual(c["tx_ranges"], [(1800000, 2000000)])


class ShortWindow(unittest.TestCase):
    def test_short_wide_keeps_buttons_beside(self):
        import rig_display_gtk as rd
        self.assertEqual(rd.fit_for(924, 520), "short")      # FZ-M1 landscape: buttons beside, small digits
        self.assertEqual(rd.fit_for(924, 900), "compact")
        self.assertEqual(rd.fit_for(600, 520), "tight")       # narrow wins
        self.assertEqual(rd.fit_for(1076), "wide")
