"""Mercury version check: this machine's binary vs home's published version."""
import http.server, json, os, sys, tempfile, threading, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mercury_check as mc


def fake(d, version=None):
    p = os.path.join(d, "mercury")
    with open(p, "w") as f:
        if version:
            f.write(f'#!/bin/sh\n[ "$1" = -V ] && printf "\\033[0;31mRhizomatica Mercury Version {version} '
                    f'(git edca701b)\\033[0m\\n"\n')
        else:
            f.write('#!/bin/sh\necho "Usage: mercury [-h] ..." >&2\nexit 255\n')
    os.chmod(p, 0o755)
    return p


class Serve:
    def __init__(self, doc):
        body = json.dumps(doc).encode()
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(body)
            def log_message(self, *a): pass
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/hf-contact.json"


class MercuryCheck(unittest.TestCase):
    def setUp(self):
        # only the built-in table: never a version table cached on this computer
        import mercury_update
        from pathlib import Path
        from unittest import mock
        p = mock.patch.object(mercury_update, "GROUPS_FILE", Path(tempfile.mkdtemp()) / "none.json")
        p.start()
        self.addCleanup(p.stop)

    def test_binary_version(self):
        self.assertEqual(mc.binary_version(fake(tempfile.mkdtemp(), "1.9.21")), ("ok", "1.9.21"))
        self.assertEqual(mc.binary_version(fake(tempfile.mkdtemp())), ("old", None))
        self.assertEqual(mc.binary_version("/nonexistent/mercury"), ("missing", None))
        self.assertEqual(mc.binary_version(""), ("missing", None))

    def test_home_version(self):
        s = Serve({"status": "listening", "mercury_version": "1.9.21"})
        self.assertEqual(mc.home_version(s.url), "1.9.21")
        self.assertIsNone(mc.home_version(Serve({"mercury_version": "1.9.21<b>"}).url))
        self.assertIsNone(mc.home_version(Serve({"status": "off"}).url))
        self.assertIsNone(mc.home_version("http://127.0.0.1:1/x.json", timeout=2))     # offline
        self.assertIsNone(mc.home_version(""))                                          # not set
        s.srv.shutdown()

    def test_summarize(self):
        self.assertEqual(mc.summarize(("ok", "1.9.21"), "1.9.21", "AG7JC"), ("green", "1.9.21 · AG7JC 1.9.21 ✓", False))
        light, text, mismatch = mc.summarize(("ok", "1.9.13"), "1.9.21", "AG7JC")
        self.assertEqual((light, mismatch), ("orange", True))
        self.assertIn("AG7JC runs 1.9.21", text)
        self.assertTrue(mc.summarize(("old", None), "1.9.21")[2])
        self.assertEqual(mc.summarize(("ok", "1.9.21"), None)[:1], ("green",))           # offline: no warning
        self.assertFalse(mc.summarize(("ok", "1.9.21"), None)[2])
        self.assertEqual(mc.summarize(("missing", None), "1.9.21"), ("gray", "Mercury not found", False))
        # 1.9.20 and later all connect to each other
        self.assertEqual(mc.summarize(("ok", "1.9.21"), "1.9.22", "AG7JC"),
                         ("green", "1.9.21 · AG7JC 1.9.22 ✓ (they connect)", False))
        light, text, mismatch = mc.summarize(("ok", "1.9.13"), "1.9.22", "AG7JC")
        self.assertEqual((light, mismatch), ("orange", True))
        self.assertIn("update to 1.9.22 or newer", text)
        # Mercury's table (RELEASE-1.9.25.md): each group connects only within itself
        self.assertTrue(mc.compatible("1.9.13", "1.9.17"))            # the ARQ before the carousel
        self.assertFalse(mc.compatible("1.9.18", "1.9.19"))
        self.assertTrue(mc.compatible("1.9.20", "1.9.24"))
        self.assertFalse(mc.compatible("1.9.24", "1.9.25"))           # 1.9.25 broke from 1.9.20-1.9.24
        light, text, mismatch = mc.summarize(("ok", "1.9.24"), "1.9.25", "AG7JC")
        self.assertEqual((light, mismatch), ("orange", True))
        self.assertIn("update to 1.9.25 or newer", text)
        self.assertTrue(mc.compatible("1.9.25", "1.9.26"))            # 1.9.26's notes: same family
        self.assertFalse(mc.compatible("1.9.26", "1.9.27"))           # 1.9.27 connects only to 1.9.27
        self.assertTrue(mc.compatible("1.9.27", "1.9.27"))
        self.assertIsNone(mc.compatible("1.9.28", "1.9.30"))          # newer than the table: can't say
        light, text, mismatch = mc.summarize(("ok", "1.9.27"), "1.9.26", "AG7JC")
        self.assertEqual((light, mismatch), ("orange", True))
        self.assertIn("AG7JC needs 1.9.27 too (or put this station back on 1.9.26)", text)
        self.assertIn("update to 1.9.27 or newer", mc.summarize(("ok", "1.9.26"), "1.9.27", "AG7JC")[1])
        self.assertTrue(mc.compatible("1.9.26", "1.9.26"))

    def test_version_clash_from_the_log(self):
        line = ("W CALL for AG7JC-2 from Mercury 1.9.24 or older (protocol minor 1): "
                "the versions do not connect, not answered")
        self.assertIn("1.9.24 or older", mc.version_clash(line))
        self.assertIn("much older", mc.version_clash("CALL for AG7JC from another protocol version "
                                                     "(Mercury 1.9.x?): not answered"))
        self.assertIsNone(mc.version_clash("CONNECTED AG7JC-2 AG7JC 2300"))
        # 1.9.27's wording
        line = ("W CALL for AG7JC from a station of protocol minor 2 (Mercury 1.9.26 or older; this build "
                "is minor 3): the versions do not connect, not answered")
        self.assertIn("Mercury 1.9.26 or older", mc.version_clash(line))
        self.assertIn("One of you needs to update", mc.version_clash(
            "I CALL: AG7JC answered on a protocol minor this build does not connect to -- giving up, not calling on"))

    def test_encryption(self):
        from unittest import mock
        d = tempfile.mkdtemp()
        work, home = os.path.join(d, "work"), os.path.join(d, "home")
        os.makedirs(work)
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(home, ".config")}):
            paths = mc.ini_files(work, home=home)
        self.assertEqual(paths[0], os.path.join(work, "mercury.ini"))
        self.assertEqual(paths[1], os.path.join(home, ".config", "mercury", "mercury.ini"))
        self.assertEqual(mc.ini_files(work, extra_args=["-x", "-C", "/x/m.ini"]), ["/x/m.ini"])
        self.assertEqual(mc.crypto_mode(paths), ("off", None))               # no file: Mercury's default
        os.makedirs(os.path.dirname(paths[1]))
        with open(paths[1], "w") as f:
            f.write("[crypto]\nmode = required   ; keys in peers_dir\n")
        self.assertEqual(mc.crypto_mode(paths), ("required", paths[1]))
        self.assertEqual(mc.crypto_mode(paths)[0], "required")
        with open(paths[0], "w") as f:                                      # the working directory's wins
            f.write("[audio]\ntx_gain_db = -3\n[crypto]\n; mode = optional\n")
        self.assertEqual(mc.crypto_mode(paths), ("off", paths[0]))
        with open(paths[0], "w") as f:
            f.write("[Crypto]\nMode = Optional\n")
        self.assertEqual(mc.crypto_mode(paths), ("optional", paths[0]))
        import hf_mail                       # the link stays "connected"; ENC is shown beside it
        self.assertIsNone(hf_mail.link_state_from_line("TNC: ENCRYPTED LINK"))
        self.assertIsNone(hf_mail.link_state_from_line("TNC: UNENCRYPTED LINK"))


class Mercury1928(unittest.TestCase):
    def test_1928_alone(self):
        self.assertTrue(mc.compatible("1.9.28", "1.9.28"))
        for old in ("1.9.27", "1.9.26", "1.9.21"):
            self.assertFalse(mc.compatible("1.9.28", old), old)
        light, text, mismatch = mc.summarize(("ok", "1.9.26"), "1.9.28", "AG7JC")
        self.assertTrue(mismatch)
        self.assertIn("update to 1.9.28", text)

    def test_1927_hearing_1928_is_told_the_caller_is_newer(self):
        line = ("W CALL for AG7JC-4 from a station of protocol minor 0 (Mercury 1.9.26 or older; this build "
                "is minor 3): the versions do not connect, not answered")
        msg = mc.version_clash(line)
        self.assertIn("NEWER", msg)
        self.assertIn("Update this station", msg)

    def test_1928_hearing_older(self):
        line = ("W CALL for AG7JC from a station of protocol minor 3 (Mercury 1.9.27 or older; this build "
                "is minor 0, wrapped): the versions do not connect, not answered")
        self.assertIn("1.9.27 or older", mc.version_clash(line))

    def test_updater_without_release_notes(self):
        import mercury_update as mu
        self.assertEqual(mu.verdict("1.9.26", "1.9.28", None), "breaks")
        self.assertEqual(mu.verdict("1.9.27", "1.9.28", None), "breaks")
        self.assertEqual(mu.verdict("1.9.28", "1.9.28", None), "same")


if __name__ == "__main__":
    unittest.main()


class Dec27(unittest.TestCase):
    def test_1929_with_1928(self):
        import mercury_check as mc
        self.assertIs(mc.compatible("1.9.29", "1.9.28"), True)
        self.assertIs(mc.compatible("1.9.29", "1.9.27"), False)
