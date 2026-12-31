#!/usr/bin/env python3
"""release-check.py TREE -- refuse a public release that carries private things.

Scans every text file under TREE (an exported release, not your checkout) for:
  - private keys, API tokens, long base64 secrets
  - email addresses (example.com/.org/.net and the ones in tools/release-allow.txt are fine)
  - LAN and Tailscale addresses, /home/<you> paths, USB cable serial numbers
  - precise coordinates (4+ decimals)
  - anything in ~/.config/offgrid-comms/release-private.txt: your own words, one regular
    expression per line (names, frequencies, addresses, places). That file never goes in git.
and checks that nothing in tools/public-exclude.txt is in the tree.

Exit 0: clean.  1: something to look at (each hit is listed with file:line).  2: usage.
A hit that is fine goes in tools/release-allow.txt (the exact text, one per line)."""

import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIVATE = Path(os.environ.get("OGC_RELEASE_PRIVATE",
                              "~/.config/offgrid-comms/release-private.txt")).expanduser()
BINARY = re.compile(r"\.(png|jpe?g|gif|ico|ttf|otf|woff2?|wav|ogg|gz|zip|pdf|xz)$", re.I)

CHECKS = {
    "private key":   r"-----BEGIN [A-Z ]*PRIVATE KEY-----|-----BEGIN OPENSSH PRIVATE",
    "token":         r"\b(?:ghp_|gho_|github_pat_|glpat-|xox[abp]-|AKIA|sk-)[A-Za-z0-9_-]{12,}",
    "base64 secret": r"(?<![A-Za-z0-9+/=])(?=[A-Za-z0-9+/]*[A-Z])(?=[A-Za-z0-9+/]*[a-z])(?=[A-Za-z0-9+/]*\d)"
                     r"[A-Za-z0-9+/]{40,}={0,2}(?![A-Za-z0-9+/=])",
    "email":         r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b",
    "LAN address":   r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b",
    "Tailscale":     r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b|\.ts\.net\b",
    "home folder":   r"/home/[a-z_][a-z0-9_-]{2,}",
    "cable serial":  r"usb-[A-Za-z0-9_]+_[0-9A-Fa-f]{8,}-if\d",
    "coordinates":   r"-?\b\d{1,2}\.\d{4,}\s*,\s*-?\d{1,3}\.\d{4,}\b",
}
OK_EMAIL = re.compile(r"@(?:[a-z0-9-]+\.)*example\.(?:com|org|net)$|\.service$|noreply", re.I)
OK_HOME = {"/home/user", "/home/you"}


def load_lines(p):
    try:
        return [l.rstrip("\n") for l in p.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]
    except OSError:
        return []


def scan(tree, allow, private):
    hits = []
    rx = {k: re.compile(v) for k, v in CHECKS.items()}
    mine = []
    for line in private:
        try:
            mine.append(re.compile(line, re.I))
        except re.error as e:
            print(f"!! {PRIVATE}: bad pattern {line!r}: {e}")
            sys.exit(2)
    for f in sorted(tree.rglob("*")):
        if not f.is_file() or BINARY.search(f.name) or ".git" in f.parts:
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        rel = f.relative_to(tree)
        for n, line in enumerate(text.splitlines(), 1):
            for what, r in rx.items():
                for m in r.finditer(line):
                    v = m.group(0)
                    if v in allow or (what == "email" and OK_EMAIL.search(v)) or (what == "home folder" and v in OK_HOME):
                        continue
                    hits.append((what, f"{rel}:{n}", v))
            for r in mine:
                for m in r.finditer(line):
                    if m.group(0) in allow:
                        continue
                    hits.append(("yours (release-private.txt)", f"{rel}:{n}", m.group(0)))
    return hits


def main():
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        print(__doc__)
        return 2
    tree = Path(sys.argv[1])
    allow = set(load_lines(HERE / "release-allow.txt"))
    private = load_lines(PRIVATE)
    hits = scan(tree, allow, private)
    for p in load_lines(HERE / "public-exclude.txt"):
        if (tree / p).exists():
            hits.append(("excluded file is there", p, ""))
    if not private:
        print(f"-- note: no {PRIVATE} -- only the general checks ran. Put your own names, frequencies")
        print("   and places there (one regular expression per line) so they're checked too.")
    if not hits:
        print(f"clean: nothing private found in {tree}")
        return 0
    for what, where, v in hits:
        print(f"{what:28} {where}  {v}")
    print(f"\n{len(hits)} thing(s) to look at. Fix them, or add a harmless one to tools/release-allow.txt.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
