"""Programs: what's here, what's needed for the parts that are on, and the
connector installer (against a stand-in repo)."""

import copy
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import config as cfgmod
import features
import programs


def cfg_with(preset="basic", **mc):
    c = copy.deepcopy(cfgmod.DEFAULT_CONFIG)
    features.apply_preset(c, preset)
    c["mercury"].update(mc)
    c["venv_bin"] = str(Path(tempfile.mkdtemp()) / "venv" / "bin")
    c["other_apps"] = {"wsjtx": "/nonexistent/ws", "js8call": "/nonexistent/js8", "gridtracker": "/nonexistent/gt"}
    return c


class Check(unittest.TestCase):
    def test_needed_follows_features(self):
        res = {p["id"]: p for p in programs.check_all(cfg_with("basic", binary="/nonexistent/mercury",
                                                                connector_binary="/nonexistent/c"))}
        self.assertTrue(res["mercury"]["needed"])
        self.assertFalse(res["mercury"]["here"])
        self.assertFalse(res["rnsd"]["needed"])                # mesh is off in Basic: not asked for
        self.assertFalse(res["js8call"]["needed"])
        res = {p["id"]: p for p in programs.check_all(cfg_with("everything"))}
        self.assertTrue(res["rnsd"]["needed"] and res["meshchatx"]["needed"] and res["gridtracker"]["needed"])
        self.assertEqual(res["rnsd"]["install"], "reticulum")

    def test_installed_shows_where(self):
        d = Path(tempfile.mkdtemp())
        conn = d / "mercury-connector"
        conn.write_text("#!/bin/sh\n")
        conn.chmod(0o755)
        venv = d / "venv" / "bin"
        venv.mkdir(parents=True)
        for b in ("rnsd", "meshchatx"):
            (venv / b).write_text("#!/bin/sh\n")
            (venv / b).chmod(0o755)
        c = cfg_with("everything", connector_binary=str(conn))
        c["venv_bin"] = str(venv)
        res = {p["id"]: p for p in programs.check_all(c)}
        self.assertTrue(res["connector"]["here"])
        self.assertIn(str(conn), res["connector"]["detail"])
        self.assertTrue(res["rnsd"]["here"] and res["meshchatx"]["here"])


@unittest.skipUnless(shutil.which("git") and shutil.which("make") and shutil.which("gcc"), "needs git/make/gcc")
class ConnectorInstall(unittest.TestCase):
    def _repo(self):
        src = Path(tempfile.mkdtemp()) / "fork"
        src.mkdir()
        (src / "Makefile").write_text("all:\n\tprintf '#!/bin/sh\\necho built $(CFLAGS)\\n' > mercury-connector"
                                      " && chmod +x mercury-connector\nclean:\n\trm -f mercury-connector\n")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        for cmd in (["git", "init", "-q", "-b", "multi-peer"], ["git", "add", "."], ["git", "commit", "-qm", "one"]):
            subprocess.run(cmd, cwd=src, check=True, env=env)
        return src, env

    def test_clone_build_then_update(self):
        src, env = self._repo()
        dest = Path(tempfile.mkdtemp()) / "mercury-connector"
        script = str(Path(__file__).resolve().parent / "tools" / "install-connector.sh")
        r = subprocess.run(["bash", script, str(dest), str(src), "multi-peer"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((dest / "shim" / "hamlib" / "config.h").exists())
        out = subprocess.run([str(dest / "mercury-connector")], capture_output=True, text=True).stdout
        self.assertIn("-I./shim", out)
        # a new commit upstream: Install again moves forward
        (src / "NEW").write_text("x")
        subprocess.run(["git", "add", "."], cwd=src, check=True, env=env)
        subprocess.run(["git", "commit", "-qm", "two"], cwd=src, check=True, env=env)
        r = subprocess.run(["bash", script, str(dest), str(src), "multi-peer"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((dest / "NEW").exists())
        # local changes: left alone
        (dest / "Makefile").write_text("changed")
        r = subprocess.run(["bash", script, str(dest), str(src), "multi-peer"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 3)
        self.assertEqual((dest / "Makefile").read_text(), "changed")

    def test_command_from_config(self):
        c = cfg_with(connector_binary="/home/x/mercury-connector/mercury-connector",
                     connector_repo="https://git.example/fork.git", connector_branch="multi-peer")
        cmd = programs.install_cmd("connector", c)
        self.assertEqual(cmd[2:], ["/home/x/mercury-connector", "https://git.example/fork.git", "multi-peer"])


class Optional(unittest.TestCase):
    def test_gps_and_ble_are_offered_not_warned(self):
        import deps
        self.assertNotIn("python3-bleak", [p for p, _w in deps.missing()])
        opt = {o["key"]: o for o in deps.optional_status()}
        self.assertEqual(opt["gps"]["packages"], ["gpsd", "gpsd-clients", "chrony"])
        self.assertTrue((programs.HERE / opt["gps"]["script"]).exists())
        self.assertEqual(opt["ble"]["packages"], ["python3-bleak"])

if __name__ == "__main__":
    unittest.main()
