#!/usr/bin/env python3
"""
deps.py -- the system packages OffGrid uses, and which are missing here.

    python3 deps.py            list what's missing (exit 0 = nothing, 1 = something)
    python3 deps.py --apt      just the package names, one line (for update.sh)

update.sh offers to install what's missing; Systems > Status shows it too.
Each entry: (package, why, how to tell it's here). Nothing here is needed
for OffGrid to start -- only for the feature named.
"""

import importlib.util
import shutil
import subprocess
import sys

PACKAGES = [
    ("python3-gi", "the window", ("mod", "gi")),
    ("python3-cryptography", "station keys, signed plans and notices", ("mod", "cryptography")),
    ("bluez", "Bluetooth TNCs (bluetoothctl, rfcomm)", ("bin", "bluetoothctl")),
    ("bluez", "Bluetooth TNCs (rfcomm)", ("bin", "rfcomm")),
    ("bluez", "finding a Bluetooth TNC's channel (sdptool)", ("bin", "sdptool")),
    ("pkexec", "setting up a TNC's sudoers rule from the window", ("bin", "pkexec")),
    ("rsync", "updates", ("bin", "rsync")),
    ("libhamlib-utils", "rig control (Test CAT, rigctld)", ("bin", "rigctl")),
    ("gir1.2-shumate-1.0", "street maps on the Map page (without it: the plot only)", ("gi", "Shumate-1.0")),
]


# Optional: only worth it with the hardware. Offered (never warned about) on
# the first-run "This computer" page and in Systems > Status > Programs.
#   key, title, why, packages, how to tell it's here, helper script (run as root) or None
OPTIONAL = [
    ("gps", "GPS support", "a USB GPS: your position, grid square and the clock from it",
     ["gpsd", "gpsd-clients", "chrony"], ("bin", "gpsd"), "tools/install-gps.sh"),
    ("ble", "Bluetooth LE TNCs", "a TNC4 (or other) over Bluetooth LE -- classic Bluetooth doesn't need it",
     ["python3-bleak"], ("mod", "bleak"), None),
]


def optional_status():
    """[{key, title, why, packages, here, script}]"""
    return [{"key": k, "title": t, "why": w, "packages": pk, "here": here(c), "script": sc}
            for k, t, w, pk, c, sc in OPTIONAL]


def here(check):
    kind, name = check
    if kind == "gi":                     # a GObject typelib, e.g. Shumate-1.0
        import glob
        return bool(glob.glob(f"/usr/lib/*/girepository-1.0/{name}.typelib") +
                    glob.glob(f"/usr/lib/girepository-1.0/{name}.typelib") +
                    glob.glob(f"/usr/lib64/girepository-1.0/{name}.typelib"))
    if kind == "bin":
        return shutil.which(name) is not None or any(
            shutil.os.path.exists(f"{d}/{name}") for d in ("/usr/bin", "/usr/sbin", "/bin", "/sbin"))
    return importlib.util.find_spec(name) is not None


def installed(pkg):
    """True if dpkg has the package (None when dpkg isn't there)."""
    try:
        r = subprocess.run(["dpkg-query", "-W", "-f=${Status}", pkg], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.returncode == 0 and "install ok installed" in r.stdout


def missing():
    """[(package, [whys])] for what isn't installed, one entry per package.
    A package that is installed but no longer ships the tool (newer distros
    dropped rfcomm/sdptool from bluez) is left out: apt can't fix that."""
    out = {}
    for pkg, why, check in PACKAGES:
        if not here(check) and installed(pkg) is not True:
            out.setdefault(pkg, [])
            if why not in out[pkg]:
                out[pkg].append(why)
    return list(out.items())


def main():
    m = missing()
    if "--apt" in sys.argv:
        print(" ".join(p for p, _w in m))
        return 0
    if not m:
        print("all packages OffGrid uses are installed")
        return 0
    for p, whys in m:
        print(f"missing {p}: {'; '.join(whys)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
