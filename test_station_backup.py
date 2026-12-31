"""Back up, restore, reset, erase -- all in temporary folders."""

import base64
import json
import os
import tempfile
import unittest
from pathlib import Path

import keys
import station_backup as sb


def make_station(root):
    (root / "keys").mkdir(parents=True)
    (root / "fsp").mkdir()
    (root / "notices").mkdir()
    (root / "received").mkdir()
    (root / "config.json").write_text(json.dumps({"mercury": {"mycall": "AG7JC-3"}}))
    (root / "keys" / "station.key").write_text("PRIVATE")
    (root / "keys" / "trusted.json").write_text("{}")
    (root / "keys" / "mercury" / "peers").mkdir(parents=True)                # Mercury's encryption keys
    (root / "keys" / "mercury" / "station.key").write_bytes(b"K" * 32)
    (root / "keys" / "mercury" / "peers" / "AG7JC.pub").write_bytes(b"P" * 32)
    (root / "fsp" / "family.json").write_text("{\"name\": \"Family\"}")
    (root / "fsp_state.json").write_text("{\"level\": 2}")
    (root / "outside.json").write_text("{\"secret\": \"x\"}")
    (root / "notices" / "notices.json").write_text("[]")            # messages: not in a backup
    (root / "received" / "plan.json").write_text("{}")
    (root / "app.log").write_text("log")


class Backup(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "offgrid-comms"
        make_station(self.root)

    def test_round_trip_without_messages(self):
        rels = [r for r, _p in sb.files_to_keep(self.root)]
        self.assertIn("keys/station.key", rels)
        self.assertIn("fsp/family.json", rels)
        self.assertNotIn("notices/notices.json", rels)
        self.assertNotIn("received/plan.json", rels)
        self.assertNotIn("app.log", rels)
        b = sb.build("ag7jc-3", "correct horse", root=self.root, now=1795400000)
        self.assertEqual(b["call"], "AG7JC-3")
        self.assertNotIn("PRIVATE", json.dumps(b))                    # locked: the key isn't readable
        path = Path(tempfile.mkdtemp()) / sb.file_name(b)
        sb.write(b, path)
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        files = sb.open_backup(sb.read(path), "correct horse")
        self.assertEqual(files["keys/station.key"], b"PRIVATE")
        with self.assertRaises(keys.KeyError_):
            sb.open_backup(sb.read(path), "wrong one!")

    def test_refuses_odd_paths(self):
        inner = json.dumps({"files": {"config.json": base64.b64encode(b"{}").decode(),
                                      "../../.bashrc": base64.b64encode(b"x").decode()}}).encode()
        b = {"format": sb.FORMAT, "call": "X", "made": 1, "sealed": keys.seal(inner, "correct horse")}
        with self.assertRaises(sb.Bad):
            sb.open_backup(b, "correct horse")

    def test_restore_moves_what_was_there_aside(self):
        files = sb.open_backup(sb.build("AG7JC-3", "correct horse", root=self.root), "correct horse")
        new = Path(tempfile.mkdtemp()) / "offgrid-comms"
        new.mkdir()
        (new / "config.json").write_text("{\"mercury\": {\"mycall\": \"\"}}")
        sb.apply(sb.stage("restore", files), root=new, now=1795400000)
        self.assertEqual((new / "keys" / "station.key").read_text(), "PRIVATE")
        self.assertIn("AG7JC-3", (new / "config.json").read_text())
        aside = [p for p in new.iterdir() if p.name.startswith("before-restore-")]
        self.assertEqual(len(aside), 1)
        self.assertIn("\"\"", (aside[0] / "config.json").read_text())
        self.assertEqual(oct((new / "keys" / "station.key").stat().st_mode & 0o777), "0o600")
        enc = new / "keys" / "mercury" / "station.key"                  # private like the signing key
        self.assertEqual(enc.read_bytes(), b"K" * 32)
        self.assertEqual(oct(enc.stat().st_mode & 0o777), "0o600")
        self.assertTrue((new / "keys" / "mercury" / "peers" / "AG7JC.pub").exists())

    def test_reset_clears_everything_but_the_keys(self):
        data = Path(tempfile.mkdtemp()) / "share" / "offgrid-comms"
        (data / "aprs").mkdir(parents=True)
        (data / "signal.jsonl").write_text("x")
        prof = Path(tempfile.mkdtemp()) / "share" / "radio-profile"
        (prof / "FT-991A").mkdir(parents=True)
        (prof / "FT-991A" / "data.json").write_text("{}")
        spool = Path(tempfile.mkdtemp()) / "hf_spool" / "incoming"
        spool.mkdir(parents=True)
        (spool / "msg1").write_text("hello")
        pconf = Path(tempfile.mkdtemp()) / "config" / "radio-profile"
        pconf.mkdir(parents=True)
        (pconf / "FT-991A.ini").write_text("[rig]")
        sb.apply(sb.stage("reset"), root=self.root, data_dir=data, profile_dir=prof, spool_dirs=[str(spool)],
                 profile_conf_dir=pconf)
        self.assertFalse(pconf.exists())
        left = sorted(p.name for p in self.root.iterdir() if not p.name.startswith("before-reset-"))
        self.assertEqual(left, ["keys"])                                # who you are stays
        self.assertTrue((self.root / "keys" / "station.key").exists())
        self.assertFalse(data.exists() or prof.exists())
        self.assertTrue(spool.is_dir() and not list(spool.iterdir()))   # the folder stays, the mail goes
        aside = next(p for p in self.root.iterdir() if p.name.startswith("before-reset-"))
        for rel in ("config.json", "fsp/family.json", "notices/notices.json", "data/signal.jsonl",
                    "radio-profile/FT-991A/data.json", "radio-profile-config/FT-991A.ini", "spool/incoming/msg1"):
            self.assertTrue((aside / rel).exists(), rel)                # nothing lost, just set aside

    def test_erase_removes_everything_of_ours(self):
        data = Path(tempfile.mkdtemp()) / "share" / "offgrid-comms"
        (data / "aprs").mkdir(parents=True)
        spool = Path(tempfile.mkdtemp()) / "hf_spool" / "outgoing"
        spool.mkdir(parents=True)
        (spool / "msg").write_text("x")
        other = self.root.parent / "not-ours.txt"
        other.write_text("keep")
        prof = Path(tempfile.mkdtemp()) / "share" / "radio-profile"
        prof.mkdir(parents=True)
        pconf = Path(tempfile.mkdtemp()) / "config" / "radio-profile"
        pconf.mkdir(parents=True)
        sb.apply(sb.stage("erase"), root=self.root, data_dir=data, profile_dir=prof, spool_dirs=[str(spool)],
                 profile_conf_dir=pconf)
        self.assertFalse(prof.exists() or pconf.exists())
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertFalse(data.exists())
        self.assertFalse(spool.exists())
        self.assertEqual(other.read_text(), "keep")


class OutsideOffGrid(unittest.TestCase):
    def test_pat_reticulum_meshchatx_and_mercury_ini(self):
        home = Path(tempfile.mkdtemp())
        root = home / ".config" / "offgrid-comms"
        make_station(root)
        (root / "mercury").mkdir()
        (root / "mercury" / "mercury.ini").write_text("[audio]\ntx_gain=-6\n")
        (root / "mercury" / "runtime.sock").write_text("x")
        for rel, txt in ((".config/pat/config.json", "{\"secure_login_password\": \"pw\"}"),
                         (".config/pat/config.json.bak", "old"),
                         (".reticulum/config", "[reticulum]"), (".reticulum/interfaces/x", "i"),
                         (".reticulum/storage/transport_identity", "T" * 64),
                         (".reticulum/storage/known_destinations", "k"),
                         (".reticulum/storage/packet_hashlist.raw", "big"),
                         (".reticulum/storage/cache/a", "c"),
                         (".local/share/meshchatx/identity", "M" * 64),
                         (".local/share/meshchatx/identities/abc/config.json", "{}"),
                         (".local/share/meshchatx/identities/abc/database.db", "MESSAGES"),
                         (".local/share/meshchatx/starter_world.mbtiles", "map")):
            p = home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(txt)
        got = {r for _w, r, _p in sb.home_files(home)}
        self.assertEqual(got, {"~/.config/pat/config.json", "~/.reticulum/config", "~/.reticulum/interfaces/x",
                               "~/.reticulum/storage/transport_identity", "~/.reticulum/storage/known_destinations",
                               "~/.local/share/meshchatx/identity",
                               "~/.local/share/meshchatx/identities/abc/config.json"})
        rels = [r for r, _p in sb.files_to_keep(root)]
        self.assertIn("mercury/mercury.ini", rels)
        self.assertNotIn("mercury/runtime.sock", rels)
        files = sb.open_backup(sb.build("AG7JC-3", "correct horse", root=root, home=home), "correct horse")
        self.assertNotIn(b"MESSAGES", b"".join(files.values()))
        # restore onto another computer's home
        new_home = Path(tempfile.mkdtemp())
        (new_home / ".reticulum").mkdir()
        (new_home / ".reticulum" / "config").write_text("[new]")
        new_root = new_home / ".config" / "offgrid-comms"
        sb.apply(sb.stage("restore", files), root=new_root, home=new_home)
        self.assertEqual((new_home / ".reticulum" / "storage" / "transport_identity").read_text(), "T" * 64)
        self.assertEqual((new_home / ".local/share/meshchatx/identity").read_text(), "M" * 64)
        self.assertIn("pw", (new_home / ".config/pat/config.json").read_text())
        self.assertIn("tx_gain", (new_root / "mercury" / "mercury.ini").read_text())
        aside = next(p for p in new_root.iterdir() if p.name.startswith("before-restore-"))
        self.assertEqual((aside / "home" / ".reticulum" / "config").read_text(), "[new]")
        self.assertEqual(oct((new_home / ".config/pat/config.json").stat().st_mode & 0o777), "0o600")


    def test_mercury_ini_outside_the_working_folder(self):
        """Dec 29: Mercury read ~/.config/mercury/mercury.ini (none in OffGrid's folder); the
        backup carries it and the restore puts it where Mercury looks first."""
        home = Path(tempfile.mkdtemp())
        root = home / ".config" / "offgrid-comms"
        make_station(root)
        merc = home / ".config" / "mercury"
        merc.mkdir(parents=True)
        (merc / "mercury.ini").write_text("[audio]\ntx_gain_db=-13.0\n")
        old = os.environ.pop("XDG_CONFIG_HOME", None)
        try:
            self.assertEqual(sb.mercury_ini_elsewhere(root, home), merc / "mercury.ini")
            files = sb.open_backup(sb.build("AG7JC-3", "pw pw pw", root=root, home=home), "pw pw pw")
        finally:
            if old is not None:
                os.environ["XDG_CONFIG_HOME"] = old
        self.assertIn(b"-13.0", files["mercury/mercury.ini"])
        new_home = Path(tempfile.mkdtemp())
        new_root = new_home / ".config" / "offgrid-comms"
        sb.apply(sb.stage("restore", files), root=new_root, home=new_home)
        self.assertIn("-13.0", (new_root / "mercury" / "mercury.ini").read_text())

    def test_working_folder_ini_wins(self):
        home = Path(tempfile.mkdtemp())
        root = home / ".config" / "offgrid-comms"
        make_station(root)
        (root / "mercury").mkdir()
        (root / "mercury" / "mercury.ini").write_text("[audio]\ntx_gain_db=-6.0\n")
        (home / ".config" / "mercury").mkdir(parents=True)
        (home / ".config" / "mercury" / "mercury.ini").write_text("[audio]\ntx_gain_db=-20.0\n")
        self.assertIsNone(sb.mercury_ini_elsewhere(root, home))
        files = sb.open_backup(sb.build("AG7JC-3", "pw pw pw", root=root, home=home), "pw pw pw")
        self.assertIn(b"-6.0", files["mercury/mercury.ini"])

    def test_js8call_and_wsjtx_settings(self):
        home = Path(tempfile.mkdtemp())
        (home / ".config").mkdir()
        (home / ".config" / "JS8Call.ini").write_text("[Configuration]\nMyCall=AG7JC\n")
        (home / ".config" / "WSJT-X.ini").write_text("[Configuration]\nMyCall=AG7JC\n")
        (home / ".local" / "share" / "WSJT-X").mkdir(parents=True)
        (home / ".local" / "share" / "WSJT-X" / "wsjtx_log.adi").write_text("LOG")
        got = {r for _w, r, _p in sb.home_files(home)}
        self.assertEqual(got, {"~/.config/JS8Call.ini", "~/.config/WSJT-X.ini"})


class WaitsForExit(unittest.TestCase):
    def test_script_waits_for_offgrid_to_close(self):
        import subprocess
        import sys
        import time as t
        app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
        log = Path(tempfile.mkdtemp()) / "log"
        import backup_gtk
        script = backup_gtk.WAIT.format(pid=app.pid) + f'date +%s.%N > {log}'
        t0 = t.time()
        subprocess.run(["sh", "-c", script], check=True)
        app.wait()
        took = float(log.read_text()) - t0
        self.assertGreater(took, 1.2)                                   # it waited for the app to finish
        self.assertLess(took, 5)                                        # ...and noticed it had (even unreaped)


class RestartScript(unittest.TestCase):
    def test_helper_then_start_get_the_right_arguments(self):
        """The shell line backup_gtk uses: run the helper with its 3 arguments, then OffGrid."""
        import subprocess
        import sys
        d = Path(tempfile.mkdtemp())
        log = d / "log"
        (d / "helper.py").write_text("import sys; open(%r, 'a').write('helper ' + ' '.join(sys.argv[1:]) + '\\n')" % str(log))
        helper = [sys.executable, str(d / "helper.py"), "--apply", "/tmp/stage-x"]
        start = ["sh", "-c", f"echo started >> {log}"]
        script = '"$0" "$1" "$2" "$3"; shift 3; exec "$@"'
        subprocess.run(["sh", "-c", script, *helper, *start], check=True)
        self.assertEqual(log.read_text().splitlines(), ["helper --apply /tmp/stage-x", "started"])


if __name__ == "__main__":
    unittest.main()
