"""rig_link: one connection per rigctld, reused, opened again if rigctld went away."""
import socket
import threading
import unittest

import rig_link


class FakeRigctld:
    """Answers +f / +\\set_freq like rigctld's extended protocol; counts connections."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.connections = 0
        self.freq = 14105000
        self.clients = []
        self._stop = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self._stop:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            self.connections += 1
            self.clients.append(c)
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        f = c.makefile("rwb")
        try:
            for raw in f:
                line = raw.decode().strip()
                if line == "+f":
                    f.write(f"get_freq:\nFrequency: {self.freq}\nRPRT 0\n".encode())
                elif line.startswith("+\\set_freq "):
                    self.freq = int(line.split()[1])
                    f.write(f"set_freq: {self.freq}\nRPRT 0\n".encode())
                else:
                    f.write(b"RPRT -11\n")
                f.flush()
        except OSError:
            pass

    def drop_clients(self):
        for c in self.clients:
            try:
                c.shutdown(socket.SHUT_RDWR)
                c.close()
            except OSError:
                pass
        self.clients = []

    def stop(self):
        self._stop = True
        self.drop_clients()
        try:
            self.srv.shutdown(socket.SHUT_RDWR)     # wakes accept(); close alone may not stop listening
        except OSError:
            pass
        self.srv.close()


class RigLinkTest(unittest.TestCase):
    def setUp(self):
        self.rig = FakeRigctld()
        self.addCleanup(self.rig.stop)
        self.addCleanup(rig_link.close_all)

    def test_many_polls_one_connection(self):
        for _ in range(25):
            self.assertEqual(rig_link.get_freq(self.rig.port), 14105000)
        self.assertEqual(self.rig.connections, 1)

    def test_dial_steps_share_it(self):
        for hz in (7105000, 7104000, 7103000, 7100000):
            self.assertEqual(rig_link.set_freq(self.rig.port, hz), (True, "ok"))
        self.assertEqual(rig_link.get_freq(self.rig.port), 7100000)
        self.assertEqual(self.rig.connections, 1)

    def test_several_commands_one_ask(self):
        text = rig_link.ask(self.rig.port, ["+f", "+f", "+x"])
        self.assertEqual(text.count("RPRT"), 3)
        self.assertIn("RPRT -11", text)

    def test_opens_again_after_rigctld_drops_it(self):
        self.assertEqual(rig_link.get_freq(self.rig.port), 14105000)
        self.rig.drop_clients()                     # rigctld restarted / radio replugged
        self.assertEqual(rig_link.get_freq(self.rig.port), 14105000)
        self.assertEqual(self.rig.connections, 2)

    def test_nobody_there(self):
        port = self.rig.port
        self.rig.stop()
        rig_link.close_all()
        self.assertEqual(rig_link.ask(port, ["+f"], timeout=0.5), "")
        ok, msg = rig_link.set_freq(port, 7100000, timeout=0.5)
        self.assertFalse(ok)
        self.assertIn("didn't answer", msg)

    def test_threads_dont_interleave(self):
        out = []

        def work():
            for _ in range(10):
                out.append(rig_link.get_freq(self.rig.port))
        ts = [threading.Thread(target=work) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(out, [14105000] * 40)
        self.assertEqual(self.rig.connections, 1)

    def test_rig_display_goes_through_it(self):
        try:
            import rig_display_gtk as rd
        except (ImportError, ValueError) as e:
            self.skipTest(f"GTK not available: {e}")
        for _ in range(5):
            self.assertIn("Frequency: 14105000", rd.ask_rigctld(self.rig.port, ["+f"]))
        self.assertEqual(self.rig.connections, 1)


if __name__ == "__main__":
    unittest.main()
