"""Check for updates… -- the newest release of Pat, WS, JS8Call and GridTracker.

app_pins.py is the version every station is known to run (a new install, and
Install from a file…, get that). This looks online for anything newer, from
each project's own release source, with the checksum the project publishes:

  Pat, JS8Call  GitHub's latest release; GitHub lists each file's SHA-256
  WS            the SourceForge project's file feed; SourceForge lists MD5
  GridTracker   GridTracker's own Debian repository index (Packages), with
                its SHA-256 per file

latest(key) -> {"version", "url", "file", "sum", "source", "checked"}; raises
Unavailable when it can't tell (offline, or the page changed).
"""
import json
import re
import urllib.error
import urllib.request

import app_pins

UA = "OffGrid-Comms"
GITHUB = {"pat": ("la5nta/pat", re.compile(r"^pat_[\d.]+_linux_amd64\.deb$")),
          "js8call": ("JS8Call-improved/JS8Call-improved", re.compile(r"x86_64\.AppImage$", re.I))}
SF_RSS = "https://sourceforge.net/projects/wsjt-x-improved/rss?path=/"
SF_DL = "https://downloads.sourceforge.net/project/wsjt-x-improved/"
GT_REPO = "https://debian.gridtracker.org/debian/"      # a flat apt repo: Packages lists every .deb
_WS = re.compile(r"/files/((?:[^/<\s]+/)*?(ws_(\d+(?:\.\d+)+)_\d+_amd64\.deb))/download")
_GT = re.compile(r"https://download2\.gridtracker\.org/(GridTracker2-(\d+(?:\.\d+)+)-amd64\.deb)")


class Unavailable(Exception):
    pass


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 -- fixed https addresses
        return r.read().decode("utf-8", "replace")


def _get_gz(url, timeout=20):
    import gzip
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310
        return gzip.decompress(r.read()).decode("utf-8", "replace")


def latest(key, fetch=_get):
    try:
        if key in GITHUB:
            repo, pat = GITHUB[key]
            rel = json.loads(fetch(f"https://api.github.com/repos/{repo}/releases/latest"))
            ver = (rel.get("tag_name") or "").lstrip("v")
            for a in rel.get("assets") or []:
                if pat.search(a.get("name") or ""):
                    d = a.get("digest") or ""
                    s = d.split(":", 1)[1] if d.startswith("sha256:") else None
                    return {"version": ver, "url": a["browser_download_url"], "file": a["name"],
                            "sum": s, "source": f"github.com/{repo}",
                            "checked": "GitHub's SHA-256" if s else "the version, once it's in"}
            raise Unavailable(f"{repo}'s newest release ({ver}) has no file for this computer")
        if key == "wsjtx":
            rss = fetch(SF_RSS)
            best = None
            for item in re.findall(r"<item>(.*?)</item>", rss, re.S):
                m = _WS.search(item)
                if not m:
                    continue
                md5 = re.search(r'<media:hash algo="md5">([0-9a-f]{32})<', item)
                cand = (app_pins.vt(m.group(3)), m.group(1), m.group(2), md5.group(1) if md5 else None)
                if best is None or cand[0] > best[0]:
                    best = cand
            if not best:
                raise Unavailable("SourceForge's file list for WS had no Linux .deb")
            vt_, path, name, md5 = best
            return {"version": ".".join(map(str, vt_)), "url": SF_DL + path, "file": name,
                    "sum": f"md5:{md5}" if md5 else None, "source": "sourceforge.net/projects/wsjt-x-improved",
                    "checked": "SourceForge's MD5" if md5 else "the version, once it's in"}
        if key == "gridtracker":
            # Dec 30: gridtracker.org's downloads page answered with an error; its apt repo's index is
            # the stable, machine-readable list -- version, file and SHA-256 of each .deb
            best = None
            try:
                idx = fetch(GT_REPO + "Packages")
            except urllib.error.HTTPError:
                if fetch is not _get:
                    raise
                idx = _get_gz(GT_REPO + "Packages.gz")      # some repos keep only the compressed index
            for st in idx.split("\n\n"):
                f = dict(re.findall(r"^([A-Za-z0-9-]+):\s*(.*)$", st, re.M))
                if not f.get("Package", "").startswith("gridtracker") or f.get("Architecture") != "amd64":
                    continue
                v = app_pins.vt(f.get("Version"))
                if v and f.get("Filename") and (best is None or v > best[0]):
                    best = (v, f)
            if not best:
                raise Unavailable("GridTracker's package list had no amd64 .deb")
            v, f = best
            name = f["Filename"].rsplit("/", 1)[-1]
            ver = ".".join(map(str, v))
            sha = f.get("SHA256")
            return {"version": ver, "url": GT_REPO + f["Filename"].lstrip("./"), "file": name,
                    "sum": sha, "source": "debian.gridtracker.org",
                    "checked": "the repository's SHA-256" if sha else "the version, once it's in"}
    except Unavailable:
        raise
    except urllib.error.HTTPError as e:
        raise Unavailable(f"the release page answered {e.code} -- it may have moved") from e
    except (OSError, ValueError, KeyError) as e:
        raise Unavailable(f"couldn't reach it ({e.__class__.__name__}) -- offline?") from e
    raise Unavailable(f"no update source for {key}")


def compare(key, have, new):
    """'newer' (an update), 'same', or 'older' (this computer is ahead)."""
    a, b = app_pins.vt(have), app_pins.vt(new)
    if not a or not b:
        return "newer" if not a and b else "same"
    return "newer" if b > a else "older" if b < a else "same"


def update_cmd(key, here, rel):
    """The install command for a checked release (same script as Install…)."""
    from pathlib import Path
    pin = app_pins.PINS[key]
    kind = "deb" if rel["file"].endswith(".deb") else "appimage"
    return ["bash", str(Path(here) / "tools" / "install-app.sh"), kind, key, rel["url"], rel["sum"] or "-",
            rel["file"], rel["version"], pin.get("replaces", "") if kind == "deb" else ""]
