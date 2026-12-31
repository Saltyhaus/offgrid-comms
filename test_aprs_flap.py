"""A TNC link that keeps dropping (radio off, out of range) must not make
OffGrid log in and out of the APRS server every few seconds: the retries
back off and give up, the iGate keeps one login meanwhile, and it logs in
as this station -- never the TNC's own APRS call (the Anytone's AG7JC-9)."""

import unittest
from unittest import mock

import page_vhf


class Link:
    alive = True


class Station(page_vhf.VhfMixin):
    def __init__(self):
        self.cfg = {"mercury": {"mycall": "AG7JC-4"},
                    "aprs": {"igate": {"on": True, "server": "custom", "host": "192.168.50.20", "port": 14580}}}
        self.logs, self.toasts, self.timers = [], [], []
        self.aprs_link = None
        self._aprs_wanted = True
        self.anytone = mock.Mock(name="tnc", p={"aprs_call": "AG7JC-9"})
        self.anytone.name = "Anytone"

    def _log(self, m): self.logs.append(m)
    def toast(self, m): self.toasts.append(m)
    def _update_vhf(self): pass
    def _plan_quiet(self): return 1, 1, 1


class FakeIGate:
    made = []

    def __init__(self, call, host, port, log=None, code=None):
        self.call, self.host, self.port, self.alive = call, host, port, True
        FakeIGate.made.append(self)

    def stop(self):
        self.alive = False


class Flapping(unittest.TestCase):
    def setUp(self):
        FakeIGate.made = []
        self.p1 = mock.patch("aprs_is.IGate", FakeIGate)
        self.p2 = mock.patch.object(page_vhf.GLib, "timeout_add_seconds",
                                    side_effect=lambda s, fn, *a: self.st.timers.append(s))
        self.p1.start(); self.p2.start()
        self.addCleanup(self.p1.stop); self.addCleanup(self.p2.stop)
        self.st = Station()

    def _up(self, t):
        st = self.st
        st.aprs_link = Link()
        st._aprs_up_at = t
        st._igate_check()

    def _drop(self):
        st = self.st
        st.aprs_link.alive = False
        st._aprs_closed("radio off")

    def test_backs_off_gives_up_and_logs_in_once(self):
        with mock.patch("time.time", return_value=1000.0):
            for _ in range(20):                  # up for a second, down again, over and over
                if not self.st._aprs_wanted:
                    break
                self._up(999.0)
                self._drop()
        self.assertEqual(self.st.timers, list(page_vhf.VhfMixin.RETRY_S))     # 5, 15, 30 ... then stop
        self.assertFalse(self.st._aprs_wanted)
        self.assertEqual(len(FakeIGate.made), 1)                              # one login the whole time
        self.assertFalse(FakeIGate.made[0].alive)                             # gone once it gave up

    def test_a_link_that_stayed_up_starts_the_count_again(self):
        self.st._aprs_retry_n = 4
        with mock.patch("time.time", return_value=1000.0):
            self._up(500.0)                      # up for 500 s
            self._drop()
        self.assertEqual(self.st._aprs_retry_n, 0)
        self.assertEqual(self.st.timers, [5])

    def test_igate_logs_in_as_this_station(self):
        self._up(0)
        self.assertEqual(FakeIGate.made[0].call, "AG7JC-4")
        self.assertEqual(self.st.aprs_call(), "AG7JC-9")                      # the radio keeps its own
        self.st.cfg["aprs"]["call"] = "AG7JC-14"
        self.assertEqual(self.st.igate_call(), "AG7JC-14")

    def test_turning_aprs_off_logs_out(self):
        self._up(0)
        self.st._aprs_wanted = False
        self._drop()
        self.assertFalse(FakeIGate.made[0].alive)


if __name__ == "__main__":
    unittest.main()
