"""The "Using Mercury" light: who holds Mercury, and is it OffGrid's own."""

import os
import socket
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mercury_holder as mh  # noqa: E402

HEADER = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def row(local, remote, state, inode):
    return (f"   0: 0100007F:{local:04X} 0100007F:{remote:04X} {state} "
            f"00000000:00000000 00:00000000 00000000  1000        0 {inode} 1 0 20 4 30 10 -1\n")


def fake_proc(rows, procs):
    """procs: {pid: (comm, args, inodes, cgroup unit or '')}"""
    root = tempfile.mkdtemp()
    os.makedirs(os.path.join(root, "net"))
    with open(os.path.join(root, "net", "tcp"), "w") as f:
        f.write(HEADER + "".join(rows))
    for pid, (comm, args, inodes, unit) in procs.items():
        d = os.path.join(root, str(pid))
        os.makedirs(os.path.join(d, "fd"))
        open(os.path.join(d, "comm"), "w").write(comm + "\n")
        open(os.path.join(d, "cmdline"), "wb").write(b"\0".join(a.encode() for a in args) + b"\0")
        open(os.path.join(d, "cgroup"), "w").write(f"0::/user.slice/user-1000.slice/user@1000.service/{unit}\n"
                                                   if unit.startswith("app-") else
                                                   (f"0::/system.slice/system-pat.slice/{unit}\n" if unit else ""))
        for n, ino in enumerate(inodes):
            os.symlink(f"socket:[{ino}]", os.path.join(d, "fd", str(n + 3)))
    return root


class Holders(unittest.TestCase):
    def test_finds_and_names_them(self):
        root = fake_proc(
            [row(8300, 0, "0A", 100), row(8300, 50000, "01", 101),
             row(50000, 8300, "01", 102),                 # OffGrid's connector
             row(50001, 8300, "01", 103),                 # a pat@ service
             row(50002, 8301, "01", 104)],                # data port: ignored
            {10: ("mercury-connect", ["/home/x/mercury-connector/mercury-connector", "-x"], [102],
                  "app-gnome-offgrid-123.scope"),
             20: ("pat", ["/usr/bin/pat", "http"], [103, 104], "pat@ham.service"),
             30: ("mercury", ["mercury"], [100, 101], "")})
        self.assertEqual(mh.holders(8300, root),
                         [(10, "mercury-connector", ""), (20, "Pat", "pat@ham.service")])
        self.assertEqual(mh.holders(9999, root), [])

    def test_no_proc(self):
        self.assertEqual(mh.holders(8300, "/nonexistent"), [])


class Assess(unittest.TestCase):
    CONN = (10, "mercury-connector", "")
    PATSVC = (20, "Pat", "pat@ham.service")
    HFC = (30, "HF Contact", "")

    def test_mercury_off(self):
        self.assertEqual(mh.assess(False, [], {}, False, False)[0], "gray")

    def test_ours_is_green(self):
        c, t, f = mh.assess(True, [self.CONN], {10: "mercury-connector"}, False, True)
        self.assertEqual((c, t, f), ("green", "mercury-connector", []))
        c, t, _ = mh.assess(True, [(40, "Pat", "")], {40: "Pat"}, True, False)
        self.assertEqual((c, t), ("green", "Pat"))

    def test_the_hamshack_case_is_red_with_the_fix(self):
        c, t, f = mh.assess(True, [self.PATSVC], {11: "mercury-connector"}, False, True)
        self.assertEqual(c, "red")
        self.assertIn("Pat (pid 20, pat@ham.service) has Mercury, not OffGrid", t)
        self.assertIn("sudo systemctl disable --now pat@ham.service", t)
        self.assertEqual(f, [self.PATSVC])

    def test_lent_out_with_pause_mail_is_orange(self):
        c, t, _ = mh.assess(True, [self.HFC], {}, True, False)
        self.assertEqual(c, "orange")
        self.assertIn("lent to HF Contact (pid 30)", t)

    def test_connector_not_connected_after_grace(self):
        self.assertEqual(mh.assess(True, [], {10: "mercury-connector"}, False, True, 10)[0], "gray")
        c, t, _ = mh.assess(True, [], {10: "mercury-connector"}, False, True, 60)
        self.assertEqual((c, t), ("red", "mercury-connector isn't connected to Mercury"))

    def test_free(self):
        self.assertEqual(mh.assess(True, [], {}, True, False)[1], "free (mail paused)")
        self.assertEqual(mh.assess(True, [], {}, False, False)[1], "free")


@unittest.skipUnless(os.path.exists("/proc/net/tcp"), "Linux only")
class RealSockets(unittest.TestCase):
    def test_a_real_client_is_found_with_its_pid(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(2)
        port = srv.getsockname()[1]
        code = ("import socket,sys,time;s=socket.create_connection(('127.0.0.1',int(sys.argv[1])));"
                "print('up',flush=True);time.sleep(30)")
        p = subprocess.Popen([sys.executable, "-c", code, str(port)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(p.stdout.readline().strip(), "up")
            a, _ = srv.accept()
            hs = mh.holders(port)
            self.assertEqual([h[0] for h in hs], [p.pid])
            self.assertEqual(mh.assess(True, hs, {p.pid: "mercury-connector"}, False, True)[0], "green")
            self.assertEqual(mh.assess(True, hs, {}, False, True)[0], "red")
            a.close()
        finally:
            p.kill()
            p.wait()
            srv.close()


class SystemsLight(unittest.TestCase):
    """SystemsPage._refresh_holder with a stand-in window: the toast comes
    once per foreign program, not every 5 seconds."""

    def setUp(self):
        try:
            import systems_page
        except Exception as e:                            # no GTK here
            self.skipTest(f"systems_page needs GTK: {e}")
        self.sp = systems_page

        class Light:
            def set_color(s, c):
                s.c = c

        class Row:
            def set_subtitle(s, t):
                s.t = t

        class Proc:
            def __init__(s, pid):
                s.pid = pid

        class Stack:
            mercury_running, mail_paused, connector_running = True, False, True
            connector, pat = Proc(10), None

        class Win:
            cfg = {"mercury": {"base_port": 8300}}
            stack = Stack()
            toasts, logs = [], []

            def toast(s, m):
                s.toasts.append(m)

            def _log(s, m):
                s.logs.append(m)
        self.win = Win()
        self.page = systems_page.SystemsPage.__new__(systems_page.SystemsPage)
        self.page.w = self.win
        self.page.status = {"holder": (Row(), Light())}
        self.page._holder_checked = -100
        self.page._holder = ("gray", "…", [])
        self.page._alone_since = None
        self.page._warned_foreign = set()
        self.found = [(20, "Pat", "pat@ham.service")]
        self._orig = mh.holders
        mh.holders = lambda port, proc="/proc": list(self.found)

    def tearDown(self):
        mh.holders = self._orig

    def test_red_toast_once(self):
        self.page._refresh_holder(now=0)
        self.page._refresh_holder(now=10)
        row, light = self.page.status["holder"]
        self.assertEqual(light.c, "red")
        self.assertIn("pat@ham.service", row.t)
        self.assertEqual(len(self.win.toasts), 1)
        self.assertIn("Pat (pid 20, pat@ham.service) has Mercury", self.win.toasts[0])

    def test_scans_at_most_every_5_seconds(self):
        self.page._refresh_holder(now=0)
        self.found = [(10, "mercury-connector", "")]
        self.page._refresh_holder(now=2)                  # too soon: still the old answer
        self.assertEqual(self.page.status["holder"][1].c, "red")
        self.page._refresh_holder(now=6)
        self.assertEqual(self.page.status["holder"][1].c, "green")

    def test_connector_alone_turns_red_after_grace(self):
        self.found = []
        self.page._refresh_holder(now=0)
        self.assertEqual(self.page.status["holder"][1].c, "gray")
        self.page._refresh_holder(now=50)
        self.assertEqual(self.page.status["holder"][1].c, "red")
        self.assertEqual(self.win.toasts, [])             # red, but no program to name: no toast


if __name__ == "__main__":
    unittest.main()
