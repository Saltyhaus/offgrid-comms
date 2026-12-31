"""RTS/DTR held off for the TX-500: opening its serial port must not key PTT through a Digirig."""
import unittest
from unittest import mock

import radio_check
import radio_devices as rd

TX500 = {"hamlib_model": 2050, "device": "/dev/serial/by-id/usb-Silicon_Labs_CP2102N-if00-port0", "baud": 9600,
         "rigctld_port": 4536, "rigctld_extra_args": []}
FT991 = {"hamlib_model": 1035, "device": "/dev/ttyUSB0", "baud": 38400, "rigctld_port": 4532,
         "rigctld_extra_args": ["-C", "stop_bits=1,serial_handshake=Hardware"]}


class SerialArgs(unittest.TestCase):
    def test_tx500_lines_off(self):
        self.assertEqual(rd.serial_args(TX500), ["-C", "rts_state=OFF,dtr_state=OFF"])
        self.assertEqual(TX500["rigctld_extra_args"], [])                    # the saved config isn't changed

    def test_others_untouched(self):
        self.assertEqual(rd.serial_args(FT991), ["-C", "stop_bits=1,serial_handshake=Hardware"])
        self.assertEqual(rd.serial_args({"hamlib_model": 2045}), [])         # KX3
        self.assertEqual(rd.serial_args({}), [])

    def test_your_own_setting_wins(self):
        mine = dict(TX500, rigctld_extra_args=["-C", "rts_state=ON"])
        self.assertEqual(rd.serial_args(mine), ["-C", "rts_state=ON"])

    def test_rigctld_command(self):
        import process_manager as pm
        st = pm.OffGridStack({"radios": {"TX-500": TX500}, "mercury": {}})
        with mock.patch.object(pm, "RigctldProcess") as RP, mock.patch("os.path.exists", return_value=True):
            RP.return_value.start.return_value = True
            st.start_rigctld("TX-500")
        cmd = RP.call_args[0][1]
        self.assertIn("rts_state=OFF,dtr_state=OFF", cmd)
        self.assertEqual(cmd[cmd.index("rts_state=OFF,dtr_state=OFF") - 1], "-C")

    def test_radio_check_keeps_the_value(self):
        # it used to keep "-C" and drop what followed it
        args = radio_check._rigctl_args(FT991, rigctld_up=False)
        self.assertEqual(args[-2:], ["-C", "stop_bits=1,serial_handshake=Hardware"])
        args = radio_check._rigctl_args(TX500, rigctld_up=False)
        self.assertEqual(args[-2:], ["-C", "rts_state=OFF,dtr_state=OFF"])
        self.assertNotIn("-C", radio_check._rigctl_args(TX500, rigctld_up=True))   # through rigctld: no port opened

    def test_test_cat(self):
        seen = []
        with mock.patch("os.path.exists", return_value=True), \
                mock.patch.object(rd, "_run", side_effect=lambda cmd, timeout=0: (seen.append(cmd) or (0, "7100000\n"))):
            ok, text = rd.test_cat(TX500)
        self.assertTrue(ok)
        self.assertIn("rts_state=OFF,dtr_state=OFF", seen[0])


if __name__ == "__main__":
    unittest.main()
