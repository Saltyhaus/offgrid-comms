"""Mercury update: which versions connect (from the release notes' own table),
the build/install script, and the connector's Update… going forward only.
Everything in temp folders -- nothing real is built or installed."""

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import mercury_check
import mercury_update as mu

HERE = Path(__file__).resolve().parent

# the tables as Mercury's docs/RELEASE-1.9.25.md and RELEASE-1.9.26.md have them
NOTES_1925 = """
### Which versions talk to each other

Each group connects only within itself:

| Group | Versions | Connects to |
|---|---|---|
| 1 | 1.9.25 | 1.9.25 |
| 2 | 1.9.20, 1.9.21, 1.9.22, 1.9.23, 1.9.24 | one another |
| 3 | 1.9.19 | 1.9.19 |
| 4 | 1.9.18 | 1.9.18 |
| 5 | 1.9.17 and older | one another (the ARQ before the carousel) |

A 1.9.25 station logs a CALL ...
"""
NOTES_1926 = """
### Which versions talk to each other

| Group | Versions | Connects to |
|---|---|---|
| 1 | 1.9.25, 1.9.26 | one another |
| 2 | 1.9.20 to 1.9.24 | one another |
| 3 | 1.9.19 | 1.9.19 |
| 4 | 1.9.18 | 1.9.18 |
| 5 | 1.9.17 and older | one another (the ARQ before the carousel) |

1.9.24 and older are still refused, and logged, as in

## Before you upgrade
"""


class Groups(unittest.TestCase):
    def test_tables(self):
        g = mu.parse_groups(NOTES_1926)
        self.assertEqual(len(g), 5)
        self.assertEqual(mu.verdict("1.9.25", "1.9.26", g), "same")
        self.assertEqual(mu.verdict("1.9.24", "1.9.26", g), "breaks")
        self.assertEqual(mu.verdict("1.9.20", "1.9.24", g), "same")
        self.assertEqual(mu.verdict("1.9.12", "1.9.17", g), "same")
        self.assertEqual(mu.verdict("1.9.25", "1.9.27", g), "breaks")       # past the notes: OffGrid's own table
        self.assertEqual(mu.verdict("1.9.29", "1.9.30", g), "unknown")      # newer than both
        g5 = mu.parse_groups(NOTES_1925)
        self.assertEqual(mu.verdict("1.9.24", "1.9.25", g5), "breaks")
        self.assertEqual(mu.verdict("1.9.21", "1.9.23", g5), "same")
        self.assertIsNone(mu.parse_groups("# 1.9.30\nno table here"))
        self.assertIsNone(mu.parse_groups(None))

    def test_1927_notes(self):
        # the table as RELEASE-1.9.27.md has it: one station updating alone loses home
        notes = ("## Which versions talk to each other\n\nEach group connects only within itself:\n\n"
                 "| Group | Versions | Connects to |\n|---|---|---|\n| 1 | 1.9.27 | 1.9.27 |\n"
                 "| 2 | 1.9.25, 1.9.26 | one another |\n| 3 | 1.9.20 to 1.9.24 | one another |\n"
                 "| 4 | 1.9.19 | 1.9.19 |\n| 5 | 1.9.18 | 1.9.18 |\n"
                 "| 6 | 1.9.17 and older | one another (the ARQ before the carousel) |\n\n## Before you upgrade\n")
        g = mu.parse_groups(notes)
        self.assertEqual(len(g), 6)
        self.assertEqual(mu.verdict("1.9.26", "1.9.27", g), "breaks")
        self.assertEqual(mu.verdict("1.9.25", "1.9.26", g), "same")

    def test_newest_release_tag(self):
        ls = "\n".join(f"abc\trefs/tags/{t}" for t in
                       ("v1.9.4", "v1.9.25", "v1.9.25-macos15", "v1.9.26", "v1.9.9pre", "v1.9.9", "1.9.99"))
        self.assertEqual(mu.newest_tag(ls), "1.9.26")
        self.assertIsNone(mu.newest_tag(""))

    def test_learned_table_feeds_the_home_check(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(mu, "GROUPS_FILE", Path(d) / "g.json"):
            self.assertIsNone(mercury_check.compatible("1.9.29", "1.9.30"))     # not known yet
            later = NOTES_1926.replace("| 1 | 1.9.25, 1.9.26 |", "| 1 | 1.9.27 to 1.9.28 |")
            mu.remember_groups(mu.parse_groups(later))
            self.assertTrue(mercury_check.compatible("1.9.27", "1.9.28"))
            self.assertFalse(mercury_check.compatible("1.9.24", "1.9.28"))
        self.assertTrue(mercury_check.compatible("1.9.25", "1.9.26"))           # built-in table

    def test_old_binaries(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("mercury", "mercury-1.9.24", "mercury-1.9.25", "mercury-notes"):
                p = Path(d) / n
                p.write_text("#!/bin/sh\n")
                p.chmod(0o755)
            cfg = {"mercury": {"binary": str(Path(d) / "mercury")}}
            self.assertEqual([v for v, _p in mu.old_binaries(cfg)], ["1.9.25", "1.9.24"])


def sh(*a, **kw):
    return subprocess.run(list(a), capture_output=True, text=True, **kw)


def fake_mercury_repo(root, versions):
    """A git repo with a Makefile that 'builds' a mercury saying each tag's version."""
    up = Path(root) / "upstream"
    up.mkdir()
    sh("git", "init", "-q", "-b", "main", str(up))
    for v in versions:
        (up / "Makefile").write_text(textwrap.dedent(f"""\
            all:
            \tprintf '#!/bin/sh\\necho "Mercury Version {v}"\\n' > mercury && chmod +x mercury
            clean:
            \trm -f mercury
            """))
        (up / ".gitignore").write_text("mercury\n")
        sh("git", "-C", str(up), "add", "-A")
        sh("git", "-C", str(up), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", v)
        sh("git", "-C", str(up), "tag", f"v{v}")
    return up


SCRIPT = str(HERE / "tools" / "update-mercury.sh")


class Script(unittest.TestCase):
    def test_build_install_and_back(self):
        with tempfile.TemporaryDirectory() as d:
            up = fake_mercury_repo(d, ["1.9.25", "1.9.26"])
            src = Path(d) / "src" / "mercury"
            r = sh("bash", SCRIPT, "build", str(src), "v1.9.25", str(up))         # a fresh clone
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            binp = Path(d) / "bin" / "mercury"
            binp.parent.mkdir()
            sh("cp", str(src / "mercury"), str(binp))
            r = sh("bash", SCRIPT, "build", str(src), "v1.9.26", str(up))         # the existing clone moves on
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("built Mercury 1.9.26", r.stdout)
            if os.getuid() != 0:
                self.skipTest("install needs root")
            r = sh("bash", SCRIPT, "install", str(src), str(binp), "1.9.25")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("1.9.26", sh(str(binp)).stdout)
            self.assertIn("1.9.25", sh(str(binp) + "-1.9.25").stdout)               # kept
            chk = mu.check(str(binp), "1.9.26")
            self.assertEqual(sh(*chk).returncode, 0)
            self.assertNotEqual(sh(*mu.check(str(binp), "1.9.27")).returncode, 0)
            r = sh("bash", SCRIPT, "back", str(binp) + "-1.9.25", str(binp))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("1.9.25", sh(str(binp)).stdout)

    def test_wrong_version_is_not_installed(self):
        with tempfile.TemporaryDirectory() as d:
            up = fake_mercury_repo(d, ["1.9.26"])
            sh("git", "-C", str(up), "tag", "v1.9.27")                                # tag says .27, build says .26
            r = sh("bash", SCRIPT, "build", str(Path(d) / "m"), "v1.9.27", str(up))
            self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
            self.assertIn("not installing it", r.stdout)

    def test_local_changes_stop_it(self):
        with tempfile.TemporaryDirectory() as d:
            up = fake_mercury_repo(d, ["1.9.25", "1.9.26"])
            src = Path(d) / "m"
            sh("bash", SCRIPT, "build", str(src), "v1.9.25", str(up))
            (src / "Makefile").write_text("all:\n\ttrue\n")
            r = sh("bash", SCRIPT, "build", str(src), "v1.9.26", str(up))
            self.assertEqual(r.returncode, 3)
            self.assertIn("local changes", r.stdout)

    def test_plan(self):
        with tempfile.TemporaryDirectory() as home:
            up = fake_mercury_repo(home, ["1.9.25"])
            sh("git", "clone", "-q", str(up), str(Path(home) / "mercury"))
            sh("git", "-C", str(Path(home) / "mercury"), "remote", "set-url", "origin",
               "https://github.com/Rhizomatica/mercury.git")
            cfg = {"mercury": {"binary": "/usr/bin/mercury"}}
            pl = mu.plan(cfg, "1.9.25", "1.9.26", home=home)
            self.assertEqual(pl["src"], Path(home) / "mercury")
            self.assertEqual(pl["keep_as"], "/usr/bin/mercury-1.9.25")
            self.assertEqual(pl["argvs"][0][2:4], ["build", str(Path(home) / "mercury")])
            self.assertEqual(pl["argvs"][1][:3], ["pkexec", "bash", SCRIPT])
            # no clone of Rhizomatica/mercury (the connector's doesn't count): a new one in ~/src/mercury
            with tempfile.TemporaryDirectory() as h2:
                sh("git", "init", "-q", str(Path(h2) / "mercury"))
                self.assertIsNone(mu.find_source(cfg, home=h2))
                self.assertEqual(mu.plan(cfg, "1.9.25", "1.9.26", home=h2)["dest"], Path(h2) / "src" / "mercury")


class ConnectorForwardOnly(unittest.TestCase):
    """Update… on a clone built from elsewhere (Forgejo's 347208a) must not
    quietly go back to the GitHub branch -- it builds the clone as it is."""

    def test_never_goes_back(self):
        with tempfile.TemporaryDirectory() as d:
            up = Path(d) / "fork"
            sh("git", "init", "-q", "-b", "multi-peer", str(up))
            (up / "Makefile").write_text("all:\n\tprintf '#!/bin/sh\\n' > mercury-connector; chmod +x mercury-connector\n"
                                         "clean:\n\trm -f mercury-connector\n")
            (up / ".gitignore").write_text("mercury-connector\nshim/\n")
            sh("git", "-C", str(up), "add", "-A")
            sh("git", "-C", str(up), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
            dest = Path(d) / "mercury-connector"
            script = str(HERE / "tools" / "install-connector.sh")
            r = sh("bash", script, str(dest), str(up), "multi-peer")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            r = sh("bash", script, str(dest), str(up), "multi-peer")
            self.assertIn("already up to date", r.stdout)
            # a commit only this clone has (like -A from Forgejo)
            (dest / "a.txt").write_text("-A\n")
            sh("git", "-C", str(dest), "add", "a.txt")
            sh("git", "-C", str(dest), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "-A")
            head = sh("git", "-C", str(dest), "rev-parse", "HEAD").stdout
            (dest / "mercury-connector").unlink()
            r = sh("bash", script, str(dest), str(up), "multi-peer")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)        # Dec 29: built as it is
            self.assertIn("building it as it is", r.stdout)
            self.assertEqual(sh("git", "-C", str(dest), "rev-parse", "HEAD").stdout, head)
            self.assertTrue((dest / "mercury-connector").exists())
            # the source unreachable (offline): the clone here still builds
            r = sh("bash", script, str(dest), str(Path(d) / "nowhere"), "multi-peer")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("building this clone as it is", r.stdout)
            self.assertEqual(sh("git", "-C", str(dest), "rev-parse", "HEAD").stdout, head)
            # the source catching up (a new commit there, on top) still moves it forward
            sh("git", "-C", str(up), "pull", "-q", "--no-rebase", str(dest), "multi-peer")
            r = sh("bash", script, str(dest), str(up), "multi-peer")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
