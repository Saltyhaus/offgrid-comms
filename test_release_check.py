"""tools/release-check.py: private things in a release tree are caught; placeholders aren't."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "tools" / "release-check.py"


class ReleaseCheck(unittest.TestCase):
    def run_on(self, files, private=""):
        t = Path(tempfile.mkdtemp())
        tree = t / "tree"
        for name, text in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        priv = t / "private.txt"
        priv.write_text(private)
        env = dict(os.environ, OGC_RELEASE_PRIVATE=str(priv))
        return subprocess.run([sys.executable, str(TOOL), str(tree)], capture_output=True, text=True, env=env)

    def test_clean(self):
        r = self.run_on({"a.py": 'X = "sam@example.org"  # 192.168.50.10\n'})
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_catches(self):
        # the samples are put together here, so this file itself passes the check
        mail, lan, home = "someone" + "@gmail.com", "10.0." + "0.7", "/ho" + "me/alice"
        pos, key = "32.12345," + " -117.54321", "-----BEGIN OPENSSH" + " PRIVATE KEY-----"
        r = self.run_on({"a.py": f"to = '{mail}'\nhost = '{lan}'\npath = '{home}/x'\n",
                         "b.md": f"at {pos}\n{key}\n",
                         "c.txt": "repeater 461.775 and Ann's place\n"},
                        private="461\\.775\n\\bAnn\\b\n")
        self.assertEqual(r.returncode, 1)
        for what in (mail, lan, home, pos, "PRIVATE", "461.775", "Ann"):
            self.assertIn(what, r.stdout)

    def test_excluded_file_present(self):
        excl = [l for l in (HERE / "tools" / "public-exclude.txt").read_text().splitlines()
                if l.strip() and not l.startswith("#")]
        r = self.run_on({excl[0]: "x\n"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("excluded file is there", r.stdout)


if __name__ == "__main__":
    unittest.main()
