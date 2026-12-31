"""
Grid square from the GPS to WSJT-X and JS8Call -- only when switched on
(Systems > GPS), per machine, so it never fights another tool that
already does it (the tablet's own setup, say).

- WSJT-X and JS8Call read their grid (MyGrid in [Configuration]) only at
  start, and write their settings back when they quit. So OffGrid writes
  it into the settings file just before opening them from Other apps,
  never while they run.
- JS8Call can also be told live through its API (File > Settings >
  Reporting > API: TCP server on, port 2442): STATION.SET_GRID.
"""

import json
import os
import re
import socket
from pathlib import Path


def set_ini_grid(ini_path, grid):
    """Put MyGrid=<grid> under [Configuration], touching nothing else.
    Returns True if the file was changed. Never creates the file (the app
    hasn't been set up yet -- leave that to it)."""
    path = Path(os.path.expanduser(ini_path))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    lines = text.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.strip() == "[Configuration]"), None)
    if start is None:
        return False
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
    for i in range(start + 1, end):
        if re.match(r"^MyGrid\s*=", lines[i]):
            if lines[i].split("=", 1)[1].strip() == grid:
                return False
            lines[i] = f"MyGrid={grid}"
            break
    else:
        lines.insert(start + 1, f"MyGrid={grid}")
    tmp = path.with_name(path.name + ".offgrid-tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp, path)
    return True


def js8_set_grid(grid, host="127.0.0.1", port=2442, timeout=2.0):
    """Tell a running JS8Call its grid. (ok, text)."""
    msg = json.dumps({"type": "STATION.SET_GRID", "value": grid, "params": {}}) + "\n"
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.sendall(msg.encode())
        return True, f"JS8Call grid set to {grid}"
    except OSError as e:
        return False, f"JS8Call's API isn't reachable on {host}:{port} ({e.strerror or e})"
