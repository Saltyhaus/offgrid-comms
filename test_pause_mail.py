"""Pause mail: lend Mercury to another program (HF Contact, Pat) by
stopping only the connector, then bring mail back by hand or after a
while with nothing using Mercury."""

import json
import os
import socket
import sys
import tempfile
import time
import unittest

from process_manager import ManagedProcess, OffGridStack, tcp_clients

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]

HEADER = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def table(rows):
    f = tempfile.NamedTemporaryFile("w", suffix=".tcp", delete=False)
    f.write(HEADER + "".join(rows))
    f.close()
    return f.name


def row(local_port, remote_port, state):
    return (f"   0: 0100007F:{local_port:04X} 0100007F:{remote_port:04X} {state} "
            "00000000:00000000 00:00000000 00000000  1000        0 1 1 0 20 4 30 10 -1\n")


class TcpClients(unittest.TestCase):
    def test_counts_established_on_the_server_side_only(self):
        t = table([row(8300, 0, "0A"),            # LISTEN
                   row(8300, 44250, "01"),        # Mercury's end of a client link
                   row(44250, 8300, "01"),        # the client's own end
                   row(8301, 37362, "01"),        # data port, not counted
                   row(8300, 50000, "06")])       # TIME_WAIT
        try:
            self.assertEqual(tcp_clients(8300, (t,)), 1)
            self.assertEqual(tcp_clients(8301, (t,)), 1)
            self.assertEqual(tcp_clients(9999, (t,)), 0)
        finally:
            os.unlink(t)

    def test_missing_or_odd_tables(self):
        t = table(["garbage\n", "   1: nonsense\n"])
        try:
            self.assertEqual(tcp_clients(8300, ("/nonexistent/tcp", t)), 0)
        finally:
            os.unlink(t)

    @unittest.skipUnless(os.path.exists("/proc/net/tcp"), "Linux only")
    def test_real_socket(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        try:
            self.assertEqual(tcp_clients(port), 0)
            c = socket.create_connection(("127.0.0.1", port))
            a, _ = srv.accept()
            self.assertEqual(tcp_clients(port), 1)
            c.close()
            a.close()
        finally:
            srv.close()


class PauseMail(unittest.TestCase):
    def setUp(self):
        self.stack = OffGridStack({"mercury": {"base_port": 8300}})
        self.started = 0
        self.clients = 0

        def start_connector():
            self.started += 1
            self.stack.connector = ManagedProcess("connector", SLEEP)
            return self.stack.connector.start()
        self.stack._start_connector = start_connector
        self.stack.mercury_clients = lambda: self.clients
        self.stack.mercury = ManagedProcess("mercury", SLEEP)
        self.stack.mercury.start()
        start_connector()

    def tearDown(self):
        for p in (self.stack.mercury, self.stack.connector):
            if p:
                p.stop()

    def test_pause_stops_only_the_connector(self):
        ok, _ = self.stack.pause_mail()
        self.assertTrue(ok)
        self.assertTrue(self.stack.mail_paused)
        self.assertFalse(self.stack.connector_running)
        self.assertTrue(self.stack.mercury_running)

    def test_resume_by_hand(self):
        self.stack.pause_mail()
        ok, msg = self.stack.resume_mail()
        self.assertTrue(ok, msg)
        self.assertFalse(self.stack.mail_paused)
        self.assertTrue(self.stack.connector_running)
        self.assertEqual(self.started, 2)

    def test_resume_refused_while_another_program_has_mercury(self):
        self.stack.pause_mail()
        self.clients = 1
        ok, msg = self.stack.resume_mail()
        self.assertFalse(ok)
        self.assertIn("another program is using Mercury", msg)
        self.assertTrue(self.stack.mail_paused)
        self.assertFalse(self.stack.connector_running)

    def test_pause_needs_mercury(self):
        self.stack.mercury.stop()
        ok, msg = self.stack.pause_mail()
        self.assertFalse(ok)
        self.assertFalse(self.stack.mail_paused)

    def test_auto_resume_counts_from_last_use(self):
        self.stack.pause_mail()
        t0 = self.stack._paused_last_use
        self.assertFalse(self.stack.mail_resume_due(600, t0 + 300))
        self.clients = 1                                   # HF Contact calls at +300
        self.assertFalse(self.stack.mail_resume_due(600, t0 + 300))
        self.clients = 0
        self.assertFalse(self.stack.mail_resume_due(600, t0 + 800))   # only 500 s since
        self.assertTrue(self.stack.mail_resume_due(600, t0 + 901))   # +1: float rounding of big monotonic times

    def test_auto_resume_off_or_not_paused(self):
        self.assertFalse(self.stack.mail_resume_due(600, 1e12))       # not paused
        self.stack.pause_mail()
        self.assertFalse(self.stack.mail_resume_due(0, 1e12))         # 0 = by hand only
        self.assertFalse(self.stack.mail_resume_due(None, 1e12))

    def test_stopping_mercury_clears_pause(self):
        self.stack.pause_mail()
        self.stack.stop_mercury()
        self.assertFalse(self.stack.mail_paused)


class PatSwitch(unittest.TestCase):
    """Pat on: mail paused, Pat runs on this Mercury; Pat off: mail back."""

    def setUp(self):
        self.stack = OffGridStack({"mercury": {"base_port": 8300}})
        self.clients = 0
        self.stack.mercury_clients = lambda: self.clients

        def start_connector():
            self.stack.connector = ManagedProcess("connector", SLEEP)
            return self.stack.connector.start()
        self.stack._start_connector = start_connector
        self.cmds = []
        self.stack.pat_cmd = lambda listen=None, config=None: (self.cmds.append(listen), SLEEP)[1]
        self.stack.pat_config = lambda: None
        self.stack.mercury = ManagedProcess("mercury", SLEEP)
        self.stack.mercury.start()
        start_connector()

    def tearDown(self):
        for p in (self.stack.mercury, self.stack.connector, self.stack.pat):
            if p:
                p.stop()

    def test_on_and_off(self):
        ok, msg = self.stack.start_pat()
        self.assertTrue(ok, msg)
        self.assertTrue(self.stack.pat_running)
        self.assertTrue(self.stack.mail_paused)
        self.assertFalse(self.stack.connector_running)
        self.assertTrue(self.stack.mercury_running)
        ok, msg = self.stack.stop_pat()
        self.assertTrue(ok, msg)
        self.assertFalse(self.stack.pat_running)
        self.assertFalse(self.stack.mail_paused)
        self.assertTrue(self.stack.connector_running)

    def test_never_auto_resumes_while_pat_is_on(self):
        self.stack.start_pat()
        self.assertFalse(self.stack.mail_resume_due(600, time.monotonic() + 10 ** 6))

    def test_telnet_only_without_mercury(self):
        self.stack.connector.stop()
        self.stack.mercury.stop()
        ok, msg = self.stack.start_pat()
        self.assertTrue(ok, msg)
        self.assertIn("Telnet only", msg)
        self.assertTrue(self.stack.pat_running)
        self.assertFalse(self.stack.pat_has_hf)
        self.assertFalse(self.stack.mail_paused)          # nothing to pause
        ok, msg = self.stack.stop_pat()                   # no Mercury: nothing to resume
        self.assertFalse(self.stack.pat_running)

    def test_listen_only_with_mercury_and_restart_to_change(self):
        self.stack.cfg["pat"] = {"listen": True}
        self.stack.start_pat()
        self.assertEqual(self.cmds, [True])
        self.assertTrue(self.stack.pat_listening)
        self.assertTrue(self.stack.pat_has_hf)
        self.assertFalse(self.stack.pat_needs_restart())
        self.stack.stop_mercury(keep_pat=True)            # HF OFF: Pat stays for Telnet
        self.assertTrue(self.stack.pat_running)
        self.assertTrue(self.stack.pat_needs_restart())   # still listening, no Mercury
        ok, msg = self.stack.restart_pat()
        self.assertTrue(ok, msg)
        self.assertEqual(self.cmds, [True, False])
        self.assertFalse(self.stack.pat_needs_restart())

    def test_listen_off_never_needs_restart(self):
        self.stack.start_pat()
        self.stack.stop_mercury(keep_pat=True)
        self.assertFalse(self.stack.pat_needs_restart())

    def test_another_program_has_mercury(self):
        self.clients = 1
        ok, msg = self.stack.start_pat()
        self.assertFalse(ok)
        self.assertIn("another program", msg)
        self.assertIsNone(self.stack.pat)

    def test_hf_off_stops_pat(self):
        self.stack.start_pat()
        self.stack.stop_mercury()
        self.assertFalse(self.stack.pat_running)
        self.assertFalse(self.stack.mail_paused)


class Telnet(unittest.TestCase):
    def test_outgoing_8772_counts(self):
        t = table([row(40001, 8772, "01"), row(8772, 40002, "01"), row(40003, 8772, "06")])
        try:
            from process_manager import tcp_clients as tc
            self.assertEqual(tc(8772, (t,), side=2), 1)     # our end is the client
            self.assertEqual(tc(8772, (t,)), 1)             # server side, the old meaning
        finally:
            os.unlink(t)


class PatCommand(unittest.TestCase):
    def test_command_and_page(self):
        st = OffGridStack({"mercury": {"base_port": 8300}, "pat": {"binary": "pat", "addr": "127.0.0.1:8081"}})
        cmd = st.pat_cmd()
        self.assertEqual(cmd[1:], ["http", "--addr", "127.0.0.1:8081"])
        self.assertEqual(st.pat_url(), "http://127.0.0.1:8081")
        st.cfg["pat"]["listen"] = True
        self.assertEqual(st.pat_cmd()[1:], ["--listen", "varahf", "http", "--addr", "127.0.0.1:8081"])
        self.assertEqual(st.pat_cmd(listen=False)[1:], ["http", "--addr", "127.0.0.1:8081"])
        st.cfg["pat"]["addr"] = "0.0.0.0:8090"
        self.assertEqual(st.pat_url(), "http://127.0.0.1:8090")
        self.assertEqual(OffGridStack({"mercury": {}}).pat_url(), "http://127.0.0.1:8081")


class PatConfig(unittest.TestCase):
    """OffGrid's Pat gets a copy of Pat's config with only varahf on Mercury."""

    def test_only_varahf_reaches_mercury(self):
        d = tempfile.mkdtemp()
        src, dst = os.path.join(d, "config.json"), os.path.join(d, "out", "pat-config.json")
        with open(src, "w") as f:
            json.dump({"mycall": "AG7JC-3", "secure_login_password": "pw",
                       "varahf": {"addr": "localhost:8300", "rig": "KX3"},
                       "varafm": {"addr": "localhost:8300"},
                       "ardop": {"addr": "localhost:8515"},
                       "oldstyle": {"host": "localhost", "cmdPort": 8300, "dataPort": 8301},
                       "gpsd": {"addr": "localhost:2947"}}, f)
        st = OffGridStack({"mercury": {"base_port": 8300}})
        out = st.pat_config(src, dst)
        got = json.load(open(out))
        self.assertEqual(got["varahf"]["addr"], "localhost:8300")
        self.assertEqual(got["varafm"]["addr"], "localhost:1")
        self.assertEqual((got["oldstyle"]["cmdPort"], got["oldstyle"]["dataPort"]), (1, 2))
        self.assertEqual(got["ardop"]["addr"], "localhost:8515")
        self.assertEqual(got["secure_login_password"], "pw")
        self.assertEqual(oct(os.stat(out).st_mode & 0o777), "0o600")
        self.assertIsNone(st.pat_config(os.path.join(d, "missing.json"), dst))
        cmd = st.pat_cmd(config=out)
        self.assertEqual(cmd[1:3], ["--config", str(out)])


if __name__ == "__main__":
    unittest.main()
