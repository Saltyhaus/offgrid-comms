"""Example callsigns in hints and placeholders: this station's own call, so a new station reads
"e.g. K1ABC-4" with its own call in it. N0CALL before the station has one."""

import re

_SSID = re.compile(r"-\d{1,2}$")
NONE = "N0CALL"


def base(cfg=None, *more):
    """The station's callsign without its SSID: mycall, else home's call, else any of `more`
    (e.g. what's typed in the setup window), else N0CALL. cfg: the whole config or its "mercury"."""
    cfg = cfg or {}
    mc = cfg.get("mercury", cfg) if isinstance(cfg, dict) else {}
    for c in (mc.get("mycall"), (mc.get("peers") or [""])[0], cfg.get("callsign") if isinstance(cfg, dict) else "",
              *more):
        c = (c or "").strip().upper()
        if c:
            return _SSID.sub("", c)
    return NONE


def ex(cfg=None, ssid=2, *more):
    """'K1ABC-2': an example station callsign built on this station's own."""
    return f"{base(cfg, *more)}-{ssid}"
