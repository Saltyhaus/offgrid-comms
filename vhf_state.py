"""
The Console theme's VHF screen: the APRS side of the station drawn like the
HF rig display. Most TNCs can't read or set the radio's frequency, so the
frequency here is a setting, not a reading: it's drawn dimmer, with a
"SET ON RADIO" line you confirm by hand -- and it turns into a warning when
we've been sending but haven't heard a single packet for a while (a knocked
dial, a dead squelch, the wrong channel).

Pure logic, no GTK. Snapshot keys (all optional):
    state        aprs | mesh | off           (page_vhf._vhf_state)
    wanted       APRS should be on and is reconnecting
    tnc          the TNC's name, kind  rfcomm | ble | usb | tcp ...
    call, path, freq_mhz
    log          aprs_stats["log"]: [{"t", "dir": rx|tx, "line": "SRC>DST,PATH:info", "mine"}]
    pos_mode     off | manual | auto,  every_min,  pos_at (epoch of our last position)
    grid_only    positions go out as the grid square only (BEACON tag says GRID)
    igate        True when the RX iGate is on
    gps          True with a fix
    queued       VHF messages waiting to go
    checked_at   epoch when you last confirmed the radio's frequency (None: never)
    rig_hz, rig_at   the frequency read from a radio OffGrid can talk to (UV-PRO), and when
    can_tune     OffGrid can tune that radio (TUNE instead of CONFIRM)
    started_at   epoch APRS came on
    now          epoch
"""

import time

SEGS = 25                  # one segment a packet, 25+ fills the bar
WINDOW_S = 600             # packets heard in the last 10 minutes
QUIET_S = 15 * 60
RIG_FRESH_S = 90           # a frequency read from the radio counts this long          # sending, but nothing heard this long: is the radio on frequency?


def parse_line(line):
    """'SRC>DST,WIDE1*,WIDE2-1:info' -> (src, via) where via is the last digipeater that
    repeated it ('direct' if none did)."""
    head = (line or "").split(":", 1)[0]
    src, _, rest = head.partition(">")
    hops = [h for h in rest.split(",")[1:] if h]
    used = [h.rstrip("*") for h in hops if h.endswith("*")]
    return src, (used[-1] if used else "direct")


def clock(epoch):
    return time.strftime("%H:%M", time.localtime(epoch))


def model(s):
    now = s.get("now") or time.time()
    state = s.get("state") or "off"
    on = state == "aprs"
    log = s.get("log") or []
    rx = [e for e in log if e.get("dir") == "rx"]
    tx = [e for e in log if e.get("dir") == "tx"]
    recent = [e for e in rx if now - e.get("t", 0) <= WINDOW_S]
    n = len(recent)

    tags = []
    if s.get("tnc"):
        # the link light: green while OffGrid has the TNC, amber while connecting, dim without
        name = s["tnc"].upper()[:18]
        if s.get("linking"):
            tags.append({"label": f"{name} LINKING", "look": "lit-amber"})
        elif s.get("linked"):
            tags.append({"label": f"{name} LINK", "look": "lit-green"})
        else:
            tags.append({"label": name, "look": "dim"})
    tags.append({"label": "1200 BD", "look": "plain"})
    tags.append({"label": {"aprs": "APRS", "mesh": "MESH"}.get(state, "VHF OFF"),
                 "look": {"aprs": "lit-green", "mesh": "lit-cyan"}.get(state, "ghost")})

    sending = bool(tx) and now - tx[-1].get("t", 0) < 2.5
    rx_look = "rx" if on else "ghost"

    mode = s.get("pos_mode") or "off"
    every = int(s.get("every_min") or 30)
    beacon = {"auto": (f"BEACON {every} MIN", "lit-cyan"), "manual": ("BEACON BY HAND", "dim")}.get(
        mode, ("BEACON OFF", "dim"))
    if s.get("grid_only") and mode in ("auto", "manual"):
        # grid square only: the map shows the square's centre, so say so on the screen
        beacon = (beacon[0] + " · GRID", beacon[1])

    pos_at = s.get("pos_at") or 0
    if pos_at:
        line1 = f"LAST POSITION {clock(pos_at)}"
        if mode == "auto" and on:
            left = max(0, int(pos_at + every * 60 - now))
            line1 += f" · NEXT {left // 60}:{left % 60:02d}"
    else:
        line1 = "NO POSITION SENT YET" if on else ""
    if rx:
        src, via = parse_line(rx[-1].get("line"))
        line2 = f"LAST HEARD {src} VIA {via.upper()}"
    else:
        line2 = "NOTHING HEARD YET" if on else ""

    # the frequency is a setting -- remind, and warn when it looks wrong
    what = s.get("target") or "APRS"                        # the preset for what VHF is doing: APRS or MESH
    unset = s.get("freq_mhz") is None and what != "APRS"     # no MESH frequency chosen yet
    freq = float(s.get("freq_mhz") or 144.39)
    started = s.get("started_at") or now
    last_rx = rx[-1]["t"] if rx else None
    quiet = on and tx and now - started > QUIET_S and (last_rx is None or now - last_rx > QUIET_S)
    rig_hz, rig_at = s.get("rig_hz"), s.get("rig_at")
    fresh = bool(rig_hz and rig_at and now - rig_at <= RIG_FRESH_S)
    if unset:
        reminder = {"text": f"NO {what} FREQUENCY SET · TNC WINDOW", "look": "warn", "action": None}
        freq = rig_hz / 1e6 if fresh else 0.0
    elif fresh and abs(rig_hz - freq * 1e6) < 500:
        reminder = {"text": f"RADIO ON {rig_hz / 1e6:.3f} · READ FROM THE RADIO", "look": "note", "action": None}
    elif fresh:
        reminder = {"text": f"RADIO ON {rig_hz / 1e6:.3f} · {what} IS {freq:.3f}", "look": "warn",
                    "action": "tune" if s.get("can_tune") else "confirm"}
    elif quiet:
        quiet_min = int((now - (last_rx or started)) // 60)
        reminder = {"text": f"NOTHING HEARD {quiet_min} MIN · IS THE RADIO ON {freq:.3f}?", "look": "warn"}
    elif state == "off":
        reminder = {"text": "", "look": "note", "action": None}   # VHF off: nothing to check (Dec 18)
    elif s.get("checked_at"):
        reminder = {"text": f"SET ON RADIO · CHECKED {clock(s['checked_at'])}", "look": "note"}
    else:
        reminder = {"text": "SET ON RADIO · NOT CHECKED YET", "look": "note"}
    un = s.get("uv_net")
    if un and (not on or un.get("held")):                  # the UV-PRO is on a net, APRS / MESH waiting
        who = (s.get("tnc") or "UV-PRO").upper()
        text = (f"{who} NOT ON {un['name'].upper()} · TUNE AGAIN" if un.get("failed") else
                f"{who} ON {un['name'].upper()} {un['freq']:.3f}")
        reminder = {"text": text, "look": "warn" if un.get("failed") else "note",
                    "action": f"back_{un['back']}" if un.get("back") else "letgo" if un.get("kept") else None}
        if un.get("held") and un.get("freq"):
            freq = un["freq"]                                  # the big readout: where the radio is now
            if state == "aprs":
                beacon = ("BEACON PAUSED", "lit-amber")
            for t in tags:
                if t["label"] in ("APRS", "MESH"):
                    t.update(label=f"{t['label']} PAUSED", look="lit-amber")
        line1 = f"ON THE NET · {un['name'].upper()}"
    elif s.get("editing") and state in ("aprs", "mesh"):        # the channel editor has the radio
        reminder = {"text": f"{(s.get('tnc') or 'UV-PRO').upper()} IN THE CHANNEL EDITOR · "
                            f"{state.upper()} PAUSED", "look": "note", "action": None}
        if state == "aprs":
            beacon = ("BEACON PAUSED", "lit-amber")
        for t in tags:
            if t["label"] in ("APRS", "MESH"):
                t.update(label=f"{t['label']} PAUSED", look="lit-amber")

    bottom = []
    if s.get("gps"):
        bottom.append({"label": "GPS FIX", "look": "lit-green"})
    q = int(s.get("queued") or 0)
    if q:
        bottom.append({"label": f"MSG {q}", "look": "lit-amber"})
    bottom.append({"label": f"PATH {s.get('path') or 'WIDE1-1,WIDE2-1'}", "look": "plain"})
    bottom.append({"label": "IGATE", "look": "lit-cyan" if s.get("igate") else "dim"})
    bottom.append({"label": "CAT", "look": "lit-green"} if fresh else {"label": "NO CAT", "look": "dim"})

    return {"rx": rx_look, "tx": "tx" if sending else "ghost", "tags": tags,
            "packets": n, "lit": min(SEGS, n) if on else 0, "beacon": {"label": beacon[0], "look": beacon[1]},
            "line1": line1, "line2": line2, "freq_hz": int(round(freq * 1e6)), "reminder": reminder,
            "bottom": bottom, "on": on, "wanted": bool(s.get("wanted")), "state": state, "channel": what}


def tab_light(state, wanted=False):
    """The VHF tab's light: green when APRS/MESH is up, amber while reconnecting, gray off."""
    if state in ("aprs", "mesh"):
        return "green"
    return "orange" if wanted else "gray"
