"""
Battery level for the status strip (laptop or tablet in the field).

Reads Linux's power-supply class directly: no daemon, no packages. A
machine with no battery (or a non-Linux one) gets None, and the strip
simply doesn't show the light.
"""
import os

BASE = "/sys/class/power_supply"
LOW, CRITICAL = 20, 10


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def read(base=BASE):
    """(percent, charging) for the machine's battery, or None.
    Several batteries (some laptops have two): averaged, weighted equally."""
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    levels, charging, on_ac = [], False, False
    for n in names:
        d = os.path.join(base, n)
        kind = _read(os.path.join(d, "type"))
        if kind == "Mains" and _read(os.path.join(d, "online")) == "1":
            on_ac = True
        if kind != "Battery" or _read(os.path.join(d, "scope")) == "Device":
            continue                    # skip a mouse's or headset's battery
        cap = _read(os.path.join(d, "capacity"))
        if cap is None or not cap.isdigit():
            continue
        levels.append(min(100, int(cap)))
        if _read(os.path.join(d, "status")) in ("Charging", "Full"):
            charging = True
    if not levels:
        return None
    return round(sum(levels) / len(levels)), charging or on_ac


def describe(state):
    """(color, text) for the strip, or None to hide the light."""
    if state is None:
        return None
    pct, charging = state
    text = f"{pct}%" + (" ⚡" if charging else "")
    if charging:
        return "green", text
    if pct <= CRITICAL:
        return "red", text
    if pct <= LOW:
        return "orange", text
    return "green", text
