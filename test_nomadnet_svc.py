"""The NomadNet propagation node runs when you choose (Dec 13: it ran as a login service on the MSI
whether OffGrid was open or not, costing battery)."""
import subprocess
import unittest

import nomadnet_svc as nn


class FakeSystemd:
    def __init__(self, installed=True, active=False, enabled=True):
        self.installed, self.active, self.enabled = installed, active, enabled
        self.calls = []

    def __call__(self, argv, **kw):
        assert argv[:2] == ["systemctl", "--user"], argv
        verb = argv[2]
        self.calls.append(verb)
        if verb == "show":
            if not self.installed:
                return subprocess.CompletedProcess(argv, 0, "LoadState=not-found\nActiveState=inactive\n"
                                                            "UnitFileState=\n", "")
            return subprocess.CompletedProcess(argv, 0, f"LoadState=loaded\nActiveState="
                                                        f"{'active' if self.active else 'inactive'}\n"
                                                        f"UnitFileState={'enabled' if self.enabled else 'disabled'}\n", "")
        if verb == "start":
            self.active = True
        elif verb == "stop":
            self.active = False
        elif verb == "enable":
            self.enabled = True
        elif verb == "disable":
            self.enabled = False
        return subprocess.CompletedProcess(argv, 0, "", "")


class Modes(unittest.TestCase):
    def test_leaves_it_as_found_until_you_choose(self):
        sd = FakeSystemd(enabled=True, active=True)
        self.assertEqual(nn.mode({}, run=sd), "login")            # the MSI today: keeps running as before
        self.assertEqual(nn.on_app_start({}, run=sd), "")
        self.assertEqual(nn.on_app_quit({}, run=sd), "")
        self.assertTrue(sd.active)
        self.assertEqual(nn.mode({}, run=FakeSystemd(enabled=False)), "button")

    def test_with_offgrid(self):
        sd = FakeSystemd(enabled=True)
        cfg = {}
        ok, msg = nn.set_mode(cfg, "offgrid", run=sd)
        self.assertTrue(ok)
        self.assertFalse(sd.enabled)                               # no longer starts at login
        self.assertEqual(cfg["nomadnet"]["start"], "offgrid")
        self.assertIn("started", nn.on_app_start(cfg, run=sd))
        self.assertTrue(sd.active)
        self.assertIn("stopped", nn.on_app_quit(cfg, run=sd))
        self.assertFalse(sd.active)
        self.assertEqual(nn.on_app_start(cfg, rnsd_ok=False, run=sd), "")   # no rnsd: don't start its own RNS

    def test_button_only(self):
        sd = FakeSystemd(enabled=True)
        cfg = {}
        nn.set_mode(cfg, "button", run=sd)
        self.assertEqual(nn.on_app_start(cfg, run=sd), "")
        self.assertFalse(sd.active)
        nn.start(run=sd)
        self.assertIn("stopped", nn.on_app_quit(cfg, run=sd))     # pressed Start: goes with OffGrid

    def test_with_the_computer_is_gone(self):
        """Dec 20: nothing starts with the computer -- 'login' isn't a choice any more."""
        sd = FakeSystemd(enabled=False)
        self.assertFalse(nn.set_mode({}, "login", run=sd)[0])
        self.assertFalse(sd.enabled)
        self.assertEqual(nn.IDS, ["button", "offgrid"])

    def test_not_installed(self):
        sd = FakeSystemd(installed=False)
        self.assertFalse(nn.state(run=sd)["installed"])
        self.assertEqual(nn.on_app_start({"nomadnet": {"start": "offgrid"}}, run=sd), "")
        self.assertEqual(set(sd.calls), {"show"})                  # looked, never started

    def test_bad_choice(self):
        self.assertFalse(nn.set_mode({}, "sometimes", run=FakeSystemd())[0])


if __name__ == "__main__":
    unittest.main()
