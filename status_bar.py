"""
What the Console theme's status bar shows: a row of small icons, each with
a light, that stays quiet while everything is fine. Only a problem (red)
gets words next to its icon; any icon can be tapped for the details.

Pure logic, no GTK: the window gathers a snapshot, `model()` turns it into
what to draw. Snapshot keys (all optional):

    hf_on      HF modem running (Mercury or modem73)
    radio      the radio HF is using, e.g. "KX3"
    cat        True rigctld running / False should be but isn't / None no CAT in use
    mercury    {"running", "link": green|orange|red|gray, "text"}
    audio      {"colour", "short", "detail"}         (the TX audio check)
    vhf        {"state": aprs|mesh|off, "text"}      (None: VHF turned off in Features)
    outbox     messages waiting to send
    gps        {"present": bool, "grid": str|None} (or just the grid) -- None: unknown
    home       {"call", "colour": green|orange|gray, "detail"}
    battery    {"colour", "label"} or None (a machine with no battery)
    emcon      level number, emcon_name its name
    net        comm_plans.next_window() result or None
    tx         True while the radio is keyed
    now        datetime (aware), for the clock and the net countdown
"""

from datetime import datetime, timezone

GOOD = ("green", "teal")


def _dot(colour):
    if colour in GOOD:
        return "green"
    return colour if colour in ("orange", "red") else "gray"


def _icon(key, icon, colour, title, detail, short="", page=None, badge=None):
    colour = _dot(colour)
    return {"key": key, "icon": icon, "colour": colour, "title": title, "detail": detail,
            "words": short if colour == "red" else "", "page": page, "badge": badge}


def countdown(start, now):
    """'2:50' (h:mm) until start; '' once started."""
    s = int((start - now).total_seconds())
    if s <= 0:
        return ""
    h, m = divmod(s // 60, 60)
    return f"{h}:{m:02d}"


def clock(now):
    local = now.astimezone()
    utc = now.astimezone(timezone.utc)
    return f"{local:%H:%M} L · {utc:%H:%M} Z"


def model(s):
    now = s.get("now") or datetime.now(timezone.utc)
    hf = bool(s.get("hf_on"))
    radio = s.get("radio") or "the radio"
    link, traffic, station = [], [], []

    cat = s.get("cat")
    if not hf:
        link.append(_icon("cat", "cat", "gray", "Radio control", "HF is off.", page="radio"))
    elif cat is None:
        link.append(_icon("cat", "cat", "gray", "Radio control",
                          f"No CAT in use for {radio} (Mercury keys it without rigctld).", page="radio"))
    elif cat:
        link.append(_icon("cat", "cat", "green", "Radio control", f"rigctld is talking to {radio}.", page="radio"))
    else:
        link.append(_icon("cat", "cat", "red", "Radio control",
                          f"rigctld isn't running for {radio} -- frequency and PTT control are off. "
                          "Check the cable and port, or run Check on the Radios page.",
                          short="No CAT", page="radio"))

    a = s.get("audio")
    if a:
        link.append(_icon("audio", "audio", a.get("colour"), "TX audio", a.get("detail") or "",
                          short=a.get("short") or "Audio", page=None))

    m = s.get("mercury") or {}
    if m.get("running"):
        lc = m.get("link") or "gray"
        colour = {"green": "green", "orange": "orange", "red": "red"}.get(lc, "green")   # listening = fine
        link.append(_icon("mercury", "mercury", colour, "HF mail", m.get("text") or "",
                          short="No answer" if "No answer" in (m.get("text") or "") else "Link failed",
                          page="mail"))
    else:
        link.append(_icon("mercury", "mercury", "gray", "HF mail", m.get("text") or "HF off.", page="mail"))

    v = s.get("vhf")
    if v is not None:
        st = v.get("state")
        link.append(_icon("vhf", "vhf", "green" if st in ("aprs", "mesh") else "gray", "VHF",
                          v.get("text") or ("VHF off" if st == "off" else ""), page="radio"))

    n = int(s.get("outbox") or 0)
    traffic.append(_icon("outbox", "outbox", "orange" if n else "gray", "Outbox",
                         f"{n} message{'s' if n != 1 else ''} waiting to send." if n else "Nothing waiting to send.",
                         page="outbox", badge=n or None))
    h = s.get("home")
    if h:
        traffic.append(_icon("home", "home", h.get("colour"), f"Home ({h.get('call') or 'not set'})",
                             h.get("detail") or "", page="mail"))

    g = s.get("gps")
    if isinstance(g, str):
        g = {"present": True, "grid": g}
    if g is not None:
        if g.get("grid"):
            station.append(_icon("gps", "gps", "green", "GPS", f"Fix · grid {g['grid']}", page="systems"))
        elif g.get("present"):
            station.append(_icon("gps", "gps", "orange", "GPS", "Searching for a fix.", page="systems"))
        else:
            station.append(_icon("gps", "gps", "gray", "GPS", "No GPS on this station.", page="systems"))
    b = s.get("battery")
    if b:
        station.append(_icon("battery", "battery", b.get("colour"), "Battery", b.get("label") or "",
                             short=(b.get("label") or "Battery low").capitalize(), page="systems"))

    net = None
    nw = s.get("net")
    if nw:
        name = (nw.get("net") or {}).get("name") or "Net"
        if nw.get("live"):
            net = {"text": "ON NOW", "title": f"{name} is on now", "live": True}
        else:
            start = nw["start"]
            left = (start - now).total_seconds()
            if left < 24 * 3600:
                net = {"text": f"{start.astimezone():%H:%M} · {countdown(start, now)}",
                       "title": f"Next: {name} at {start.astimezone():%H:%M} local", "live": False}

    tx = bool(s.get("tx"))
    lamp = ("TX", "tx") if tx else (("RX", "rx") if hf else ("OFF", "off"))
    # Mercury encryption on (mercury_crypto): ENC beside the lamp -- armed, lit on an
    # encrypted link, CLEAR when a link went in the clear anyway. Nothing when it's off.
    enc = None
    c = s.get("crypto") or {}
    if c.get("pending") and c.get("auto"):
        enc = ("ENC NEXT" if c.get("on") else "CLEAR NEXT", "mixed")   # MIXED, clear unless needed: it restarts itself
    elif c.get("pending"):
        enc = ("RESTART", "pending")              # set, but the running Mercury doesn't have it yet
    elif c.get("armed"):
        # no link: what the mode promises -- MIXED may still come up clear, ENCRYPTED ONLY can't (Dec 21)
        idle = ("ENC ONLY", "armed") if c.get("mode") == "required" else ("MIXED", "mixed")
        enc = {"enc": ("ENC", "live"), "clear": ("CLEAR", "clear")}.get(c.get("link"), idle)
    if enc:
        enc = enc + (c.get("text") or "",)
    return {"groups": [link, traffic, station], "net": net, "enc": enc,
            "emcon": int(s.get("emcon") or 1), "emcon_name": s.get("emcon_name") or "",
            "clock": clock(now), "lamp": lamp}
