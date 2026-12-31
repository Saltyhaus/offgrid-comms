"""
MeshChatX's own web API, for the few things OffGrid asks of it: announce, and read or
change a setting. MeshChatX does the work itself, as itself -- OffGrid never touches its
identity or database (a second process doing that caused the storage-lock and ratchet
trouble earlier). Talks to 127.0.0.1 only; its certificate is self-signed.

  GET   /api/v1/auth/csrf   -> {"csrf_token"}   (a session cookie comes with it)
  GET   /api/v1/config      -> {"config": {...}}
  PATCH /api/v1/config      {key: value}        (header X-CSRF-Token)
  POST  /api/v1/announce                        (header X-CSRF-Token)
  POST  /api/v1/auth/login  {"password"}        when MeshChatX has a login (401 otherwise)
(MeshChatX 4.13, Dec 2026.)

His MeshChatX has a login password, so OffGrid logs in with it: asked once and kept in
~/.config/offgrid-comms/meshchatx.env (MESHCHATX_PASSWORD=..., readable only by him, never
in git; the station backup is locked with its passphrase). Dec 16.
"""

import http.cookiejar
import json
import os
import ssl
import urllib.error
import urllib.request
from pathlib import Path

API = "/api/v1"
SECRET = Path.home() / ".config" / "offgrid-comms" / "meshchatx.env"


class ApiError(Exception):
    pass


class NeedLogin(ApiError):
    """MeshChatX has a login and OffGrid has no password for it (or the wrong one)."""
    def __init__(self, msg, wrong=False):
        super().__init__(msg)
        self.wrong = wrong


def saved_password(path=None):
    try:
        for line in Path(path or SECRET).read_text().splitlines():
            if line.startswith("MESHCHATX_PASSWORD="):
                return line.split("=", 1)[1]
    except OSError:
        pass
    return None


def save_password(pw, path=None):
    """Write it readable only by this user (0600), replacing any old one."""
    path = Path(path or SECRET)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"MESHCHATX_PASSWORD={pw}\n")
    os.replace(tmp, path)


def base_url(mc):
    host = mc.get("host") or "127.0.0.1"
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"{mc.get('scheme', 'https')}://{host}:{int(mc['port'])}"


class Api:
    def __init__(self, mc, timeout=8.0, opener=None, password=None):
        self.base, self.timeout, self._csrf = base_url(mc), timeout, None
        self.password, self._logged_in = password, False
        if opener is None:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE          # MeshChatX's own self-signed certificate, on 127.0.0.1
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                                 urllib.request.HTTPSHandler(context=ctx))
        self.opener = opener

    def _call(self, method, path, body=None, _again=True):
        try:
            return self._raw(method, path, body)
        except NeedLogin:
            if not _again or path.startswith("/auth/"):
                raise
            self.login()
            return self._call(method, path, body, _again=False)

    def login(self):
        if not self.password:
            raise NeedLogin("MeshChatX has a login -- OffGrid needs its password")
        try:
            self._raw("POST", "/auth/login", {"password": self.password})
        except NeedLogin as e:
            raise NeedLogin("MeshChatX didn't take the saved password", wrong=True) from e
        except ApiError as e:
            if "400" in str(e):
                raise NeedLogin("MeshChatX didn't take the saved password", wrong=True) from e
            raise
        self._logged_in = True
        self._csrf = None                          # a login starts a new session with a new CSRF token

    def _raw(self, method, path, body=None):
        headers = {"Accept": "application/json"}
        data = None
        if method != "GET":
            if self._csrf is None:
                self._csrf = (self._raw("GET", "/auth/csrf") or {}).get("csrf_token") or ""
            headers["X-CSRF-Token"] = self._csrf
            headers["Content-Type"] = "application/json"
            data = json.dumps(body or {}).encode()
        req = urllib.request.Request(self.base + API + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise NeedLogin("MeshChatX has a login -- OffGrid needs its password") from e
            if e.code == 403:
                raise ApiError(f"MeshChatX refused {path} (403)") from e
            if e.code == 503:
                raise ApiError("MeshChatX is still starting") from e
            raise ApiError(f"MeshChatX said {e.code} to {path}") from e
        except (urllib.error.URLError, OSError) as e:
            raise ApiError("MeshChatX isn't answering -- is it running?") from e
        try:
            return json.loads(raw or b"{}")
        except ValueError as e:
            raise ApiError(f"MeshChatX sent something odd for {path}") from e

    def config(self):
        return self._call("GET", "/config").get("config") or {}

    def set_config(self, **kv):
        return self._call("PATCH", "/config", kv).get("config") or {}

    def announce(self):
        return self._call("POST", "/announce")
