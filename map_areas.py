"""
Map areas: street maps kept on this computer for the Map page, one
.pmtiles file each, in ~/.local/share/offgrid-comms/maps/ (with a small
.json beside it: its name, how it was made).

Getting one (a station with internet -- the MSI): Protomaps' `pmtiles`
tool cuts the area out of their latest OpenStreetMap build:

    pmtiles extract https://build.protomaps.com/20261202.pmtiles \\
        san-diego.pmtiles --bbox=-117.61,32.53,-116.08,33.51 --maxzoom=15

--dry-run first says how big it'll be. Then COPY TO USB / IMPORT FROM USB
for the stations without internet. Map data (c) OpenStreetMap contributors,
ODbL; the map says so in its corner. Nothing about the stations is sent to
get one -- only the area's box.
"""

import json
import math
import os
import platform
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pmtiles_file

BUILD_URL = "https://build.protomaps.com/{date}.pmtiles"
TOOL_RELEASES = "https://api.github.com/repos/protomaps/go-pmtiles/releases/latest"
ATTRIBUTION = "© OpenStreetMap contributors"

# (key, name, (min_lon, min_lat, max_lon, max_lat))
# Boxes, not borders: each takes in a little of its neighbours. Anything else: SEARCH for it.
PRESETS = [
    ("san-diego", "San Diego County", (-117.61, 32.53, -116.08, 33.51)),
    ("imperial", "Imperial County", (-116.11, 32.62, -114.46, 33.43)),
    ("orange", "Orange County", (-118.12, 33.38, -117.41, 33.95)),
    ("riverside", "Riverside County", (-117.68, 33.43, -114.43, 34.08)),
    ("los-angeles", "Los Angeles County", (-118.95, 33.70, -117.65, 34.82)),
    ("baja-california", "Baja California (Mexico)", (-117.13, 28.0, -112.6, 32.72)),
    ("baja-california-sur", "Baja California Sur (Mexico)", (-115.3, 22.85, -109.4, 28.0)),
    ("california", "California (whole state)", (-124.48, 32.53, -114.13, 42.01)),
    ("arizona", "Arizona (whole state)", (-114.82, 31.33, -109.04, 37.0)),
    ("nevada", "Nevada (whole state)", (-120.01, 35.0, -114.04, 42.0)),
]
SEARCH_URL = "https://nominatim.openstreetmap.org/search"     # OpenStreetMap's place search
RADII_KM = [10, 25, 50, 100, 200]
MAX_SPAN_DEG = 25          # a box bigger than this is surely a typo (or the whole continent)
# (key, label, max zoom): Protomaps builds go to zoom 15 (streets); past that the map just enlarges
DETAIL = [("overview", "Overview (z10)", 10), ("roads", "Roads (z13)", 13), ("streets", "Streets (z15)", 15)]


def detail_name(max_zoom):
    """"Streets z15" from a file's top zoom."""
    z = int(max_zoom or 0)
    word = "streets" if z >= 15 else "roads" if z >= 13 else "overview" if z >= 10 else "outline"
    return f"{word} z{z}"


def maps_dir():
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "offgrid-comms" / "maps"


def tool_dir():
    return Path.home() / ".local" / "bin"


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s[:40] or "area"


def around(lat, lon, km):
    """A box km out from a point (lon/lat order, as pmtiles wants it)."""
    dlat = km / 111.0
    dlon = km / (111.0 * max(0.1, math.cos(math.radians(lat))))
    return (round(lon - dlon, 4), round(lat - dlat, 4), round(lon + dlon, 4), round(lat + dlat, 4))


def parse_box(text):
    """'min_lon, min_lat, max_lon, max_lat' typed in -> a box, or ValueError saying what's wrong. Corners
    in either order; a 'lat, lon, lat, lon' looking box (the first number can't be a longitude here) is
    turned round."""
    import re as _re
    nums = [float(x) for x in _re.findall(r"-?\d+(?:\.\d+)?", text or "")]
    if len(nums) != 4:
        raise ValueError("four numbers: west longitude, south latitude, east longitude, north latitude")
    a, b, c, d = nums
    if abs(a) <= 90 and abs(b) > 90:              # typed as lat, lon, lat, lon
        a, b, c, d = b, a, d, c
    box = (min(a, c), min(b, d), max(a, c), max(b, d))
    if not (-180 <= box[0] < box[2] <= 180 and -85 <= box[1] < box[3] <= 85):
        raise ValueError("those corners aren't a box on the map")
    if box[2] - box[0] > MAX_SPAN_DEG or box[3] - box[1] > MAX_SPAN_DEG:
        raise ValueError(f"that box is more than {MAX_SPAN_DEG}° across -- pick a smaller area")
    return box


def search_params(text):
    return {"q": text.strip(), "format": "jsonv2", "limit": 6}


def parse_search(results):
    """[(name, box)] from OpenStreetMap's place search answer (its boundingbox is south, north, west, east)."""
    out = []
    for r in results or []:
        try:
            s, n, w, e = (float(v) for v in r["boundingbox"])
        except (KeyError, TypeError, ValueError):
            continue
        name = r.get("display_name") or r.get("name") or "?"
        box = (w, s, e, n)
        if e - w < 0.02 or n - s < 0.02:              # a point (a town's centre): give it some room
            lat, lon = (s + n) / 2, (w + e) / 2
            box = around(lat, lon, 10)
        out.append((name, box))
    return out


def short_name(display_name):
    """'Ensenada, Municipio de Ensenada, Baja California, México' -> 'Ensenada, Baja California'."""
    parts = [p.strip() for p in (display_name or "").split(",") if p.strip()]
    if len(parts) <= 2:
        return ", ".join(parts)
    return f"{parts[0]}, {parts[-2]}"


def free_mb(d=None):
    d = Path(d) if d else maps_dir()
    p = d
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free / 1e6
    except OSError:
        return None


def bbox_text(b):
    return ",".join(f"{v:.4f}".rstrip("0").rstrip(".") for v in b)


def estimate_mb(bbox, max_zoom):
    """A rough size before asking (the dry run gives the real one): a few MB per square degree at zoom
    10, roughly doubling with each zoom level past it. Only for picking a detail level."""
    w = abs(bbox[2] - bbox[0])
    h = abs(bbox[3] - bbox[1])
    return max(1, round(w * h * 3.5 * 2 ** (max_zoom - 10)))


# ------------------------------------------------------------ the files here

def _sidecar(p):
    return p.with_suffix(".json")


def areas(d=None):
    """[{path, name, size, bounds, max_zoom, type, made, bad}] for each map file here, biggest first."""
    d = Path(d) if d else maps_dir()
    out = []
    try:
        files = sorted(d.glob("*.pmtiles"))
    except OSError:
        files = []
    for p in files:
        info = {"path": p, "name": p.stem.replace("-", " ").title(), "size": p.stat().st_size, "bad": None,
                "made": None}
        try:
            side = json.loads(_sidecar(p).read_text())
            info["name"] = side.get("name") or info["name"]
            info["made"] = side.get("made")
        except (OSError, ValueError):
            pass
        try:
            r = pmtiles_file.Reader(p)
            info["bounds"] = r.bounds()
            info["max_zoom"] = r.header["max_zoom"]
            info["min_zoom"] = r.header["min_zoom"]
            info["type"] = r.tile_type
            r.close()
        except (OSError, pmtiles_file.Bad, Exception) as e:   # noqa: BLE001 -- a broken file is listed, not fatal
            info["bad"] = str(e) or "can't read this file"
        out.append(info)
    out.sort(key=lambda a: -a["size"])
    return out


def usable(d=None):
    """The ones the map can draw (vector or picture tiles, readable)."""
    return [a for a in areas(d) if not a["bad"] and a.get("type") in ("mvt", "png", "jpg", "webp")]


def write_sidecar(path, name, bbox=None, max_zoom=None, source=None):
    data = {"name": name, "made": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "bbox": bbox,
            "max_zoom": max_zoom, "source": source}
    try:
        _sidecar(Path(path)).write_text(json.dumps(data, indent=1))
    except OSError:
        pass


def remove(path):
    p = Path(path)
    for f in (p, _sidecar(p)):
        try:
            f.unlink()
        except OSError:
            pass


def import_file(src, d=None):
    """Copy a .pmtiles file (from a USB drive) into the maps folder. Checks it's a map first."""
    src = Path(src)
    pmtiles_file.Reader(src).close()            # raises Bad if it isn't one
    d = Path(d) if d else maps_dir()
    d.mkdir(parents=True, exist_ok=True)
    dest = d / src.name
    if dest.exists() and dest.resolve() == src.resolve():
        return dest
    tmp = dest.with_name("." + dest.name + ".part")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dest)
    if _sidecar(src).exists():
        shutil.copyfile(_sidecar(src), _sidecar(dest))
    return dest


def export_file(path, folder):
    """Copy a map (and its .json) to a folder (a USB drive)."""
    p = Path(path)
    dest = Path(folder) / p.name
    shutil.copyfile(p, dest)
    if _sidecar(p).exists():
        shutil.copyfile(_sidecar(p), _sidecar(dest))
    return dest


# ------------------------------------------------------------ getting one

def find_tool():
    p = shutil.which("pmtiles")
    if p:
        return p
    q = tool_dir() / "pmtiles"
    return str(q) if q.is_file() and os.access(q, os.X_OK) else None


def tool_asset_suffix(machine=None):
    m = (machine or platform.machine()).lower()
    return {"x86_64": "Linux_x86_64", "amd64": "Linux_x86_64", "aarch64": "Linux_arm64",
            "arm64": "Linux_arm64"}.get(m)


def pick_asset(release, machine=None):
    """The download URL of the right build of the tool from GitHub's release JSON, or None."""
    want = tool_asset_suffix(machine)
    for a in (release or {}).get("assets", []):
        n = a.get("name", "")
        if want and want in n and n.endswith(".tar.gz"):
            return a.get("browser_download_url")
    return None


def install_tool(tar_path, dest_dir=None):
    """The pmtiles binary out of a release tarball, into ~/.local/bin. -> its path."""
    import tarfile
    dest_dir = Path(dest_dir) if dest_dir else tool_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path) as t:
        m = next((m for m in t.getmembers() if m.isfile() and Path(m.name).name == "pmtiles"), None)
        if m is None:
            raise ValueError("no pmtiles program in that download")
        f = t.extractfile(m)
        dest = dest_dir / "pmtiles"
        tmp = dest.with_name(".pmtiles.part")
        tmp.write_bytes(f.read())
        tmp.chmod(0o755)
        os.replace(tmp, dest)
    return str(dest)


def build_dates(today=None, days=14):
    today = today or datetime.now(timezone.utc).date()
    return [(today - timedelta(days=i)).strftime("%Y%m%d") for i in range(days)]


def latest_build(exists, today=None):
    """The newest daily build's URL: exists(url) -> bool (a HEAD request) tried back two weeks."""
    for d in build_dates(today):
        url = BUILD_URL.format(date=d)
        if exists(url):
            return url
    return None


def extract_cmd(tool, url, out, bbox, max_zoom, dry_run=False):
    cmd = [tool, "extract", url, str(out), f"--bbox={bbox_text(bbox)}", f"--maxzoom={int(max_zoom)}",
           "--download-threads=4"]
    if dry_run:
        cmd.append("--dry-run")
    return cmd


_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(B|kB|KB|KiB|MB|MiB|GB|GiB)\b")


def parse_size(text):
    """The biggest size mentioned in the tool's output, in MB (the dry run's total), or None."""
    mult = {"B": 1e-6, "kB": 1e-3, "KB": 1e-3, "KiB": 1.024e-3, "MB": 1, "MiB": 1.048576, "GB": 1e3, "GiB": 1073.74}
    best = None
    for n, u in _SIZE.findall(text or ""):
        mb = float(n) * mult[u]
        best = mb if best is None else max(best, mb)
    return best


def size_text(n_bytes):
    mb = n_bytes / 1e6
    return f"{mb / 1000:.1f} GB" if mb >= 1000 else f"{mb:.0f} MB" if mb >= 10 else f"{mb:.1f} MB"


def age_text(made):
    if not made:
        return ""
    try:
        d = datetime.strptime(made, "%Y-%m-%d").date()
    except ValueError:
        return made
    days = (datetime.now(timezone.utc).date() - d).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"


def now_s():
    return time.time()
