"""Check for updates… (Dec 30): each project's newest release, from its own source."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app_updates
import programs_cli

HERE = Path(__file__).resolve().parent


def gh(tag, *names, digest=True):
    return json.dumps({"tag_name": tag, "assets": [
        {"name": n, "browser_download_url": f"https://github.com/x/releases/download/{tag}/{n}",
         **({"digest": "sha256:" + "ab" * 32} if digest else {})} for n in names]})


RSS = """<rss><channel>
<item><title>/WS_v3.2.1/Linux/ws_3.2.1_261010_amd64.deb</title>
<link>https://sourceforge.net/projects/wsjt-x-improved/files/WS_v3.2.1/Linux/ws_3.2.1_261010_amd64.deb/download</link>
<media:content><media:hash algo="md5">0123456789abcdef0123456789abcdef</media:hash></media:content></item>
<item><title>/WS_v3.3.0/ws_3.3.0_261220_amd64.deb</title>
<link>https://sourceforge.net/projects/wsjt-x-improved/files/WS_v3.3.0/ws_3.3.0_261220_amd64.deb/download</link>
<media:content><media:hash algo="md5">fedcba9876543210fedcba9876543210</media:hash></media:content></item>
<item><title>/WS_v3.3.0/ws-3.3.0_261220.tgz</title>
<link>https://sourceforge.net/projects/wsjt-x-improved/files/WS_v3.3.0/ws-3.3.0_261220.tgz/download</link></item>
</channel></rss>"""

GT = """Package: gridtracker2
Version: 2.261224.1-1146
Architecture: amd64
Filename: ./GridTracker2-2.261224.1-amd64.deb
SHA256: 11aa11aa11aa11aa11aa11aa11aa11aa11aa11aa11aa11aa11aa11aa11aa11aa

Package: gridtracker2
Version: 2.270105.0-1160
Architecture: amd64
Filename: ./GridTracker2-2.270105.0-amd64.deb
SHA256: 22bb22bb22bb22bb22bb22bb22bb22bb22bb22bb22bb22bb22bb22bb22bb22bb

Package: gridtracker2
Version: 2.270105.0-1160
Architecture: arm64
Filename: ./GridTracker2-2.270105.0-arm64.deb
SHA256: 33cc33cc33cc33cc33cc33cc33cc33cc33cc33cc33cc33cc33cc33cc33cc33cc
"""


class Latest(unittest.TestCase):
    def test_github(self):
        rel = app_updates.latest("pat", fetch=lambda u: gh("v1.0.2", "pat_1.0.2_linux_arm64.deb",
                                                          "pat_1.0.2_linux_amd64.deb", "pat_1.0.2_darwin.pkg"))
        self.assertEqual((rel["version"], rel["file"]), ("1.0.2", "pat_1.0.2_linux_amd64.deb"))
        self.assertEqual(rel["sum"], "ab" * 32)
        self.assertEqual(rel["checked"], "GitHub's SHA-256")
        rel = app_updates.latest("js8call", fetch=lambda u: gh("v3.1.0", "JS8Call-v3.1.0-x86_64.AppImage",
                                                              digest=False))
        self.assertIsNone(rel["sum"])
        with self.assertRaises(app_updates.Unavailable):
            app_updates.latest("pat", fetch=lambda u: gh("v1.0.2", "pat_1.0.2_windows.zip"))

    def test_sourceforge(self):
        rel = app_updates.latest("wsjtx", fetch=lambda u: RSS)
        self.assertEqual(rel["version"], "3.3.0")
        self.assertEqual(rel["url"], app_updates.SF_DL + "WS_v3.3.0/ws_3.3.0_261220_amd64.deb")
        self.assertEqual(rel["sum"], "md5:fedcba9876543210fedcba9876543210")

    def test_gridtracker(self):
        rel = app_updates.latest("gridtracker", fetch=lambda u: GT)
        self.assertEqual((rel["version"], rel["file"]), ("2.270105.0", "GridTracker2-2.270105.0-amd64.deb"))
        self.assertEqual(rel["url"], "https://debian.gridtracker.org/debian/GridTracker2-2.270105.0-amd64.deb")
        self.assertEqual(rel["sum"], "22bb" * 16)
        cmd = app_updates.update_cmd("gridtracker", HERE, rel)
        self.assertEqual(cmd[2], "deb")
        self.assertEqual(cmd[-1], "GridTracker2")            # still replaces an old AppImage

    def test_moved_page(self):
        import urllib.error

        def gone(u):
            raise urllib.error.HTTPError(u, 404, "Not Found", {}, None)
        with self.assertRaises(app_updates.Unavailable) as c:
            app_updates.latest("gridtracker", fetch=gone)
        self.assertIn("answered 404", str(c.exception))

    def test_offline(self):
        def down(u):
            raise OSError("no route")
        with self.assertRaises(app_updates.Unavailable) as c:
            app_updates.latest("pat", fetch=down)
        self.assertIn("offline", str(c.exception))

    def test_compare(self):
        self.assertEqual(app_updates.compare("pat", "1.0.1", "1.0.2"), "newer")
        self.assertEqual(app_updates.compare("gridtracker", "2.261224.1-1146", "2.261224.1"), "same")
        self.assertEqual(app_updates.compare("wsjtx", "3.3.0", "3.2.1"), "older")


class Md5(unittest.TestCase):
    def test_install_app_takes_md5(self):
        home = Path(tempfile.mkdtemp())
        f = home / "JS8Call-v3.1.0-x86_64.AppImage"
        f.write_text("x")
        md5 = subprocess.run(["md5sum", str(f)], capture_output=True, text=True).stdout.split()[0]
        env = dict(os.environ, HOME=str(home), APPIMAGE_DIR=str(home / "A"), OGC_SKIP_FUSE="1")
        r = subprocess.run(["bash", str(HERE / "tools" / "install-app.sh"), "appimage", "js8call", str(f),
                            "md5:" + md5, f.name, "3.1.0"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("fingerprint checked (md5", r.stdout)
        r = subprocess.run(["bash", str(HERE / "tools" / "install-app.sh"), "appimage", "js8call", str(f),
                            "md5:" + "0" * 32, f.name, "3.1.0"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 4)


class Cli(unittest.TestCase):
    def test_check_and_update(self):
        said, ran = [], []
        rel = {"version": "1.0.2", "url": "https://x/pat_1.0.2_linux_amd64.deb", "file": "pat_1.0.2_linux_amd64.deb",
               "sum": "ab" * 32, "source": "github.com/la5nta/pat", "checked": "GitHub's SHA-256"}
        with mock.patch("app_updates.latest", return_value=rel), \
             mock.patch("app_pins.state", return_value=("current", "1.0.1")):
            rc = programs_cli.main(["check", "pat"], cfg={"mercury": {}}, out=said.append)
            self.assertEqual(rc, 0)
            self.assertIn("UPDATE", said[-1])
            rc = programs_cli.main(["update", "pat"], cfg={"mercury": {}}, out=said.append,
                                   run=lambda a: ran.append(a) or 0)
        self.assertEqual(rc, 0)
        self.assertIn("pat_1.0.2_linux_amd64.deb", ran[0])
        self.assertIn("ab" * 32, ran[0])


if __name__ == "__main__":
    unittest.main()
