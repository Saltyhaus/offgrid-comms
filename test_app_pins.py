"""Pat, WS, JS8Call and GridTracker: pinned installs (Dec 29)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app_pins
import programs

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "tools" / "install-app.sh"


class Pins(unittest.TestCase):
    def test_pins_are_whole(self):
        for key, p in app_pins.PINS.items():
            self.assertIn(p["kind"], ("deb", "appimage"), key)
            self.assertTrue(p["url"].startswith("https://"), key)
            self.assertTrue(p["url"].endswith(p["file"]), key)
            self.assertIn(p["version"].lstrip("v"), p["file"].replace("v", ""), key)
            if p["sha256"]:
                self.assertRegex(p["sha256"], r"^[0-9a-f]{64}$", key)

    def test_versions_compare(self):
        self.assertEqual(app_pins.vt("v3.0.3"), (3, 0, 3))
        self.assertEqual(app_pins.vt("Pat v1.0.1 (2ad31e8) linux/amd64"), (1, 0, 1))
        self.assertEqual(app_pins.vt("GridTracker2-2.261117.7-x86_64.AppImage"), (2, 261117, 7))
        self.assertIsNone(app_pins.vt("dev"))

    def test_state(self):
        def run(v):
            return lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=v, stderr="")
        with mock.patch("shutil.which", return_value="/usr/bin/pat"):
            self.assertEqual(app_pins.state("pat", run=run("Pat v1.0.1 (2ad31e8)"))[0], "current")
            self.assertEqual(app_pins.state("pat", run=run("Pat v0.16.0"))[0], "older")
            self.assertEqual(app_pins.state("pat", run=run("Pat v1.1.0"))[0], "newer")
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(app_pins.state("pat")[0], "missing")
        self.assertEqual(app_pins.state("wsjtx", run=run("ii  3.2.1\n"))[0], "current")
        self.assertEqual(app_pins.state("wsjtx", run=run("rc  3.2.1\n"))[0], "missing")     # removed, config left
        # GridTracker: the .deb, or (the MSI's way) an older AppImage of it -> Update to the .deb
        self.assertEqual(app_pins.state("gridtracker", run=run("ii  2.261224.1\n"))[0], "current")
        with mock.patch("other_apps.find", return_value="/x/GridTracker2-2.261117.7-x86_64.AppImage"):
            self.assertEqual(app_pins.state("gridtracker", run=run("")), ("older", "2.261117.7"))
        with mock.patch("other_apps.find", return_value="/x/JS8Call-v3.0.2-x86_64.AppImage"):
            self.assertEqual(app_pins.state("js8call"), ("older", "3.0.2"))

    def test_install_cmd(self):
        c = programs.install_cmd("app:js8call", {})
        self.assertEqual(c[:4], ["bash", str(SCRIPT), "appimage", "js8call"])
        self.assertEqual(c[4], app_pins.PINS["js8call"]["url"])
        self.assertEqual(c[5], app_pins.PINS["js8call"]["sha256"])
        f = app_pins.install_cmd("js8call", HERE, source="/media/x/JS8Call-v3.0.3-x86_64.AppImage")
        self.assertEqual((f[4], f[5]), ("/media/x/JS8Call-v3.0.3-x86_64.AppImage", app_pins.PINS["js8call"]["sha256"]))
        other = app_pins.install_cmd("js8call", HERE, source="/media/x/JS8Call-v3.0.4-x86_64.AppImage")
        self.assertEqual(other[5], "-")          # another version from a file: no fingerprint to hold it to
        self.assertEqual(programs.install_cmd("app:pat", {})[5], "-")

    def test_programs_rows(self):
        cfg = {"mercury": {}, "features": {"other_apps": True}}
        with mock.patch("app_pins.state", return_value=("older", "3.0.2")):
            rows = {r["id"]: r for r in programs.check_all(cfg)}
        for k in ("pat", "wsjtx", "js8call", "gridtracker"):
            self.assertEqual(rows[k]["install"], "app:" + k)
            self.assertEqual(rows[k]["state"], "older")
            self.assertEqual(rows[k]["pin"], app_pins.PINS[k]["version"])


class Script(unittest.TestCase):
    """tools/install-app.sh with an AppImage from a file (no download, no root)."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.apps = self.home / "Applications"
        self.env = dict(os.environ, HOME=str(self.home), APPIMAGE_DIR=str(self.apps), OGC_SKIP_FUSE="1")
        self.src = self.home / "usb"
        self.src.mkdir()

    def run_it(self, f, sha, name):
        return subprocess.run(["bash", str(SCRIPT), "appimage", "js8call", str(f), sha, name, "3.0.3"],
                              capture_output=True, text=True, env=self.env, timeout=60)

    def test_installs_and_keeps_the_old_one(self):
        self.apps.mkdir()
        (self.apps / "JS8Call-v3.0.2-x86_64.AppImage").write_text("old")
        f = self.src / "JS8Call-v3.0.3-x86_64.AppImage"
        f.write_text("#!/bin/sh\nexit 1\n")
        sha = subprocess.run(["sha256sum", str(f)], capture_output=True, text=True).stdout.split()[0]
        r = self.run_it(f, sha, f.name)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("fingerprint checked", r.stdout)
        new = self.apps / f.name
        self.assertTrue(new.exists() and os.access(new, os.X_OK))
        self.assertTrue((self.apps / "old" / "JS8Call-v3.0.2-x86_64.AppImage").exists())
        self.assertFalse((self.apps / "JS8Call-v3.0.2-x86_64.AppImage").exists())

    def test_wrong_fingerprint_installs_nothing(self):
        f = self.src / "JS8Call-v3.0.3-x86_64.AppImage"
        f.write_text("not it")
        r = self.run_it(f, "0" * 64, f.name)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("isn't the one OffGrid expects", r.stdout)
        self.assertFalse((self.apps / f.name).exists())

    def test_no_download(self):
        r = self.run_it("https://127.0.0.1:9/nothing.AppImage", "-", "JS8Call-v3.0.3-x86_64.AppImage")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("Install from a file", r.stdout)


class DebReplacesAppImage(unittest.TestCase):
    """GridTracker's .deb over the MSI's AppImage: the AppImage and its menu entry are put away."""

    def test_put_away(self):
        home = Path(tempfile.mkdtemp())
        apps, menu, fake = home / "Applications", home / ".local/share/applications", home / "bin"
        for d in (apps, menu, fake):
            d.mkdir(parents=True)
        (apps / "GridTracker2-2.261117.7-x86_64.AppImage").write_text("old")
        (apps / "JS8Call-v3.0.3-x86_64.AppImage").write_text("stays")
        (menu / "appimage-gridtracker2.desktop").write_text("[Desktop Entry]\n")
        (fake / "pkexec").write_text("#!/bin/sh\necho pkexec \"$@\"\n")
        (fake / "pkexec").chmod(0o755)
        deb = home / "GridTracker2-2.261224.1-amd64.deb"
        deb.write_text("deb")
        env = dict(os.environ, HOME=str(home), APPIMAGE_DIR=str(apps), PATH=f"{fake}:{os.environ['PATH']}")
        r = subprocess.run(["bash", str(SCRIPT), "deb", "gridtracker", str(deb), "-", deb.name, "2.261224.1",
                            "GridTracker2"], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("pkexec apt-get install -y", r.stdout)
        self.assertTrue((apps / "old" / "GridTracker2-2.261117.7-x86_64.AppImage").exists())
        self.assertTrue((apps / "JS8Call-v3.0.3-x86_64.AppImage").exists())
        self.assertFalse((menu / "appimage-gridtracker2.desktop").exists())


class Menu(unittest.TestCase):
    def test_js8call_window_name(self):
        """appimage-menu.sh: JS8Call's .desktop has no StartupWMClass; Qt on Wayland goes by 'js8call'."""
        src = (HERE / "tools" / "appimage-menu.sh").read_text()
        self.assertIn('js8call) echo "js8call"', src)
        self.assertIn("StartupWMClass=$wmc", src)


if __name__ == "__main__":
    unittest.main()
