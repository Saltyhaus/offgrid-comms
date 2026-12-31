"""Dec 20: what of the mesh starts when OffGrid opens -- one switch each; nothing with the computer."""
import unittest

import mesh_start
from test_nomadnet_svc import FakeSystemd


class Wants(unittest.TestCase):
    def test_defaults_as_before(self):
        sd = FakeSystemd(enabled=False)
        self.assertTrue(mesh_start.wants({}, "rnsd"))               # rnsd always came up with OffGrid
        self.assertFalse(mesh_start.wants({}, "meshchatx"))
        self.assertFalse(mesh_start.wants({}, "nomadnet", run=sd))

    def test_riders_bring_rnsd(self):
        sd = FakeSystemd(enabled=False)
        cfg = {"mesh": {"start": {"rnsd": False, "meshchatx": True}}}
        self.assertTrue(mesh_start.rnsd_on_open(cfg, run=sd))
        cfg["mesh"]["start"]["meshchatx"] = False
        self.assertFalse(mesh_start.rnsd_on_open(cfg, run=sd))
        cfg["nomadnet"] = {"start": "offgrid"}
        self.assertTrue(mesh_start.rnsd_on_open(cfg, run=sd))

    def test_set(self):
        cfg, sd = {}, FakeSystemd(enabled=True)
        self.assertTrue(mesh_start.set_wants(cfg, "meshchatx", True)[0])
        self.assertTrue(cfg["mesh"]["start"]["meshchatx"])
        self.assertTrue(mesh_start.set_wants(cfg, "nomadnet", True, run=sd)[0])
        self.assertEqual(cfg["nomadnet"]["start"], "offgrid")
        self.assertFalse(sd.enabled)                                # the unit: never enabled


class Migrate(unittest.TestCase):
    def test_login_moves_to_open(self):
        sd = FakeSystemd(enabled=True, active=True)                 # the MSI: enabled at login
        cfg = {"nomadnet": {"start": "login"}}
        line = mesh_start.migrate(cfg, run=sd)
        self.assertIn("no longer starts with the computer", line)
        self.assertEqual(cfg["nomadnet"]["start"], "offgrid")
        self.assertFalse(sd.enabled)
        self.assertTrue(sd.active)                                  # not stopped now -- just not at boot

    def test_enabled_by_hand(self):
        sd = FakeSystemd(enabled=True)
        cfg = {"nomadnet": {"start": "button"}}
        mesh_start.migrate(cfg, run=sd)
        self.assertFalse(sd.enabled)

    def test_nothing_to_do(self):
        sd = FakeSystemd(enabled=False)
        self.assertEqual(mesh_start.migrate({"nomadnet": {"start": "button"}}, run=sd), "")
        self.assertEqual(mesh_start.migrate({}, run=FakeSystemd(installed=False)), "")
