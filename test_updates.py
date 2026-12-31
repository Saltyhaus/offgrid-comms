"""updates.py and update.sh against real git repos in a temp folder:
a bare "Forgejo", the checkout, and the installed copy."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import updates  # noqa: E402


def git(*a, cwd=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True, env=env)


class Repos(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.remote = self.t / "remote.git"
        git("init", "-q", "--bare", "-b", "main", str(self.remote))
        self.work = self.t / "work"                     # where "you" push from
        git("clone", "-q", str(self.remote), str(self.work))
        (self.work / "app.py").write_text("print('v1')\n")
        (self.work / "test_ok.py").write_text("import unittest\nclass T(unittest.TestCase):\n"
                                              "    def test(self): pass\n")
        (self.work / "update.sh").write_bytes((HERE / "update.sh").read_bytes())
        git("add", "-A", cwd=self.work)
        git("commit", "-qm", "v1", cwd=self.work)
        git("push", "-q", "origin", "HEAD:main", cwd=self.work)
        self.repo = self.t / "offgrid-comms-repo"
        git("clone", "-q", str(self.remote), str(self.repo))
        self.app = self.t / "offgrid-comms"
        self.app.mkdir()
        (self.app / "app.py").write_text("print('v1')\n")

    def push(self, msg="v2", content="print('v2')\n"):
        (self.work / "app.py").write_text(content)
        git("commit", "-qam", msg, cwd=self.work)
        git("push", "-q", "origin", "HEAD:main", cwd=self.work)

    def run_sh(self, *args):
        env = dict(os.environ, OGC_REPO=str(self.repo), OGC_APP=str(self.app), OGC_CONNECTOR=str(self.t / "nc"),
                   OGC_TEST_LOG=str(self.t / "tests.log"))
        return subprocess.run(["bash", str(self.repo / "update.sh"), *args], capture_output=True, text=True,
                              env=env, timeout=120)

    def test_check(self):
        self.assertEqual(updates.check(self.repo)["state"], "current")
        self.push("Add the thing")
        r = updates.check(self.repo)
        self.assertEqual((r["state"], r["count"]), ("available", 1))
        self.assertIn("Add the thing", r["lines"][0])
        self.assertTrue(updates.is_new(r, ""))
        self.assertFalse(updates.is_new(r, r["upstream"]))           # already told
        self.assertEqual(updates.describe(r)[0], "orange")

    def test_offline_is_quiet(self):
        git("remote", "set-url", "origin", str(self.t / "gone.git"), cwd=self.repo)
        r = updates.check(self.repo)
        self.assertEqual(r["state"], "offline")
        self.assertFalse(updates.is_new(r, ""))
        self.assertEqual(updates.describe(r)[0], "gray")
        self.assertEqual(updates.check(self.t / "nope")["state"], "norepo")

    def test_update_sh(self):
        r = self.run_sh("--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.push()
        r = self.run_sh("--check")
        self.assertEqual(r.returncode, 10, r.stdout)
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.app / "app.py").read_text(), "print('v2')\n")
        self.assertFalse((self.app / ".git").exists())
        self.assertIn("OK", r.stdout)                                 # the tests ran
        self.assertEqual(len(list(self.t.glob("offgrid-comms.update-backup-*"))), 1)
        self.assertEqual(self.run_sh("--check").returncode, 0)

    def test_backups_kept_to_two(self):
        import time
        mine = self.t / "offgrid-comms.bak-2026-11-17"          # a backup made by hand
        mine.mkdir()
        for i in range(3):
            self.push(f"v{i+3}", f"print({i})\n")
            self.assertEqual(self.run_sh().returncode, 0)
            time.sleep(1.1)                                           # backup names are per second
        self.assertEqual(len(list(self.t.glob("offgrid-comms.update-backup-*"))), 2)
        self.assertTrue(mine.exists())

    def test_refuses_local_changes(self):
        self.push()
        (self.repo / "app.py").write_text("print('mine')\n")
        r = self.run_sh()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("local changes", r.stdout)
        self.assertEqual((self.app / "app.py").read_text(), "print('v1')\n")

    def test_offline_sh(self):
        git("remote", "set-url", "origin", str(self.t / "gone.git"), cwd=self.repo)
        r = self.run_sh("--check")
        self.assertEqual(r.returncode, 2)
        self.assertIn("can't reach", r.stdout)
        # Dec 30, the tablet away from home: the update itself installs what's checked out
        (self.repo / "app.py").write_text("print('field')\n")
        git("commit", "-qam", "made in the field", cwd=self.repo)
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("installing this checkout as it is", r.stdout)
        self.assertEqual((self.app / "app.py").read_text(), "print('field')\n")

    def test_to_a_tag_and_back(self):
        git("tag", "-a", "v1.0", "-m", "first", cwd=self.work)
        git("push", "-q", "origin", "v1.0", cwd=self.work)
        self.push()
        (self.work / "new_thing.py").write_text("x = 1\n")
        git("add", "-A", cwd=self.work)
        git("commit", "-qm", "new thing", cwd=self.work)
        git("push", "-q", "origin", "HEAD:main", cwd=self.work)
        self.assertEqual(self.run_sh().returncode, 0)
        self.assertTrue((self.app / "new_thing.py").exists())
        r = self.run_sh("--versions")
        self.assertIn("v1.0-2-g", r.stdout)                           # two past the tag
        r = self.run_sh("--to", "v1.0")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("leaving out 2 change(s)", r.stdout)
        self.assertEqual((self.app / "app.py").read_text(), "print('v1')\n")
        self.assertFalse((self.app / "new_thing.py").exists())      # not part of v1.0
        self.assertIn("stays at v1.0", r.stdout)
        self.assertEqual(self.run_sh("--check").returncode, 10)       # the newer ones still show
        self.assertEqual(self.run_sh().returncode, 0)                 # and a plain update comes back
        self.assertEqual((self.app / "app.py").read_text(), "print('v2')\n")
        self.assertTrue((self.app / "new_thing.py").exists())

    def test_to_refuses(self):
        r = self.run_sh("--to", "v9")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no tag or commit 'v9'", r.stdout)
        self.assertNotEqual(self.run_sh("--to").returncode, 0)
        (self.repo / "app.py").write_text("print('mine')\n")        # local changes
        git("commit", "-qam", "not pushed", cwd=self.repo)
        git("tag", "here", "HEAD~0", cwd=self.repo)
        r = self.run_sh("--to", "here")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("isn't on main", r.stdout)


if __name__ == "__main__":
    unittest.main()
