"""offgrid-programs: the Programs page from a terminal (Dec 30)."""
import subprocess
import unittest
from unittest import mock

import programs
import programs_cli


def rows(**states):
    base = [
        {"id": "connector", "name": "mercury-connector", "install": "connector", "needed": True, "here": False,
         "detail": ""},
        {"id": "mercury", "name": "Mercury", "install": "mercury", "needed": True, "here": False, "detail": ""},
        {"id": "pat", "name": "Pat", "install": "app:pat", "needed": True, "here": True, "detail": "v1.0.1",
         "state": states.get("pat", "current"), "pin": "1.0.1", "have": "1.0.1"},
        {"id": "js8call", "name": "JS8Call", "install": "app:js8call", "needed": False, "here": False,
         "detail": "", "state": "missing", "pin": "3.0.3"},
    ]
    return base


class Cli(unittest.TestCase):
    def go(self, argv, rws=None):
        ran, said = [], []
        with mock.patch("programs.check_all", return_value=rws or rows()), \
             mock.patch("deps.installed", return_value=True):
            rc = programs_cli.main(argv, cfg={"mercury": {}}, run=lambda a: ran.append(a) or 0,
                                   out=said.append)
        return rc, ran, "\n".join(said)

    def test_missing_skips_mercury_and_unused(self):
        rc, ran, said = self.go(["install", "--missing"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(ran), 1)
        self.assertIn("install-connector.sh", " ".join(ran[0]))       # not Mercury, not JS8Call (turned off)

    def test_current_is_left_alone_older_updates(self):
        rc, ran, said = self.go(["install", "pat"])
        self.assertEqual(ran, [])
        self.assertIn("already OffGrid's version", said)
        rc, ran, said = self.go(["install", "pat"], rows(pat="older"))
        self.assertIn("install-app.sh", " ".join(ran[-1]))

    def test_pkexec_becomes_sudo_in_a_terminal(self):
        with mock.patch("programs.check_all", return_value=rows()), \
             mock.patch("deps.installed", return_value=False):
            a = programs_cli._argvs("apt:hamlib", {"mercury": {}})
        self.assertTrue(all(x[0] != "pkexec" for x in a))
        self.assertIn(["sudo", "apt-get", "install", "-y", "libhamlib-utils"], a)

    def test_from_a_file_and_unknown(self):
        rc, ran, said = self.go(["install", "js8call", "--file", "/media/u/JS8Call-v3.0.3-x86_64.AppImage"])
        self.assertIn("/media/u/JS8Call-v3.0.3-x86_64.AppImage", ran[-1])
        rc, ran, said = self.go(["install", "vara"])
        self.assertEqual(rc, 2)
        self.assertIn("unknown program", said)

    def test_stops_on_a_failure(self):
        said = []
        with mock.patch("programs.check_all", return_value=rows()), \
             mock.patch("deps.installed", return_value=False):
            rc = programs_cli.main(["install", "connector"], cfg={"mercury": {}}, run=lambda a: 100,
                                   out=said.append)
        self.assertEqual(rc, 100)
        self.assertIn("!! stopped (code 100)", "\n".join(said))


class AptState(unittest.TestCase):
    def run_with(self, policy, newer=True):
        def run(a, **k):
            if a[0] == "apt-cache":
                return subprocess.CompletedProcess(a, 0, stdout=policy)
            return subprocess.CompletedProcess(a, 0 if newer else 1)
        return run

    def test_states(self):
        st = programs.apt_state("libhamlib-utils",
                                run=self.run_with("  Installed: 4.6.5-5build1\n  Candidate: 4.6.5-5build1\n"))
        self.assertEqual(st, ("current", "4.6.5-5build1", "4.6.5-5build1"))
        st = programs.apt_state("libhamlib-utils",
                                run=self.run_with("  Installed: 4.6.5-5build1\n  Candidate: 4.7.0-1\n"))
        self.assertEqual(st[0], "older")
        st = programs.apt_state("libhamlib-utils", run=self.run_with("  Installed: (none)\n  Candidate: 4.6.5-5\n"))
        self.assertEqual(st, ("missing", None, "4.6.5-5"))


if __name__ == "__main__":
    unittest.main()
