"""Dec 18: the Versions card showed the last commit's title up to its first ':' -- now a build label
that's the same on every station with the same patches."""
import os
import subprocess
import tempfile
import unittest

from station_dash_gtk import build_label


class Build(unittest.TestCase):
    def test_label(self):
        answers = {"rev-list": "208", "log": "9b72327 2026-12-18"}
        self.assertEqual(build_label("/r", run=lambda a: answers[a[0]]), "build 208 · 9b72327 · Dec 18")

    def test_no_git_no_repo(self):
        self.assertEqual(build_label("/r", run=lambda a: ""), "")
        self.assertEqual(build_label(""), "")

    def test_real_checkout(self):
        d = tempfile.mkdtemp()
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        subprocess.run(["git", "init", "-q", d], check=True)
        for i in range(3):
            subprocess.run(["git", "-C", d, "commit", "-q", "--allow-empty", "-m", f"Radios page: {i}"],
                           check=True, env=env)
        got = build_label(d)
        self.assertTrue(got.startswith("build 3 · "), got)
        self.assertNotIn("Radios page", got)
