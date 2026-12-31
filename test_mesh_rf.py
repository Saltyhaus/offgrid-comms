"""VHF on MESH (Dec 16): MeshChatX settings for a 1200-baud channel, one announce at EMCON 1
only, and at EMCON 2 nothing goes out by itself (held, then put back as it was)."""
import io
import json
import unittest
import urllib.error

import mesh_rf
import meshchatx_api
from meshchatx_api import ApiError

TABLET = {"limited_bandwidth_enabled": False, "auto_send_failed_messages_to_propagation_node": True,
          "lxmf_preferred_propagation_node_destination_hash": "9621749f0811467d0d95a8702be2193e",
          "auto_announce_enabled": True}
RNPATH_T = """<fe5800fa7fad4b7546165cf2e859d844> is 1 hop  away via <3fd0d5bd910b492b7609f0bba73c5be4> on KISSInterface[Anytone KISS] expires 2026-12-23 13:23:30
<e18fb2d872835a3ee9c31657ab05f981> is 0 hops away via <e18fb2d872835a3ee9c31657ab05f981> on LocalInterface[rns/offgrid] expires 2026-12-23 13:34:08
"""


class Advice(unittest.TestCase):
    def test_the_tablet_on_dec_16(self):
        paths = mesh_rf.known_paths(run=lambda *a, **k: type("R", (), {"stdout": RNPATH_T})())
        self.assertIn("fe5800fa7fad4b7546165cf2e859d844", paths)
        tips = mesh_rf.advice(TABLET, paths)
        self.assertEqual([t[0] for t in tips], ["limited", "propagation"])
        self.assertEqual(tips[1][2], {"auto_send_failed_messages_to_propagation_node": False})

    def test_reachable_node_is_fine(self):
        tips = mesh_rf.advice(dict(TABLET, limited_bandwidth_enabled=True),
                              {"9621749f0811467d0d95a8702be2193e"})
        self.assertEqual(tips, [])

    def test_unknown_paths_skip_the_node_check(self):
        self.assertEqual([t[0] for t in mesh_rf.advice(TABLET, None)], ["limited"])

    def test_no_node_no_worry(self):
        msi = dict(TABLET, limited_bandwidth_enabled=True, lxmf_preferred_propagation_node_destination_hash=None)
        self.assertEqual(mesh_rf.advice(msi, set()), [])

    def test_want_hold(self):
        self.assertFalse(mesh_rf.want_hold(1, "mesh"))
        self.assertTrue(mesh_rf.want_hold(2, "mesh"))
        self.assertFalse(mesh_rf.want_hold(2, "aprs"))


class FakeApi:
    def __init__(self, conf, up=True):
        self.conf, self.up, self.patches = dict(conf), up, []

    def config(self):
        if not self.up:
            raise ApiError("down")
        return dict(self.conf)

    def set_config(self, **kv):
        if not self.up:
            raise ApiError("down")
        self.patches.append(kv)
        self.conf.update(kv)
        return dict(self.conf)


class FakeNomad:
    def __init__(self, active):
        self.active, self.calls = active, []

    def state(self):
        return {"installed": True, "active": self.active}

    def stop(self):
        self.calls.append("stop")
        self.active = False
        return True, "stopped"

    def start(self):
        self.calls.append("start")
        self.active = True
        return True, "started"


class Hold(unittest.TestCase):
    def test_hold_then_release_puts_back_exactly(self):
        api, nn, cfg = FakeApi(TABLET), FakeNomad(True), {}
        self.assertEqual(mesh_rf.hold(api, cfg, nn), ["the NomadNet node", "MeshChatX's automatic announces"])
        self.assertFalse(api.conf["auto_announce_enabled"])
        self.assertEqual(mesh_rf.hold(api, cfg, nn), [])                 # again: nothing more
        self.assertEqual(mesh_rf.release(api, cfg, nn), ["the NomadNet node", "MeshChatX's automatic announces"])
        self.assertTrue(api.conf["auto_announce_enabled"])
        self.assertTrue(nn.active)
        self.assertNotIn(mesh_rf.HOLD_KEY, cfg)

    def test_what_was_off_stays_off(self):
        api, nn, cfg = FakeApi(dict(TABLET, auto_announce_enabled=False)), FakeNomad(False), {}
        self.assertEqual(mesh_rf.hold(api, cfg, nn), [])
        self.assertEqual(mesh_rf.release(api, cfg, nn), [])
        self.assertEqual(api.patches, [])
        self.assertEqual(nn.calls, [])
        self.assertNotIn(mesh_rf.HOLD_KEY, cfg)

    def test_meshchatx_down_then_up(self):
        api, nn, cfg = FakeApi(TABLET, up=False), FakeNomad(False), {}
        mesh_rf.hold(api, cfg, nn)
        self.assertNotIn("auto_announce_enabled", cfg[mesh_rf.HOLD_KEY])   # not known yet
        api.up = True
        self.assertEqual(mesh_rf.hold(api, cfg, nn), ["MeshChatX's automatic announces"])

    def test_release_while_down_keeps_it_remembered(self):
        api, nn, cfg = FakeApi(TABLET), FakeNomad(False), {}
        mesh_rf.hold(api, cfg, nn)
        api.up = False
        mesh_rf.release(api, cfg, nn)
        self.assertTrue(cfg[mesh_rf.HOLD_KEY]["auto_announce_enabled"])
        api.up = True
        mesh_rf.release(api, cfg, nn)
        self.assertNotIn(mesh_rf.HOLD_KEY, cfg)
        self.assertTrue(api.conf["auto_announce_enabled"])


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Opener:
    def __init__(self, status=200):
        self.reqs, self.status = [], status

    def open(self, req, timeout=None):
        self.reqs.append((req.get_method(), req.full_url, dict(req.header_items()), req.data))
        if self.status != 200:
            raise urllib.error.HTTPError(req.full_url, self.status, "x", {}, None)
        if req.full_url.endswith("/auth/csrf"):
            return Resp(json.dumps({"csrf_token": "tok"}).encode())
        if req.full_url.endswith("/config"):
            return Resp(json.dumps({"config": {"auto_announce_enabled": True}}).encode())
        return Resp(b'{"message": "announcing"}')


class ApiTest(unittest.TestCase):
    MC = {"host": "0.0.0.0", "port": 8000}

    def test_announce_gets_csrf_first(self):
        o = Opener()
        meshchatx_api.Api(self.MC, opener=o).announce()
        self.assertEqual([(m, u.split("/api/v1")[1]) for m, u, _h, _d in o.reqs],
                         [("GET", "/auth/csrf"), ("POST", "/announce")])
        self.assertTrue(o.reqs[0][1].startswith("https://127.0.0.1:8000"))
        self.assertEqual({k.lower(): v for k, v in o.reqs[1][2].items()}["x-csrf-token"], "tok")

    def test_set_config_patches_json(self):
        o = Opener()
        meshchatx_api.Api(self.MC, opener=o).set_config(limited_bandwidth_enabled=True)
        m, _u, _h, d = o.reqs[-1]
        self.assertEqual((m, json.loads(d)), ("PATCH", {"limited_bandwidth_enabled": True}))

    def test_login_wanted(self):
        with self.assertRaises(ApiError) as cm:
            meshchatx_api.Api(self.MC, opener=Opener(401)).config()
        self.assertIn("login", str(cm.exception))




class Login(unittest.TestCase):
    """Dec 16: his MeshChatX has a login; every call came back 401 until OffGrid logged in."""

    class Srv:
        def __init__(self, password="pw"):
            self.password, self.authed, self.csrf, self.reqs = password, False, "c1", []

        def open(self, req, timeout=None):
            path = req.full_url.split("/api/v1")[1]
            self.reqs.append((req.get_method(), path))
            if path == "/auth/csrf":
                return Resp(json.dumps({"csrf_token": self.csrf}).encode())
            hdr = {k.lower(): v for k, v in req.header_items()}
            if req.get_method() != "GET" and hdr.get("x-csrf-token") != self.csrf:
                raise urllib.error.HTTPError(req.full_url, 403, "csrf", {}, None)
            if path == "/auth/login":
                if json.loads(req.data).get("password") != self.password:
                    raise urllib.error.HTTPError(req.full_url, 401, "bad", {}, None)
                self.authed, self.csrf = True, "c2"            # a login rotates the CSRF token
                return Resp(b'{"message": "Login successful"}')
            if not self.authed:
                raise urllib.error.HTTPError(req.full_url, 401, "auth", {}, None)
            return Resp(b'{"config": {}}' if path == "/config" else b"{}")

    MC = {"host": "127.0.0.1", "port": 8000}

    def test_logs_in_once_then_carries_on(self):
        s = self.Srv()
        api = meshchatx_api.Api(self.MC, opener=s, password="pw")
        api.announce()
        api.set_config(limited_bandwidth_enabled=True)
        self.assertEqual(s.reqs, [("GET", "/auth/csrf"), ("POST", "/announce"), ("POST", "/auth/login"),
                                  ("GET", "/auth/csrf"), ("POST", "/announce"), ("PATCH", "/config")])

    def test_no_password_asks(self):
        with self.assertRaises(meshchatx_api.NeedLogin) as cm:
            meshchatx_api.Api(self.MC, opener=self.Srv()).config()
        self.assertFalse(cm.exception.wrong)

    def test_wrong_password(self):
        with self.assertRaises(meshchatx_api.NeedLogin) as cm:
            meshchatx_api.Api(self.MC, opener=self.Srv(), password="nope").config()
        self.assertTrue(cm.exception.wrong)

    def test_password_file_is_private(self):
        import os
        import tempfile
        from pathlib import Path
        p = Path(tempfile.mkdtemp()) / "meshchatx.env"
        meshchatx_api.save_password("s3cret=x", p)
        self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o600")
        self.assertEqual(meshchatx_api.saved_password(p), "s3cret=x")

    def test_hold_does_nomadnet_before_asking(self):
        class LoginApi(FakeApi):
            def config(self):
                raise meshchatx_api.NeedLogin("login")
        cfg, nn = {}, FakeNomad(True)
        with self.assertRaises(meshchatx_api.NeedLogin):
            mesh_rf.hold(LoginApi(TABLET), cfg, nn)
        self.assertEqual(cfg[mesh_rf.HOLD_KEY], {"nomadnet": True})      # saved; announces held once it can log in
        self.assertFalse(nn.active)


if __name__ == "__main__":
    unittest.main()
