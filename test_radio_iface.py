"""Radio interfaces (patch 158): the radios already set up start rigctld exactly as before, each
interface remembers its own ports, PTT methods give the right rigctld arguments, Test PTT always
lets go, and the Digirig Lite APRS TNC runs Direwolf."""
import copy
import json
import os
import socket
import stat
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

import radio_devices as rd
import radio_iface as ri

DIGI = "/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_dcf1dd-if00-port0"
LINK = "/dev/serial/by-id/usb-Lab599_LiNK500-if00"
# the three radios as config.json has them before this update
TX500 = {"hamlib_model": 2050, "device": DIGI, "baud": 9600, "rigctld_port": 4536,
         "audio_device": None, "mercury_audio": "plughw:CARD=Device_1,DEV=0", "rigctld_extra_args": [],
         "tx_audio_level": 40}
FT991 = {"hamlib_model": 1035, "device": "/dev/serial/by-id/usb-Silicon_Labs_CP2105-if00-port0", "baud": 38400,
         "rigctld_port": 4532, "audio_device": None, "mercury_audio": "plughw:CARD=CODEC,DEV=0",
         "rigctld_extra_args": ["-C", "stop_bits=1,serial_handshake=Hardware"]}
KX3 = {"hamlib_model": 2045, "device": "/dev/serial/by-id/usb-FTDI_FT230X-if00-port0", "baud": 38400,
       "rigctld_port": 4534, "audio_device": None, "mercury_audio": "plughw:CARD=Device,DEV=0",
       "rigctld_extra_args": []}
BEFORE = {"TX500": ["-C", "rts_state=OFF,dtr_state=OFF"],            # what patch 156 gave rigctld
          "FT991": ["-C", "stop_bits=1,serial_handshake=Hardware"],
          "KX3": []}


class _CardIn:
    """The Lite's card plugged in (and nothing else) for the Direwolf tests."""
    def __enter__(self):
        self._p = mock.patch.object(rd, "sound_cards", return_value=[("plughw:CARD=Device,DEV=0", "USB Audio Device")])
        self._p.start()

    def __exit__(self, *a):
        self._p.stop()


CARD_IN = _CardIn()


def none(_card):
    return ""


class KeepsYourSettings(unittest.TestCase):
    def test_same_rigctld_after_migration(self):
        for name, rc in (("TX500", TX500), ("FT991", FT991), ("KX3", KX3)):
            r = copy.deepcopy(rc)
            self.assertEqual(ri.args(r), BEFORE[name], name)          # before it's migrated (worked out on a copy)
            self.assertEqual(r, rc, name)                             # ...which leaves the profile alone
            self.assertTrue(ri.migrate(r))
            self.assertEqual(ri.args(r), BEFORE[name], name)
            self.assertFalse(ri.migrate(r), name)                     # once only
            self.assertEqual(ri.args(json.loads(json.dumps(r))), BEFORE[name], name)   # saved and read back
            for k in ("device", "baud", "mercury_audio", "rigctld_port", "tx_audio_level"):
                self.assertEqual(r.get(k), rc.get(k), f"{name} {k}")

    def test_what_they_become(self):
        tx, ft, kx = (copy.deepcopy(x) for x in (TX500, FT991, KX3))
        for r in (tx, ft, kx):
            ri.migrate(r)
        self.assertEqual((tx["interface"], tx["ptt"], tx["rts"], tx["dtr"]), ("digirig-mobile", "cat", "OFF", "OFF"))
        self.assertEqual((ft["interface"], ft["handshake"], ft["stop_bits"], ft["rigctld_extra_args"]),
                         ("own-usb", "Hardware", "1", []))
        self.assertEqual((kx["interface"], kx["ptt"]), ("kxusb", "cat"))
        self.assertEqual(ri.summary(tx), "Digirig Mobile · PTT CAT · RTS/DTR held off")
        self.assertEqual(ri.summary(ft), "Radio's own USB · PTT CAT")

    def test_older_extra_args_kept(self):
        r = {"hamlib_model": 3073, "rigctld_extra_args": ["-C", "civaddr=0x94,foo=1", "-v"]}
        ri.migrate(r)
        self.assertEqual(r["hamlib_conf"], "civaddr=0x94,foo=1")
        self.assertEqual(r["rigctld_extra_args"], ["-v"])
        self.assertEqual(ri.args(r), ["-C", "civaddr=0x94,foo=1", "-v"])
        old = {"hamlib_model": 2050, "rigctld_extra_args": ["-P", "RTS", "-p", "/dev/ttyUSB1"]}
        ri.migrate(old)
        self.assertEqual((old["ptt"], old["ptt_port"]), ("rts", "/dev/ttyUSB1"))
        self.assertEqual(ri.args(old)[:4], ["-P", "RTS", "-p", "/dev/ttyUSB1"])
        self.assertNotIn("rts_state=OFF", " ".join(ri.args(old)))   # never hold the line that keys PTT

    def test_a_shared_older_profile_still_works(self):
        # another station (older version) shares its -C values after this one migrated
        r = copy.deepcopy(FT991)
        ri.migrate(r)
        r.update(handshake="", stop_bits="", rigctld_extra_args=["-C", "stop_bits=2"])
        self.assertEqual(ri.args(r), ["-C", "stop_bits=2"])
        ri.migrate(r)
        self.assertEqual((r["stop_bits"], r["rigctld_extra_args"]), ("2", []))

    def test_config_load_migrates_and_keeps_a_copy(self):
        import config
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.json"
            p.write_text(json.dumps({"radios": {"TX-500": TX500, "FT-991A": FT991}}))
            with mock.patch.object(config, "CONFIG_DIR", Path(d)), mock.patch.object(config, "CONFIG_PATH", p):
                cfg = config.load_config()
                self.assertEqual(rd.serial_args(cfg["radios"]["TX-500"]), BEFORE["TX500"])
                self.assertEqual(rd.serial_args(cfg["radios"]["FT-991A"]), BEFORE["FT991"])
                keep = Path(d) / "config.before-interfaces.json"
                self.assertEqual(json.loads(keep.read_text())["radios"]["TX-500"], TX500)
                config.save_config(cfg)
                again = config.load_config()
                self.assertEqual(again["radios"], cfg["radios"])

    def test_share_never_carries_this_stations_wiring(self):
        import settings_share as ss
        for k in ("interface", "interfaces", "ptt", "ptt_port", "rts", "dtr"):
            self.assertIn(k, ss.LOCAL_RADIO_KEYS)


class Interfaces(unittest.TestCase):
    def test_tx500_digirig_link500_and_back(self):
        r = copy.deepcopy(TX500)
        ri.migrate(r)
        ri.switch(r, "link500")
        self.assertEqual((r["interface"], r["device"], r["mercury_audio"]), ("link500", "", None))
        self.assertEqual((r["ptt"], r["rts"], r["dtr"], r["baud"]), ("cat", "OFF", "OFF", 9600))
        r.update(device=LINK, mercury_audio="plughw:CARD=LiNK500,DEV=0")
        ri.switch(r, "digirig-mobile")
        self.assertEqual((r["device"], r["mercury_audio"]), (DIGI, TX500["mercury_audio"]))
        self.assertEqual(ri.args(r), BEFORE["TX500"])
        ri.switch(r, "link500")
        self.assertEqual((r["device"], r["mercury_audio"]), (LINK, "plughw:CARD=LiNK500,DEV=0"))
        self.assertEqual(set(r["interfaces"]), {"digirig-mobile", "link500"})
        self.assertEqual(r["tx_audio_level"], 40)                     # the radio's own settings stay

    def test_own_usb_gets_the_rigs_known_settings(self):
        r = copy.deepcopy(FT991)
        ri.migrate(r)
        ri.switch(r, "digirig-mobile")
        self.assertEqual(r["handshake"], "")                          # the 991's CP2105 setting isn't the Digirig's
        ri.switch(r, "own-usb")
        self.assertEqual(r["handshake"], "Hardware")

    def test_every_preset_is_whole(self):
        for iface, label, base, note in ri.PRESETS:
            self.assertTrue(label and note, iface)
            self.assertIn(base.get("ptt"), ri.PTT_SHORT, iface)


class PttArgs(unittest.TestCase):
    def rc(self, **kw):
        r = copy.deepcopy(TX500)
        ri.migrate(r)
        r.update(kw)
        return r

    def test_rts(self):
        self.assertEqual(ri.args(self.rc(ptt="rts")), ["-P", "RTS", "-C", "dtr_state=OFF"])
        self.assertEqual(ri.args(self.rc(ptt="rts", ptt_port=DIGI)), ["-P", "RTS", "-C", "dtr_state=OFF"])
        self.assertEqual(ri.args(self.rc(ptt="dtr", ptt_port="/dev/ttyUSB3", rts="")),
                         ["-P", "DTR", "-p", "/dev/ttyUSB3"])

    def test_cm108(self):
        self.assertEqual(ri.args(self.rc(ptt="cm108", ptt_port="auto", rts="", dtr=""),
                                 find_cm108=lambda c: "/dev/hidraw4"), ["-P", "CM108", "-p", "/dev/hidraw4"])
        # not found: never let Hamlib guess /dev/hidraw0
        self.assertEqual(ri.args(self.rc(ptt="cm108", rts="", dtr=""), find_cm108=none), ["-P", "NONE"])
        self.assertIn("PTT is off", ri.ptt_warning(self.rc(ptt="cm108"), find_cm108=none))
        self.assertEqual(ri.ptt_warning(self.rc()), "")

    def test_vox_and_extras(self):
        self.assertEqual(ri.args(self.rc(ptt="vox", rts="", dtr="", hamlib_conf="post_write_delay=10")),
                         ["-P", "NONE", "-C", "post_write_delay=10"])

    def test_every_caller_uses_it(self):
        import process_manager as pm
        import radio_check
        r = self.rc(ptt="rts")
        st = pm.OffGridStack({"radios": {"TX-500": r}, "mercury": {}})
        with mock.patch.object(pm, "RigctldProcess") as RP, mock.patch("os.path.exists", return_value=True):
            RP.return_value.start.return_value = True
            st.start_rigctld("TX-500")
        self.assertEqual(RP.call_args[0][1][-4:], ["-P", "RTS", "-C", "dtr_state=OFF"])
        self.assertEqual(radio_check._rigctl_args(r, False)[-4:], ["-P", "RTS", "-C", "dtr_state=OFF"])


class Cm108Lookup(unittest.TestCase):
    def test_finds_the_hidraw_on_the_same_usb_device(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "sys"
            usb = root / "devices/pci0/usb1/1-2"
            other = root / "devices/pci0/usb1/1-3"
            for dev in (usb, other):
                dev.mkdir(parents=True)
                (dev / "idVendor").write_text("0d8c")
            (usb / "1-2:1.0/sound/card2").mkdir(parents=True)
            (usb / "1-2:1.3/0003:0D8C:0012.0007/hidraw/hidraw5").mkdir(parents=True)
            (other / "1-3:1.0/0003:046D:C52B.0001/hidraw/hidraw0").mkdir(parents=True)
            (root / "class/sound/card2").mkdir(parents=True)
            os.symlink(usb / "1-2:1.0", root / "class/sound/card2/device")
            (root / "class/hidraw/hidraw0").mkdir(parents=True)
            os.symlink(other / "1-3:1.0/0003:046D:C52B.0001", root / "class/hidraw/hidraw0/device")
            (root / "class/hidraw/hidraw5").mkdir(parents=True)
            os.symlink(usb / "1-2:1.3/0003:0D8C:0012.0007", root / "class/hidraw/hidraw5/device")
            proc = Path(d) / "proc/asound"
            (proc / "card2").mkdir(parents=True)
            os.symlink(proc / "card2", proc / "Device_1")
            self.assertEqual(ri.cm108_for_card("plughw:CARD=Device_1,DEV=0", root, Path(d) / "proc"), "/dev/hidraw5")
            self.assertEqual(ri.cm108_for_card("hw:2,0", root, Path(d) / "proc"), "/dev/hidraw5")
            self.assertEqual(ri.cm108_for_card("plughw:CARD=Nope,DEV=0", root, Path(d) / "proc"), "")
            self.assertEqual(ri.cm108_for_card("", root), "")

    def test_rule_and_install(self):
        self.assertIn('ATTRS{idVendor}=="0d8c"', ri.RULE)
        self.assertIn('TAG+="uaccess"', ri.RULE)
        for line in ri.RULE.splitlines():          # udev skips a rule with a "# ..." after it
            self.assertTrue(line.startswith("#") or "#" not in line, line)
        seen = []

        def run(argv, **kw):
            seen.append(argv)
            return mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch("shutil.which", return_value="/usr/bin/pkexec"):
            ok, msg = ri.install(["direwolf"], run=run)
        self.assertTrue(ok)
        self.assertEqual(len(seen), 1)                               # one password box
        self.assertIn("apt-get install -y direwolf", seen[0][3])
        self.assertEqual(seen[0][-2:], [ri.RULE, ri._user()])
        self.assertIn('usermod -aG audio "$2"', seen[0][3])          # PTT keys as you, not only as root
        self.assertFalse(ri.rule_installed("/nonexistent/rule"))


class KeyTest(unittest.TestCase):
    def test_keys_and_releases(self):
        sent = []
        ok, msg = ri.key_test(4536, 2, ask=lambda port, cmds, t: (sent.append(cmds[0]), "RPRT 0\n")[1],
                              sleep=lambda s: sent.append(f"sleep {s}"))
        self.assertTrue(ok)
        self.assertEqual(sent, ["+\\set_ptt 1", "sleep 2", "+\\set_ptt 0"])

    def test_always_lets_go(self):
        sent = []

        def boom(_s):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            ri.key_test(4536, 2, ask=lambda port, cmds, t: (sent.append(cmds[0]), "RPRT 0\n")[1], sleep=boom)
        self.assertEqual(sent[-1], "+\\set_ptt 0")

    def test_refused(self):
        sent = []
        ok, msg = ri.key_test(4536, 2, ask=lambda port, cmds, t: (sent.append(cmds[0]), "RPRT -11\n")[1],
                              sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("RPRT -11", msg)
        self.assertEqual(sent.count("+\\set_ptt 0"), 2)              # unkeyed anyway, twice when unconfirmed


class DigirigLiteTnc(unittest.TestCase):
    def test_preset_and_conf(self):
        import tnc
        p = tnc.new_profile("digirig-lite")
        q = tnc.new_profile("digirig-lite")
        p["direwolf"]["card"] = "plughw:CARD=Device,DEV=0"
        self.assertEqual(q["direwolf"]["card"], "")                  # each its own copy
        with self.assertRaises(ValueError):
            tnc.check(q)
        tnc.check(p)
        conf = tnc.direwolf_conf(p, "ag7jc-7")
        self.assertIn("ADEVICE plughw:CARD=Device,DEV=0", conf)
        self.assertIn("PTT CM108\n", conf)
        self.assertIn("MYCALL AG7JC-7", conf)
        self.assertIn("KISSPORT 8001", conf)
        for never in ("PBEACON", "DIGIPEAT", "IGSERVER", "IGLOGIN"):
            self.assertNotIn(never, conf)
        p["direwolf"]["ptt"] = "vox"
        conf = tnc.direwolf_conf(p, "")
        self.assertNotIn("PTT", conf.replace("no PTT line", ""))
        self.assertIn("MYCALL N0CALL", conf)
        self.assertIn("PTT VOX", tnc.describe(p))

    def test_guess_card(self):
        import tnc
        cards = [("plughw:CARD=PCH,DEV=0", "HDA Intel PCH"), ("plughw:CARD=Device,DEV=0", "USB Audio Device")]
        self.assertEqual(tnc.guess_soundcard(cards), cards[1])
        self.assertIsNone(tnc.guess_soundcard(cards[:1]))

    def test_connect_runs_direwolf_and_disconnect_stops_it(self):
        import tnc
        with tempfile.TemporaryDirectory() as d:
            port = _free_port()
            fake = Path(d) / "direwolf"
            fake.write_text(textwrap.dedent(f"""\
                #!{sys.executable}
                import re, socket, sys, time
                conf = open(sys.argv[sys.argv.index("-c") + 1]).read()
                s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", int(re.search(r"KISSPORT (\\d+)", conf).group(1)))); s.listen(4)
                print("Ready to accept KISS TCP client application", flush=True)
                while True:
                    c, _ = s.accept(); c.close()
                """))
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            p = tnc.new_profile("digirig-lite")
            p["direwolf"]["card"] = "plughw:CARD=Device,DEV=0"
            p["tcp_port"] = port
            cfg = {"tncs": {"Digirig Lite": p}, "tnc_active": "Digirig Lite", "aprs": {"call": "AG7JC-7"}}
            with mock.patch.dict(os.environ, {"PATH": f"{d}:{os.environ['PATH']}"}), CARD_IN, \
                    mock.patch.object(tnc, "DW_DIR", Path(d)), mock.patch.object(tnc, "DW_LOG", Path(d) / "dw.log"):
                t = tnc.Tnc(cfg)
                ok, msg = t.connect(timeout=10)
                self.assertTrue(ok, msg)
                self.assertTrue(t.is_bound())
                self.assertIn("MYCALL AG7JC-7", (Path(d) / "direwolf-digirig-lite.conf").read_text())
                ok2, msg2 = t.connect(timeout=5)                     # already running: no second one
                self.assertTrue(ok2, msg2)
                t.disconnect()
                for _ in range(20):
                    if not t.is_bound():
                        break
                    time.sleep(0.1)
                self.assertFalse(t.is_bound())

    def test_ptt_not_ours_says_so(self):
        import tnc
        p = tnc.new_profile("digirig-lite")
        p["direwolf"]["card"] = "plughw:CARD=Device,DEV=0"
        p["tcp_port"] = _free_port()
        t = tnc.Tnc({"tncs": {"L": p}, "tnc_active": "L"})
        with CARD_IN, mock.patch("shutil.which", return_value="/usr/bin/direwolf"), \
                mock.patch.object(ri, "cm108_for_card", return_value="/dev/hidraw3"), \
                mock.patch.object(ri, "cm108_access", return_value=(False, "/dev/hidraw3 is root-only")), \
                mock.patch("subprocess.Popen") as P:
            ok, msg = t.connect(timeout=2)
        self.assertFalse(ok)
        self.assertIn("root-only", msg)
        P.assert_not_called()

    def test_rx_level(self):
        import tnc
        seen = []
        with mock.patch("shutil.which", return_value="/usr/bin/amixer"):
            tnc.set_rx_level("plughw:CARD=Device,DEV=0", run=lambda a, **k: seen.append(a))
        self.assertEqual(seen, [["amixer", "-q", "-c", "Device", "sset", "Mic", "40%", "cap"],
                                ["amixer", "-q", "-c", "Device", "sset", "Auto Gain Control", "off"]])

    def test_no_direwolf(self):
        import tnc
        p = tnc.new_profile("digirig-lite")
        p["direwolf"]["card"] = "plughw:CARD=Device,DEV=0"
        p["tcp_port"] = _free_port()
        t = tnc.Tnc({"tncs": {"L": p}, "tnc_active": "L"})
        with mock.patch("shutil.which", return_value=None), CARD_IN:
            ok, msg = t.connect(timeout=2)
        self.assertFalse(ok)
        self.assertIn("isn't installed", msg)
        self.assertIn("sound card", tnc.direwolf_trouble("Could not open audio device plughw:CARD=X"))


class TwoIdenticalCards(unittest.TestCase):
    """Dec 11: the TX-500's Digirig Mobile and the Digirig Lite are both "USB Audio Device". Set up picked
    the Mobile's card; then with only the Lite plugged in, the Lite took the Mobile's name (Device) and
    was taken for the TX-500's."""
    A, B = "plughw:CARD=Device,DEV=0", "plughw:CARD=Device_1,DEV=0"

    def cfg(self, saved="plughw:CARD=Device,DEV=0"):
        rc = dict(TX500, device="/dev/ttyUSB0", mercury_audio=saved)
        ri.migrate(rc)
        return {"radios": {"TX-500": rc}}

    def run_with(self, mobile, plugged, fn):
        """mobile: the ALSA name the Mobile has today (None: unplugged); plugged: the cards in."""
        serial = (lambda a: ["ttyUSB0"] if a == mobile else [])
        with mock.patch.object(ri, "cat_tty", side_effect=lambda rc: "ttyUSB0" if mobile else ""), \
                mock.patch.object(ri, "card_serial", side_effect=serial):
            return fn([(a, "USB Audio Device") for a in plugged], serial)

    def test_both_plugged_in_either_order(self):
        import tnc
        for mobile, lite in ((self.A, self.B), (self.B, self.A)):
            taken = self.run_with(mobile, [self.A, self.B], lambda cards, s: tnc.radio_cards(self.cfg(), cards, s))
            self.assertEqual(list(taken), [mobile])
            guess = self.run_with(mobile, [self.A, self.B],
                                  lambda cards, s: tnc.guess_soundcard(cards, tnc.radio_cards(self.cfg(), cards, s), s))
            self.assertEqual(guess[0], lite)

    def test_only_the_lite_plugged_in(self):
        import tnc
        # the Lite is "Device" now -- the name the TX-500 saved. It's still not the TX-500's.
        taken = self.run_with(None, [self.A], lambda cards, s: tnc.radio_cards(self.cfg(), cards, s))
        self.assertEqual(taken, {})
        p = {"direwolf": {"card": self.B, "card_name": "USB Audio Device"}}     # saved when it was Device_1
        card, why = self.run_with(None, [self.A], lambda cards, s: tnc.tnc_card(p, self.cfg(), cards, s))
        self.assertEqual((card, why), (self.A, ""))

    def test_tnc_card_never_the_mobile(self):
        import tnc
        p = {"direwolf": {"card": self.A, "card_name": "USB Audio Device"}}     # the Dec 11 mistake
        card, why = self.run_with(self.A, [self.A, self.B], lambda cards, s: tnc.tnc_card(p, self.cfg(), cards, s))
        self.assertEqual(card, self.B)                                         # the Lite, found by what it isn't
        card, why = self.run_with(self.A, [self.A], lambda cards, s: tnc.tnc_card(p, self.cfg(), cards, s))
        self.assertEqual(card, "")
        self.assertIn("TX-500", why)

    def test_mercury_follows_the_mobile(self):
        rc = self.cfg(self.A)["radios"]["TX-500"]
        for mobile in (self.A, self.B):
            dev, note = self.run_with(mobile, [self.A, self.B],
                                      lambda cards, s: ri.radio_audio(rc, rc["mercury_audio"], cards, s))
            self.assertEqual(dev, mobile)
            self.assertEqual(bool(note), mobile != self.A)
        # a Digirig Lite on an HF radio (no box): the saved card, as before
        kx = dict(KX3)
        ri.migrate(kx)
        kx["interface"] = "digirig-lite"
        dev, note = self.run_with(self.B, [self.A, self.B], lambda cards, s: ri.radio_audio(kx, self.A, cards, s))
        self.assertEqual((dev, note), (self.A, ""))
        self.assertEqual(ri.with_card("hw:Device,0", self.B), "hw:Device_1,0")

    def test_direwolf_wont_start_on_a_radios_card(self):
        import tnc
        p = tnc.new_profile("digirig-lite")
        p["direwolf"].update(card=self.A, card_name="USB Audio Device")
        t = tnc.Tnc(dict(self.cfg(self.A), tncs={"L": p}, tnc_active="L"))
        with mock.patch.object(rd, "sound_cards", return_value=[(self.A, "USB Audio Device")]), \
                mock.patch.object(ri, "cat_tty", return_value="ttyUSB0"), \
                mock.patch.object(ri, "card_serial", side_effect=lambda a: ["ttyUSB0"]), \
                mock.patch("shutil.which", return_value="/usr/bin/direwolf"), mock.patch("subprocess.Popen") as P:
            ok, msg = t.connect(timeout=2)
        self.assertFalse(ok)
        self.assertIn("TX-500", msg)
        P.assert_not_called()

    def test_card_serial_from_sysfs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "sys"
            hub = root / "devices/pci0/usb1/1-2"                      # the Digirig Mobile's own hub
            (hub / "1-2.1/1-2.1:1.0/sound/card2").mkdir(parents=True)
            (hub / "1-2.2/1-2.2:1.0/ttyUSB0").mkdir(parents=True)
            lite = root / "devices/pci0/usb1/1-3"                      # the Lite, straight into the computer
            (lite / "1-3:1.0/sound/card3").mkdir(parents=True)
            for dev, cls in ((hub, "09"), (hub / "1-2.1", "00"), (hub / "1-2.2", "00"), (lite, "00")):
                (dev / "idVendor").write_text("0d8c")
                (dev / "bDeviceClass").write_text(cls)
            (hub / "maxchild").write_text("4")
            (root / "devices/pci0/usb1/idVendor").write_text("1d6b")
            for n, dev in (("2", hub / "1-2.1/1-2.1:1.0"), ("3", lite / "1-3:1.0")):
                (root / "class/sound" / f"card{n}").mkdir(parents=True)
                os.symlink(dev, root / "class/sound" / f"card{n}" / "device")
            self.assertEqual(ri.card_serial("hw:2,0", root), ["ttyUSB0"])
            self.assertEqual(ri.card_serial("hw:3,0", root), [])        # the computer's hub doesn't count
            self.assertEqual(ri.card_serial("hw:9,0", root), [])


class CardLabels(unittest.TestCase):
    def test_identical_cards_told_apart(self):
        cards = [("plughw:CARD=PCH,DEV=0", "HDA Intel PCH"), ("plughw:CARD=Device,DEV=0", "USB Audio Device"),
                 ("plughw:CARD=Device_1,DEV=0", "USB Audio Device")]
        got = dict(ri.label_cards(cards, serial=lambda a: ["ttyUSB0"] if "Device_1" in a else []))
        self.assertEqual(got["plughw:CARD=PCH,DEV=0"], "HDA Intel PCH (PCH)")
        self.assertEqual(got["plughw:CARD=Device,DEV=0"], "USB Audio Device (Device) · no serial port")
        self.assertEqual(got["plughw:CARD=Device_1,DEV=0"], "USB Audio Device (Device_1) · with ttyUSB0")


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


if __name__ == "__main__":
    unittest.main()
