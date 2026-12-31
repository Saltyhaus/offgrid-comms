"""
The Net in the window: when it runs, what comes in, what goes out (net.py has
the protocol). Kept out of gtk_app so it can be tested without a screen.

  runs     Net on (Systems > The Net), Mercury running, and either "when
           Mercury starts" or Start pressed on the NET tab. Mercury stopping
           ends it; a Start by hand lasts until HF stops.
  sending  by hand only: EMCON 3 or lower, no link up (a broadcast goes out
           while Mercury is idle), one line at a time.
"""
import time

import emcon
import mercury_status
import net


def setup(w):
    w.net_store = net.Store(keep=nc(w).get("keep", "week"))
    w.net_client = None
    w._net_want = None             # None: follow the setting; True/False: Start/Stop pressed
    w._net_state = "off"


def nc(w):
    return w.cfg.setdefault("net", {"enabled": False, "start": "auto", "grid": False, "port": net.PORT})


def ignored(w):
    return {c.upper() for c in (nc(w).get("ignore") or [])}


def ignore(w, call, on=True):
    """Hide a callsign's Net lines on this station (they still transmit)."""
    c = nc(w)
    lst = [x for x in (c.get("ignore") or []) if x.upper() != call.upper()]
    if on:
        lst.append(call.upper())
    c["ignore"] = sorted(lst)
    import config as cfgmod
    cfgmod.save_config(w.cfg, changed=["net"])
    if on:
        w.net_store.lines = [x for x in w.net_store.lines if (x.get("call") or "").upper() != call.upper()
                             or x.get("dir") == "out"]
        w.net_store.forget(call)
        w.net_store.save()
    w._log(f"[net] {'ignoring' if on else 'no longer ignoring'} {call.upper()}")
    _refresh(w)


def wanted(w):
    c = nc(w)
    if not c.get("enabled") or not w.stack.mercury_running:
        return False
    if w._net_want is not None:
        return w._net_want
    return c.get("start", "auto") == "auto"


def running(w):
    cli = getattr(w, "net_client", None)
    return bool(cli and cli.running)


def tick(w, idle_add=None):
    """From the window's poll: start or stop the Net to match."""
    if not hasattr(w, "net_store"):
        setup(w)
    if not w.stack.mercury_running and w._net_want is not None:
        w._net_want = None                  # a Start/Stop by hand lasts until HF stops
    want = wanted(w)
    if want and not running(w):
        if idle_add is None:
            from gi.repository import GLib
            idle_add = GLib.idle_add
        w.net_client = net.Client(port=int(nc(w).get("port") or net.PORT),
                                  on_event=lambda k, d: idle_add(event, w, k, d))
        w.net_client.start()
        _state(w, "connecting")
        w._log("[net] on: Mercury's broadcast port")
    elif not want and running(w):
        w.net_client.stop()
        _state(w, "off")
        w._log("[net] off")


def start_by_hand(w):
    w._net_want = True
    tick(w)


def stop_by_hand(w):
    w._net_want = False
    tick(w)


def _state(w, s):
    w._net_state = s
    _refresh(w)


def _refresh(w):
    panels = getattr(w, "net_panels", None)
    if panels is not None:
        panels.refresh()


def event(w, kind, data):
    """On the main thread: what the Net heard."""
    st = w.net_store
    if kind == "line":
        call, text = data
        if call and call.upper() in ignored(w):
            return False                    # hidden here; it was on the air all the same
        st.add_line("in", call, text)
        st.save()
        w._log(f"[net] {call or '?'}: {text}")
        panels = getattr(w, "net_panels", None)
        if panels is None or not panels.showing():
            if hasattr(w, "toast"):
                w.toast(f"Net · {call or 'someone'}: {text[:60]}")
        else:
            st.unread = 0
    elif kind == "station":
        call = data.get("call")
        if call and call.upper() not in ignored(w):
            what = "I'm here" if data.get("kind") == "beacon" else "station ID"
            st.hear(call, what, freq_hz=data.get("freq_hz"), grid=data.get("grid"), bw=data.get("bw"),
                    service=data.get("service"))
            st.save()
            w._log(f"[net] heard {call} ({what}" + (f", {data['grid']}" if data.get("grid") else "") + ")")
    elif kind == "state":
        w._net_state = data
    _refresh(w)
    if hasattr(w, "_update_band_dots"):
        w._update_band_dots()
    return False


def why_not_send(w):
    """Why nothing can go out now, or None."""
    if not running(w) or not w.net_client.connected:
        return "The Net isn't on" if not running(w) else "Waiting for Mercury's broadcast port"
    level = getattr(w, "_emcon", 1)
    if not emcon.allows(level, "net_send"):
        return emcon.blocked_text(level, "net_send")
    if mercury_status.in_session(getattr(w, "_merc_st", None)):
        return "A link is up: the Net sends when Mercury is free again"
    return None


def mycall(w):
    return (w.cfg["mercury"].get("mycall") or w.cfg.get("callsign") or "").upper()


def send(w, text):
    why = why_not_send(w)
    if why:
        return False, why
    me = mycall(w)
    text = net.clean_text(text)
    ok, msg = w.net_client.say(me, text)
    if ok:
        w.net_store.add_line("out", me, text)
        w.net_store.save()
        w._log(f"[net] {me}: {text}")
        _refresh(w)
    return ok, msg


def here(w):
    why = why_not_send(w)
    if why:
        return False, why
    me = mycall(w)
    hz, _age = mercury_status.freq(getattr(w, "_merc_st", None))
    grid = ""
    if nc(w).get("grid"):
        sp = getattr(w, "systems", None)
        grid = (sp.grid() if sp is not None and hasattr(sp, "grid") else None) or \
            (w.cfg.get("gps") or {}).get("grid") or ""
    ok, msg = w.net_client.here(me, freq_hz=hz or 0, grid=grid)
    if ok:
        w.net_store.add_line("out", me, "📣 I'm here" + (f" · {grid[:4]}" if grid else ""), state="here")
        w.net_store.save()
        w._log(f"[net] I'm here sent as {me}" + (f", grid {grid[:4]}" if grid else ", no grid"))
        _refresh(w)
        return True, "I'm here sent: every Mercury on this frequency hears it"
    return ok, msg


def status_text(w):
    c = nc(w)
    if not c.get("enabled"):
        return "The Net is off in Systems > The Net"
    if not w.stack.mercury_running:
        return "Waiting for HF: the Net runs on Mercury"
    if not running(w):
        return "Stopped" if c.get("start") == "manual" or w._net_want is False else "Starting"
    if not w.net_client.connected:
        return "Connecting to Mercury…"
    return "On · everyone on this frequency hears you"


def age(t, now=None):
    s = (now or time.time()) - t
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} d ago"
