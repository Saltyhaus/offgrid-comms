"""Dec 17: MeshChatX's startup chatter (every APRS <-> MESH switch) kept out of OffGrid's log."""
import unittest

import process_manager as pm

START = """INFO:meshchatx.src.backend.rns_startup_recovery:Installed RNS panic/exit containment (os._exit disabled for RNS)
Reticulum Identity <293da69af1cf9b0792bab36b5108baff> has been loaded from file /x/identity.
MESHCHAT_MEMORY: total_mb=15284.0 available_mb=5487.9 percent_used=64.1 action=ok emergency=false
Failed to load plugin from /x/plugins/installed/com.meshchatx.mcx-bugs: unknown manager permission: 'bugReport.status'
INFO:meshchatx.landlock:Landlock filesystem sandbox enabled (auto-detected on Linux, ABI 8)
HTTPS enabled with certificate at /x/ssl/cert.pem
Starting web server on https://127.0.0.1:8000
Startup stage: starting
======== Running on https://127.0.0.1:8000 ========
(Press CTRL+C to quit)
Setting up Identity Context for 293da69af1cf9b0792bab36b5108baff...
Aggressively cleaning up RNS state for identity 293da69af1cf9b0792bab36b5108baff
INTEGRITY WARNING for 293d: Last integrity snapshot: 2026-12-18 06:51:59 (Identity: 293d), Previously reported: File missing
INFO:meshchatx.database:DB open health check ok: messages=207 total_bytes=1044560
INFO:meshchatx.rns:[2026-12-17 22:55:35] [Error]    Voicemail: eSpeak not found
Identity Context for 293da69af1cf9b0792bab36b5108baff core is now running.
Deferred setup for Identity Context 293da69af1cf9b0792bab36b5108baff...
INTEGRITY WARNING (deferred) for 293d: Last integrity snapshot: 2026-12-18 06:51:59 (Identity: 293d), Previously reported: File missing
Network stack ready
Received signal 15: flushing databases before shutdown...
"""


class Quiet(unittest.TestCase):
    def run_lines(self, q, text):
        q.started()
        return [x for x in (q(line + "\n") for line in text.splitlines()) if x]

    def test_first_start_then_a_restart(self):
        q = pm.QuietStartup("meshchatx")
        first = [x.strip() for x in self.run_lines(q, START)]
        self.assertEqual(len(first), 4)
        self.assertTrue(first[0].startswith("Failed to load plugin"))
        self.assertTrue(first[1].startswith("INTEGRITY WARNING for"))
        self.assertIn("eSpeak not found", first[2])
        self.assertEqual(first[3], "[offgrid-comms] meshchatx ready")
        again = START.replace("06:51:59", "06:56:01").replace("22:55:35", "22:56:03")
        self.assertEqual([x.strip() for x in self.run_lines(q, again)], ["[offgrid-comms] meshchatx ready"])

    def test_a_traceback_is_kept_whole(self):
        q = pm.QuietStartup("meshchatx")
        got = self.run_lines(q, "Startup stage: rns\nTraceback (most recent call last):\n  File x\nINFO: y\nOSError: z")
        self.assertEqual(len(got), 4)

    def test_wired_to_meshchatx_only(self):
        self.assertIsNone(pm.ManagedProcess("rnsd", ["true"]).quiet)
