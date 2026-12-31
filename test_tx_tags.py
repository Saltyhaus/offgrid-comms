"""The screen's TX follows Mercury's PTT while it runs; MIXED has its own look; the DATA check waits for rigctld (Dec 21)."""

import unittest
from unittest import mock

import rig_display_gtk


def win(mercury=True, light="gray"):
    w = mock.Mock()
    w.stack.mercury_running = mercury
    w.stack.modem73_running = False
    w.lights = {"tx": mock.Mock(_color=light)}
    return w


class Tx(unittest.TestCase):
    def rd(self, w, polled):
        rd = mock.Mock()
        rd.w = w
        rd._polled_ptt = polled
        return rd

    def test_mercury_running_uses_its_ptt_only(self):
        t = rig_display_gtk.RigDisplay.transmitting
        self.assertFalse(t(self.rd(win(True, "gray"), polled=True)))     # the poll lags: not TX
        self.assertTrue(t(self.rd(win(True, "red"), polled=False)))

    def test_hf_off_uses_the_radio(self):
        t = rig_display_gtk.RigDisplay.transmitting
        self.assertTrue(t(self.rd(win(False, "gray"), polled=True)))     # a hand mic
        self.assertFalse(t(self.rd(win(False, "gray"), polled=False)))

    def test_mixed_look(self):
        self.assertIn("mixed", rig_display_gtk.LOOKS)


class WaitRigctld(unittest.TestCase):
    def test_waits_until_open(self):
        import gtk_app
        w = mock.Mock()
        w.cfg = {"radios": {"TX-500": {"rigctld_port": 4536}}}
        answers = iter([False, False, True])
        with mock.patch("systems_page.port_open", lambda p: next(answers)), mock.patch("time.sleep") as sl:
            gtk_app.OffGridWindow._wait_rigctld(w, "TX-500")
        self.assertEqual(sl.call_count, 2)

    def test_no_port_no_wait(self):
        import gtk_app
        w = mock.Mock()
        w.cfg = {"radios": {}}
        with mock.patch("systems_page.port_open") as po:
            gtk_app.OffGridWindow._wait_rigctld(w, "KX3")
        po.assert_not_called()


if __name__ == "__main__":
    unittest.main()
