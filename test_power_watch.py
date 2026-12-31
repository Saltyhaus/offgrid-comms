"""Set drive's power check (Dec 28), from AG7JC-3's TX-500MP readings."""
import unittest

import power_watch as pw

# 20 m, AX-1 on top of the radio, tone at -15 dBFS
ON_TOP_20 = [9.5, 6.5, 7.5, 8.0, 3.0, 7.0, 6.0, 3.0, 7.5, 9.0, 8.0, 9.0, 9.0, 5.5, 9.5, 8.0, 8.0, 7.5]
# 40 m, AX-1 on top with a counterpoise
ON_TOP_40 = [5.5, 3.0, 7.5, 7.0, 3.5, 7.0, 1.5, 5.0, 0.5, 2.5, 5.0, 3.0, 1.5, 5.0, 6.5]
# 20 m, tone at -21 dBFS: the same reading every time
STEADY_20 = [4.0] * 18


def judge(readings, settle=True):
    s = pw.Steadiness()
    s.reset(0.0)
    t = pw.SETTLE_S if settle else 0.0
    for w in readings:
        s.add(t, w)
        t += 0.3
    return s


class Verdicts(unittest.TestCase):
    def test_dec28(self):
        self.assertEqual(judge(ON_TOP_20).verdict(), "unsteady")
        self.assertEqual(judge(ON_TOP_40).verdict(), "unsteady")
        self.assertEqual(judge(STEADY_20).verdict(), "steady")

    def test_one_step_either_side_is_steady(self):
        self.assertEqual(judge([8.5, 9.0, 8.5, 8.0, 8.5, 9.0, 8.5, 8.5, 9.0]).verdict(), "steady")

    def test_not_enough_yet_or_nothing_out(self):
        self.assertIsNone(judge([4.0] * 5).verdict())
        self.assertIsNone(judge([0.0] * 20).verdict())

    def test_settle_and_reset(self):
        s = pw.Steadiness()
        s.reset(10.0)
        s.add(10.2, 0.0)                    # keying up: doesn't count
        self.assertIsNone(s.stats())
        for i in range(10):
            s.add(11.0 + i * 0.3, 4.0)
        self.assertEqual(s.stats()["avg"], 4.0)
        s.reset(20.0)                       # a new level starts over
        self.assertIsNone(s.stats())


if __name__ == "__main__":
    unittest.main()


class InTheWindow(unittest.TestCase):
    def test_rows_and_log(self):
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw
        Adw.init()
        import tune_gtk

        class Stack:
            mercury_running, rigctld_radio, pat_running, mail_paused = True, "TX-500mp", False, False

        class W:
            win = None
            stack = Stack()
            _emcon = 1
            _merc_st = {}
            cfg = {"mercury": {"base_port": 8300}, "radios": {"TX-500mp": {"lab599": "mp"}}}
            logs = []

            def _log(self, s):
                self.logs.append(s)

            def toast(self, s):
                pass
        w = W()
        win = tune_gtk.SetDriveWindow(w, "TX-500mp")
        self.addCleanup(win.win.destroy)
        self.assertIsNotNone(win.r_stats)
        win.watching = True
        win.tuner.level = -15
        t = pw.SETTLE_S
        for watts in ON_TOP_20:
            win._sample(t, watts, 0, 11.3)
            t += 0.3
        self.assertIn(pw.UNSTEADY, win.r_stats.get_subtitle())
        self.assertIn("11.3 V", win.r_live.get_subtitle())
        win._watch_stop()
        self.assertTrue(any("tone -15 dBFS -- unsteady" in s for s in w.logs))

    def test_not_an_mp_no_rows(self):
        import tune_gtk
        from gi.repository import Adw
        Adw.init()

        class Stack:
            mercury_running, rigctld_radio, pat_running, mail_paused = True, "FT-991A", False, False

        class W:
            win = None
            stack = Stack()
            _emcon = 1
            _merc_st = {}
            cfg = {"mercury": {"base_port": 8300}, "radios": {"FT-991A": {}}}

            def _log(self, s):
                pass
        win = tune_gtk.SetDriveWindow(W(), "FT-991A")
        self.addCleanup(win.win.destroy)
        self.assertIsNone(win.r_stats)


class Rekey(unittest.TestCase):
    def test_gap_while_rekeying_is_not_unsteady(self):
        """Dec 28 20:52: -9 dBFS re-keyed read 0-8.5 W "unsteady" -- the zeros were the re-key gap."""
        import tune_gtk
        from gi.repository import Adw
        Adw.init()

        class Stack:
            mercury_running, rigctld_radio, pat_running, mail_paused = True, "TX-500mp", False, False

        class W:
            win = None
            stack = Stack()
            _emcon = 1
            _merc_st = {}
            cfg = {"mercury": {"base_port": 8300}, "radios": {"TX-500mp": {"lab599": "mp"}}}

            def _log(self, s):
                pass
        win = tune_gtk.SetDriveWindow(W(), "TX-500mp")
        self.addCleanup(win.win.destroy)
        win.watching = True
        t = 0.0
        for _ in range(5):                       # the gap: unkeyed, 0 W
            win._sample(t, 0.0, None, 12.0, keyed=False)
            t += 0.3
        for _ in range(20):                      # the tone again
            win._sample(t, 8.5, 0, 11.4, keyed=True)
            t += 0.3
        self.assertEqual(win.watch.verdict(), "steady")
        self.assertEqual(win.watch.stats()["min"], 8.5)
