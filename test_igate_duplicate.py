"""Two logins with one callsign (the app and a test, or two computers set
the same): the server keeps the newest and drops the other. OffGrid must
back off instead of logging in again every 5 s for ever."""

import socket
import threading
import time
import unittest
from unittest import mock

import aprs_is

SCALE = 40                      # 1 real second = 40 OffGrid seconds


class FakeAprsc:
    """Keeps one login per callsign, like aprsc: a new one drops the old."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen()
        self.port = self.srv.getsockname()[1]
        self.by_call, self.kicks, self.logins = {}, 0, 0
        self.lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _a = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def _client(self, c):
        c.sendall(b"# aprsc test\r\n")
        try:
            line = c.recv(4096).decode()
        except OSError:
            return
        call = line.split()[1]
        with self.lock:
            self.logins += 1
            old = self.by_call.get(call)
            if old:
                self.kicks += 1
                try:
                    old.shutdown(socket.SHUT_RDWR)
                    old.close()
                except OSError:
                    pass
            self.by_call[call] = c
        c.sendall(f"# logresp {call} verified\r\n".encode())


class Duplicate(unittest.TestCase):
    def test_two_logins_one_call_calm_down(self):
        srv = FakeAprsc()
        real_time = time.time
        t0 = real_time()
        fast = lambda: t0 + (real_time() - t0) * SCALE                     # noqa: E731
        with mock.patch.object(aprs_is.IGate, "_sleep", lambda self, n: time.sleep(n / SCALE)), \
                mock.patch("aprs_is.time.time", fast):
            a = aprs_is.IGate("AG7JC-6", "127.0.0.1", srv.port, log=lambda m: None, code="1")
            time.sleep(0.2)
            b = aprs_is.IGate("AG7JC-6", "127.0.0.1", srv.port, log=lambda m: None, code="1")
            time.sleep(15 * 60 / SCALE)                                     # 15 minutes
            a.stop(), b.stop()
        # every 5 s for 15 min would be ~180 logins; backing off it's a handful
        self.assertLess(srv.logins, 25, srv.logins)
        self.assertIn("logged in elsewhere", a.state + b.state)


if __name__ == "__main__":
    unittest.main()
