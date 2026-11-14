"""Pause mail: lend Mercury to another program (HF Contact, Pat) by
stopping only the connector, then bring mail back by hand or after a
while with nothing using Mercury."""

import os
import socket
import sys
import tempfile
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
        self.assertTrue(self.stack.mail_resume_due(600, t0 + 900))

    def test_auto_resume_off_or_not_paused(self):
        self.assertFalse(self.stack.mail_resume_due(600, 1e12))       # not paused
        self.stack.pause_mail()
        self.assertFalse(self.stack.mail_resume_due(0, 1e12))         # 0 = by hand only
        self.assertFalse(self.stack.mail_resume_due(None, 1e12))

    def test_stopping_mercury_clears_pause(self):
        self.stack.pause_mail()
        self.stack.stop_mercury()
        self.assertFalse(self.stack.mail_paused)


if __name__ == "__main__":
    unittest.main()
