"""Mercury encryption (mercury_crypto): the setting, keys in Mercury's own
format, mercury.ini, the start check, kits, and the indicators' models.
Never touches the real config or keys: every path is a temp folder."""

import base64
import hashlib
import importlib.util
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mercury_crypto as mcr  # noqa: E402
import settings_share  # noqa: E402

HAVE = importlib.util.find_spec("cryptography") is not None

# RFC 7748 section 6.1: Alice's X25519 key pair -- what libsodium's crypto_scalarmult_base
# (mercury-keygen) gives for the same private key
ALICE_PRIV = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
ALICE_PUB = bytes.fromhex("8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")


def cfg_in(d, **mc):
    return {"mercury": dict({"workdir": os.path.join(d, "work"), "mycall": "AG7JC-2"}, **mc)}


class Setting(unittest.TestCase):
    def test_off_by_default_and_until_hf_stops(self):
        self.assertEqual(mcr.settings({})["mode"], "off")
        self.assertEqual(mcr.settings({})["hold"], "session")
        self.assertFalse(mcr.armed({}))
        self.assertEqual(mcr.settings({"mercury": {"crypto": {"mode": "on!", "hold": "x"}}})["mode"], "off")

    def test_session_hold_turns_itself_off(self):
        cfg = {}
        mcr.set_mode(cfg, "required", now=100)
        self.assertTrue(mcr.armed(cfg))
        self.assertEqual(cfg["mercury"]["crypto"]["since"], 100)
        self.assertTrue(mcr.end_of_session(cfg))
        self.assertFalse(mcr.armed(cfg))
        self.assertFalse(mcr.end_of_session(cfg))                 # already off
        mcr.set_mode(cfg, "optional")
        mcr.set_hold(cfg, "always")
        self.assertFalse(mcr.end_of_session(cfg))                 # "any time": stays on
        self.assertEqual(mcr.settings(cfg)["mode"], "optional")
        with self.assertRaises(mcr.Bad):
            mcr.set_mode(cfg, "maybe")
        with self.assertRaises(mcr.Bad):
            mcr.set_hold(cfg, "forever")

    def test_status_text(self):
        self.assertIn("in the clear", mcr.status_text({}))
        cfg = {}
        mcr.set_mode(cfg, "optional")
        self.assertIn("links in the clear until a message needs it", mcr.status_text(cfg))   # the default
        mcr.set_links(cfg, "always")
        self.assertIn("MIXED", mcr.status_text(cfg))
        self.assertIn("Mercury's optional", mcr.status_text(cfg))
        self.assertIn("back to OFF when HF stops", mcr.status_text(cfg))
        self.assertIn("This link is encrypted", mcr.status_text(cfg, "enc"))

    def test_mercury_events(self):
        # Mercury 1.9.27's own log wording (datalink_arq/arq.c, arq_crypto.c)
        ev = mcr.event_from_line("I Not answering AG7JC-3: encryption is required and there is no key for that station")
        self.assertEqual(ev, ("refused_in", ("AG7JC-3", "there is no key for that station")))
        self.assertIn("AG7JC-3 called and wasn't answered", mcr.event_text(*ev))
        self.assertIn("no key for it here", mcr.event_text(*ev))
        ev = mcr.event_from_line("Not answering N1CALL: encryption is required and the CALL did not offer it")
        self.assertIn("didn't offer encryption", mcr.event_text(*ev))
        ev = mcr.event_from_line("W Not calling AG7JC: encryption is required and there is no key for this station")
        self.assertEqual(ev[0], "refused_out")
        self.assertIn("Not calling AG7JC", mcr.event_text(*ev))
        ev = mcr.event_from_line("W Ending the session: encryption is required and the peer did not agree to it")
        self.assertIn("didn't agree to encryption", mcr.event_text(*ev))
        ev = mcr.event_from_line("W handshake failed: wrong key, tampered or replayed")
        self.assertIn("keys don't match", mcr.event_text(*ev))
        ev = mcr.event_from_line("I Session encrypted; peer key fingerprint 212d6687d3a647d1")
        self.assertEqual(ev, ("fp", ("212d6687d3a647d1",)))
        self.assertIsNone(mcr.event_text(*ev))
        self.assertEqual(mcr.fingerprint_text("212d6687d3a647d1"), "212d 6687 d3a6 47d1")
        self.assertIsNone(mcr.event_from_line("I Connected to AG7JC (not encrypted)"))

    def test_lines_of_mercury_1929_and_after(self):
        """Dec 25: 1.9.29 compresses by default and says so in the fingerprint line; the merged
        #893 says when a CALL offering encryption is answered in the clear."""
        ev = mcr.event_from_line("[INF] [arq] Session encrypted, its payload compressed; "
                                 "peer key fingerprint d1cc58c10ae907d6")
        self.assertEqual(ev, ("fp", ("d1cc58c10ae907d6",)))
        ev = mcr.event_from_line("[INF] [arq] AG7JC-3's CALL offers encryption; answering in the clear "
                                 "(encryption is off here, or there is no key for it)")
        self.assertEqual(ev, ("clear_in", ("AG7JC-3",)))
        self.assertIn("AG7JC-3 called offering encryption", mcr.event_text(*ev))

    def test_lines(self):
        self.assertEqual(mcr.from_line("TNC: ENCRYPTED LINK"), "enc")
        self.assertEqual(mcr.from_line("TNC: UNENCRYPTED LINK"), "clear")
        self.assertEqual(mcr.from_line("ENCRYPTION READY"), "ready")
        self.assertEqual(mcr.from_line("TNC: ENCRYPTION DISABLED"), "disabled")
        self.assertIsNone(mcr.from_line("TNC: CONNECTED AG7JC-2 AG7JC 2300"))
        self.assertIsNone(mcr.from_line(""))


@unittest.skipUnless(HAVE, "python3-cryptography isn't installed")
class Keys(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_same_math_as_mercury_keygen(self):
        self.assertEqual(mcr._pub_of(ALICE_PRIV), ALICE_PUB)
        # Mercury's fingerprint: the first 8 bytes of SHA-256 of the public key, in hex
        self.assertEqual(mcr.fingerprint(ALICE_PUB).replace(" ", ""), hashlib.sha256(ALICE_PUB).hexdigest()[:16])

    def test_make_key(self):
        self.assertIsNone(mcr.station_pub(self.d))
        pub = mcr.make_key(self.d, now=5)
        p = mcr.key_path(self.d)
        self.assertEqual(len(p.read_bytes()), 32)
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(p.parent.stat().st_mode), 0o700)
        self.assertEqual(mcr.station_pub(self.d), pub)
        pub2 = mcr.make_key(self.d, now=6)                       # a new one: the old is kept
        self.assertNotEqual(pub, pub2)
        self.assertTrue((p.parent / "station.key.old-6").exists())
        p.write_bytes(b"short")
        with self.assertRaises(mcr.Bad):
            mcr.station_pub(self.d)

    def test_key_owner(self):
        mcr.add_peer("AG7JC", ALICE_PUB, self.d)
        fp = hashlib.sha256(ALICE_PUB).hexdigest()[:16]
        self.assertEqual(mcr.key_owner(fp, self.d), "AG7JC")
        self.assertIsNone(mcr.key_owner("0" * 16, self.d))
        cfg = {}
        mcr.set_mode(cfg, "optional")
        self.assertIn("(AG7JC's)", mcr.status_text(cfg, "enc", fp, self.d))

    def test_peers(self):
        mcr.add_peer("ag7jc", ALICE_PUB, self.d)
        f = mcr.peers_dir(self.d) / "AG7JC.pub"
        self.assertEqual(f.read_bytes(), ALICE_PUB)               # Mercury's own format: 32 raw bytes
        self.assertEqual([(c, fp) for c, _p, fp in mcr.peers(self.d)], [("AG7JC", mcr.fingerprint(ALICE_PUB))])
        self.assertEqual(mcr.read_pub(f), ("AG7JC", ALICE_PUB))
        out = mcr.write_pub("AG7JC-3", ALICE_PUB, self.d)
        self.assertEqual(out.name, "AG7JC-3.pub")
        bad = Path(self.d) / "AG7JC-4.pub"
        bad.write_text("offgrid-key:AG7JC-4:abc\n")              # an OffGrid signing key, not Mercury's
        with self.assertRaises(mcr.Bad) as e:
            mcr.read_pub(bad)
        self.assertIn("signing key", str(e.exception))
        with self.assertRaises(mcr.Bad):
            mcr.add_peer("not a call", ALICE_PUB, self.d)
        self.assertTrue(mcr.remove_peer("AG7JC", self.d))
        self.assertFalse(mcr.remove_peer("AG7JC", self.d))
        self.assertEqual(mcr.peers(self.d), [])


@unittest.skipUnless(HAVE, "python3-cryptography isn't installed")
class Ini(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.keys = os.path.join(self.d, "keys")
        self.env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(self.d, "xdg")})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_off_and_no_file_writes_nothing(self):
        cfg = cfg_in(self.d)
        p = mcr.apply_ini(cfg, self.keys)
        self.assertFalse(p.exists())
        self.assertIsNone(mcr.check_start(cfg, "/nonexistent/mercury", self.keys))

    def test_writes_into_the_file_mercury_reads(self):
        cfg = cfg_in(self.d)
        os.makedirs(os.path.join(self.d, "xdg", "mercury"))
        user_ini = os.path.join(self.d, "xdg", "mercury", "mercury.ini")
        open(user_ini, "w").write("[audio]\ntx_gain_db = -4\n")
        mcr.make_key(self.keys)
        mcr.set_mode(cfg, "optional")
        mcr.set_links(cfg, "always")
        p = mcr.apply_ini(cfg, self.keys)
        self.assertEqual(str(p), user_ini)                       # no working-folder file: ~/.config/mercury's
        ini = settings_share.read_ini(p)
        self.assertEqual(ini["audio"]["tx_gain_db"], "-4")       # the rest kept
        text = open(p).read()
        self.assertIn("mode = optional", text)
        self.assertIn(f"key_file = {mcr.key_path(self.keys)}", text)
        self.assertIn(f"peers_dir = {mcr.peers_dir(self.keys)}", text)
        self.assertNotIn("crypto", ini)                          # and never in shared settings
        mcr.set_mode(cfg, "off")
        mcr.apply_ini(cfg, self.keys)
        self.assertIn("mode = off", open(p).read())

    def test_start_check(self):
        cfg = cfg_in(self.d)
        work = os.path.join(self.d, "work")
        os.makedirs(work)
        ini = os.path.join(work, "mercury.ini")
        open(ini, "w").write("[crypto]\nmode = required\n")      # changed by hand, but OFF here
        self.assertIsNone(mcr.check_start(cfg, "/x", self.keys))  # OffGrid writes off over it
        self.assertIn("mode = off", open(ini).read())
        mcr.set_mode(cfg, "required")
        self.assertIn("no encryption key", mcr.check_start(cfg, "/x", self.keys))
        mcr.make_key(self.keys)
        with mock.patch.object(mcr, "has_crypto", return_value=False):
            self.assertIn("built without encryption", mcr.check_start(cfg, "/x", self.keys))
        with mock.patch.object(mcr, "has_crypto", return_value=True):
            self.assertIsNone(mcr.check_start(cfg, "/x", self.keys))
        with mock.patch.object(mcr, "has_crypto", return_value=None):   # can't tell: Mercury itself refuses
            self.assertIsNone(mcr.check_start(cfg, "/x", self.keys))
        with mock.patch("settings_share._set_ini", side_effect=OSError("read-only")):
            self.assertIn("couldn't write", mcr.check_start(cfg, "/x", self.keys))

    def test_has_crypto(self):
        ok = mock.Mock(returncode=0, stdout="\tlibsodium.so.23 => /lib/libsodium.so.23\n")
        no = mock.Mock(returncode=0, stdout="\tlibasound.so.2 => /lib/libasound.so.2\n")
        with mock.patch("subprocess.run", return_value=ok):
            self.assertTrue(mcr.has_crypto("/usr/bin/mercury"))
        with mock.patch("subprocess.run", return_value=no):
            self.assertFalse(mcr.has_crypto("/usr/bin/mercury"))
        with mock.patch("subprocess.run", side_effect=OSError):
            self.assertIsNone(mcr.has_crypto("/usr/bin/mercury"))


@unittest.skipUnless(HAVE, "python3-cryptography isn't installed")
class Kits(unittest.TestCase):
    def test_public_keys_ride_in_the_kit(self):
        import keys
        import station_kit as sk
        d = tempfile.mkdtemp()
        with mock.patch.object(keys, "DIR", Path(d) / "sign"):
            pub = keys.station_pub()
        other = mcr._pub_of(os.urandom(32))
        kit = sk.build("AG7JC", pub, [("AG7JC-3", "Offgrid")], mercury_keys=[("AG7JC", ALICE_PUB), ("AG7JC-3", other),
                                                                            ("AG7JC-4", b"short")])
        self.assertEqual([e["call"] for e in kit["mercury_keys"]], ["AG7JC", "AG7JC-3"])
        self.assertEqual(base64.b64decode(kit["mercury_keys"][0]["pub"]), ALICE_PUB)
        self.assertNotIn("station.key", sk.dumps(kit))
        k = sk.loads(sk.dumps(kit))
        self.assertTrue(any(line.startswith("Encryption keys: AG7JC (") for line in sk.describe(k)))
        kd = os.path.join(d, "enc")
        _ch, notes0 = sk.apply(k, {"mercury": {}}, "AG7JC-3", plans_dir=os.path.join(d, "plans"), key_dir=kd)
        self.assertTrue(any("weren't compared" in n for n in notes0))         # words not compared: no keys
        self.assertEqual(mcr.peers(kd), [])
        _ch, notes = sk.apply(k, {"mercury": {}}, "AG7JC-3", plans_dir=os.path.join(d, "plans"), key_dir=kd,
                              trusted=True)
        self.assertEqual([c for c, _p, _f in mcr.peers(kd)], ["AG7JC"])        # never its own call
        self.assertIn("encryption keys: AG7JC", notes)


class Indicators(unittest.TestCase):
    def test_status_bar(self):
        import status_bar
        base = {"hf_on": True, "mercury": {"running": True}}
        self.assertIsNone(status_bar.model(base)["enc"])
        m = status_bar.model(dict(base, crypto={"armed": True, "link": None, "text": "t", "mode": "optional"}))
        self.assertEqual(m["enc"][:2], ("MIXED", "mixed"))
        self.assertEqual(status_bar.model(dict(base, crypto={"armed": True, "link": "enc"}))["enc"][:2],
                         ("ENC", "live"))
        self.assertEqual(status_bar.model(dict(base, crypto={"armed": True, "link": "clear"}))["enc"][:2],
                         ("CLEAR", "clear"))

    def test_encrypted_windows(self):
        import signal_log
        recs = [{"t": 1000, "dur": 60, "result": "contact", "encrypted": True, "peer": "AG7JC", "band": "20m"},
                {"t": 5000, "dur": 30, "result": "contact", "encrypted": False, "peer": "AG7JC", "band": "20m"},
                {"t": 9000, "result": "no answer", "peer": "AG7JC"}]
        wins = signal_log.enc_windows(recs)
        self.assertEqual(wins, [(1000, 1060)])
        self.assertTrue(signal_log.in_windows(1030, wins))
        self.assertTrue(signal_log.in_windows(1170, wins))          # noticed a little after the link ended
        self.assertFalse(signal_log.in_windows(1200, wins))
        self.assertFalse(signal_log.in_windows(5010, wins))         # a clear link
        self.assertTrue(signal_log.last_contact(recs[:1]).endswith("· ENC"))
        self.assertIn("1 encrypted", signal_log.summary(recs)[0][1])
        log = signal_log.SignalLog("AG7JC-2", path=os.path.join(tempfile.mkdtemp(), "s.jsonl"))
        log.on_state("connected", "CONNECTED AG7JC-2 ↔ AG7JC", now=100)
        log.on_activity("crypto", "enc")
        self.assertEqual(log.enc_windows(now=130, records=[]), [(100, 130)])   # the link going now

    def test_map_card_rows(self):
        import map_mini_gtk as mm
        st = [{"src": "hf", "call": "AG7JC-3", "t": 1030, "km": 5.0, "brg": 90.0, "grid": "DM12"},
              {"src": "hf", "call": "AG7JC-4", "t": 3000, "km": 9.0, "brg": 10.0, "grid": "DM12"},
              {"src": "aprs", "call": "N6CALL-9", "t": 1030, "km": 2.0, "brg": 0.0, "grid": "DM12"}]
        got = mm.rows(st, 5, now=4000, enc=[(1000, 1060)])
        self.assertTrue(got[0][2].endswith("· ENC"))
        self.assertNotIn("ENC", got[1][2])
        self.assertNotIn("ENC", got[2][2])                           # APRS never comes over Mercury

    def test_signal_log_marks_encrypted_contacts(self):
        import json
        import signal_log
        p = os.path.join(tempfile.mkdtemp(), "s.jsonl")
        log = signal_log.SignalLog("AG7JC-2", path=p)
        log.on_state("connected", "CONNECTED AG7JC-2 ↔ AG7JC", now=10)
        log.on_activity("crypto", "enc")
        log.on_state("idle", "IDLE", now=40)
        log.on_state("connected", "CONNECTED AG7JC-2 ↔ AG7JC", now=50)
        log.on_state("idle", "IDLE", now=60)                     # encryption off: nothing said
        recs = [json.loads(line) for line in open(p)]
        self.assertTrue(recs[0]["encrypted"])
        self.assertNotIn("encrypted", recs[1])




class StandinBadKey(unittest.TestCase):
    def test_call_in_line(self):
        ev = mcr.event_from_line("[INF] [arq] Incoming connection from AG7JC-2 on AG7JC (pending)")
        self.assertEqual(ev, ("call_in", ("AG7JC-2", "AG7JC")))


if __name__ == "__main__":
    unittest.main()
