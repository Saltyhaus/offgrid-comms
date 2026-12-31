"""
GPS and clock, for Systems and for WSJT-X / JS8Call.

Never nags: a computer without a GPS (or with the dongle unplugged) just
shows "No GPS" in grey, and the clock row says where its time comes from.
The one warning is a clock more than a second off while another app has
the radio -- FT8 and JS8 stop decoding then, quietly.

gpsd is read over its socket (no gps module); the clock from chrony
(`chronyc -c tracking`), or failing that timedatectl.
"""

import json
import socket
import subprocess
import time

WARN_OFFSET = 1.0          # seconds: FT8 / JS8 decoding falls apart past this
GOOD_OFFSET = 0.5


def maidenhead(lat, lon, chars=6):
    """Grid square, e.g. (32.71, -117.16) -> 'DM12kr'."""
    lon = (lon + 180.0) % 360.0
    lat = min(max(lat + 90.0, 0.0), 179.999999)
    g = chr(ord("A") + int(lon // 20)) + chr(ord("A") + int(lat // 10))
    lon, lat = lon % 20, lat % 10
    g += str(int(lon // 2)) + str(int(lat // 1))
    if chars >= 6:
        lon, lat = lon % 2, lat % 1
        g += chr(ord("a") + int(lon / (2 / 24))) + chr(ord("a") + int(lat / (1 / 24)))
    return g


def fix_accuracy(tpv):
    """gpsd's own estimate of how far off the position may be, in whole metres (eph, else the larger
    of epx/epy), or None when it doesn't say."""
    vals = [tpv.get("eph")] if tpv.get("eph") is not None else [x for x in (tpv.get("epx"), tpv.get("epy"))
                                                                   if x is not None]
    try:
        vals = [float(x) for x in vals]
    except (TypeError, ValueError):
        return None
    return max(1, round(max(vals))) if vals else None


def gps_status(host="127.0.0.1", port=2947, timeout=2.0, _sock=None):
    """{"present": bool, "fix": 0|2|3, "lat", "lon", "sats", "grid", "acc" (metres, when gpsd says)}.
    present = gpsd is up AND has a receiver attached."""
    out = {"present": False, "fix": 0}
    try:
        s = _sock or socket.create_connection((host, port), timeout=1.0)
    except OSError:
        return out
    try:
        s.sendall(b'?WATCH={"enable":true,"json":true};\n')
        s.settimeout(0.5)
        buf, end = b"", time.time() + timeout
        while time.time() < end:
            try:
                chunk = s.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                c = r.get("class")
                if c == "DEVICES":
                    out["present"] = bool(r.get("devices"))
                elif c == "SKY":
                    sats = r.get("uSat")
                    if sats is None and isinstance(r.get("satellites"), list):
                        sats = sum(1 for x in r["satellites"] if x.get("used"))
                    if sats is not None:
                        out["sats"] = int(sats)
                elif c == "TPV":
                    out["present"] = True
                    mode = int(r.get("mode") or 0)
                    out["fix"] = mode if mode >= 2 else 0
                    if mode >= 2 and "lat" in r and "lon" in r:
                        out["lat"], out["lon"] = float(r["lat"]), float(r["lon"])
                        out["grid"] = maidenhead(out["lat"], out["lon"])
                        acc = fix_accuracy(r)
                        if acc is not None:
                            out["acc"] = acc
            if out.get("grid") and "sats" in out:
                break
    finally:
        try:
            s.close()
        except OSError:
            pass
    return out


def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_chrony(csv_line):
    """`chronyc -n -c tracking` -> {"source", "offset", "synced", "ref"}."""
    f = csv_line.strip().split(",")
    if len(f) < 14:
        return None
    ref = f[1].strip()
    try:
        offset = abs(float(f[4]))
    except ValueError:
        offset = None
    synced = f[13].strip().lower() != "not synchronised" and ref not in ("", "0.0.0.0")
    if not synced:
        src = "none"
    elif ref.upper() in ("GPS", "PPS", "NMEA", "GPSD", "SHM0", "SOCK"):
        src = "gps"
    else:
        src = "internet"
    return {"source": src, "offset": offset, "synced": synced, "ref": ref}


def clock_status(run=_run):
    """Where the clock comes from and how far off it is (seconds)."""
    c = parse_chrony(run(["chronyc", "-n", "-c", "tracking"]))
    if c:
        return c
    v = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"]).strip().lower()
    if v == "yes":
        return {"source": "internet", "offset": None, "synced": True, "ref": ""}
    if v == "no":
        return {"source": "none", "offset": None, "synced": False, "ref": ""}
    return {"source": "unknown", "offset": None, "synced": False, "ref": ""}


# ------------------------------------------------------------ what Systems shows

def gps_row(g):
    """(colour, text, value). colour: green | grey (never a warning)."""
    if not g.get("present"):
        return "grey", "none attached", "No GPS"
    if not g.get("grid"):
        sats = f" · {g['sats']} satellites" if "sats" in g else ""
        return "grey", f"looking for a fix{sats}", "No fix yet"
    sats = f" · {g['sats']} satellites" if "sats" in g else ""
    return "green", f"{g.get('fix', 2)}D fix{sats}", f"Grid {g['grid']}"


def clock_row(c, radio_lent=False):
    """(colour, text, value). Only orange when it matters: off by more than
    WARN_OFFSET while WSJT-X / JS8Call has the radio."""
    src = {"gps": "from GPS", "internet": "from the internet", "none": "not synced",
           "unknown": "no time service found"}.get(c.get("source"), "")
    off = c.get("offset")
    value = f"Off by {off:.1f} s" if off is not None else ("Synced" if c.get("synced") else "As is")
    if off is not None and off >= WARN_OFFSET and radio_lent:
        return "orange", src + " -- FT8/JS8 need it within a second", value
    if c.get("synced") and (off is None or off < GOOD_OFFSET):
        return "green", src, value
    return "grey", src, value


LOCATION_LEVELS = [("off", "Off"), ("grid", "Grid square"), ("exact", "Exact position")]


def location_line(level, g):
    """A line to add to an email/text: grid square, or exact with a map link. None without a fix."""
    if level == "off" or not g or not g.get("grid"):
        return None
    if level == "exact" and g.get("lat") is not None:
        lat, lon = g["lat"], g["lon"]
        return (f"Location: {lat:.5f}, {lon:.5f} ({g['grid']}) "
                f"https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=14/{lat:.5f}/{lon:.5f}")
    return f"Location: {g['grid']}"


def clock_warning(c, radio_lent):
    """A sentence for the radio-lent screen, or None."""
    off = c.get("offset")
    if radio_lent and off is not None and off >= WARN_OFFSET:
        return (f"The clock is off by {off:.1f} s -- WSJT-X and JS8Call won't decode much. "
                "Plug in the GPS or get on the internet for a minute.")
    return None
