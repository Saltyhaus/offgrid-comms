"""offgrid-programs -- OffGrid's Programs page from a terminal (Dec 30).

The same installs, the same pins and checks, as the Install… / Update…
buttons; for Console's restore (and SSH), so a program is put on a computer
one way only.

  offgrid-programs list
  offgrid-programs install ID [ID...]       Install…, or Update… to OffGrid's version
  offgrid-programs install --missing        everything this station needs that isn't here
  offgrid-programs install ID --file PATH   Install from a file… (a USB stick)
  offgrid-programs check [ID...]            Check for update… (the newest release online)
  offgrid-programs update ID                update to that newest release

IDs: connector reticulum pat wsjtx js8call gridtracker hamlib
Mercury isn't here on purpose: OffGrid's Programs page checks home's version
before it builds one (Systems > Status > Programs > Mercury).

Asks for the system password with sudo (pkexec in the app).
"""
import json
import subprocess
import sys

import config as cp
import deps
import programs

IDS = {"connector": "connector", "reticulum": "reticulum", "pat": "app:pat", "wsjtx": "app:wsjtx",
       "js8call": "app:js8call", "gridtracker": "app:gridtracker", "hamlib": "apt:hamlib",
       "rigctl": "apt:hamlib", "meshchatx": "reticulum", "rnsd": "reticulum"}


def _rows(cfg):
    return {r["id"]: r for r in programs.check_all(cfg)}


def _argvs(kind, cfg, source=None):
    if kind.startswith("app:") and source:
        import app_pins
        cmd = app_pins.install_cmd(kind[4:], programs.HERE, source=source)
    else:
        cmd = programs.install_cmd(kind, cfg)
    need = [p for p in programs.install_needs(kind) if deps.installed(p) is False]
    out = ([["sudo", "apt-get", "install", "-y", *need]] if need else []) + [cmd]
    return [["sudo", *a[1:]] if a and a[0] == "pkexec" else a for a in out]


def _wanted(row):
    st = row.get("state")
    if st is not None:
        return st in ("missing", "older")
    return not row["here"]


def main(argv=None, cfg=None, run=subprocess.call, out=print):
    argv = list(sys.argv[1:] if argv is None else argv)
    cfg = cfg or cp.load_config()
    if not argv or argv[0] in ("-h", "--help"):
        out(__doc__.strip())
        return 0
    if argv[0] == "list":
        if "--json" in argv:
            out(json.dumps(programs.check_all(cfg), indent=1, default=str))
            return 0
        for r in programs.check_all(cfg):
            st = r.get("state") or ("here" if r["here"] else "missing")
            who = "Ubuntu's" if (r["install"] or "").startswith("apt:") else "OffGrid's"
            pin = f"  ({who}: {r['pin']})" if r.get("pin") else ""
            need = "" if r["needed"] else "  [not used: turned off]"
            out(f"{r['id']:<12} {st:<8} {r['detail'] or ''}{pin}{need}")
        return 0
    if argv[0] in ("check", "update"):
        import app_pins
        import app_updates
        keys = [IDS.get(a, "")[4:] for a in argv[1:]] or [k for k in app_pins.PINS]
        if any(k not in app_pins.PINS for k in keys):
            out("check / update: one of " + " ".join(app_pins.PINS))
            return 2
        if argv[0] == "update" and len(keys) != 1:
            out("update: one program at a time")
            return 2
        rc = 0
        for k in keys:
            _st, have = app_pins.state(k, cfg)
            try:
                rel = app_updates.latest(k)
            except app_updates.Unavailable as e:
                out(f"{k:<12} couldn't check: {e}")
                rc = 3
                continue
            how = app_updates.compare(k, have, rel["version"])
            word = {"newer": "UPDATE", "same": "up to date", "older": "ahead"}[how]
            out(f"{k:<12} {word:<10} here {have or '-'} · newest {rel['version']} ({rel['source']})")
            if argv[0] == "update":
                if how != "newer":
                    out(">> nothing to do")
                    return 0
                cmd = app_updates.update_cmd(k, programs.HERE, rel)
                cmd = ["sudo", *cmd[1:]] if cmd[0] == "pkexec" else cmd
                out("$ " + " ".join(cmd))
                return run(cmd)
        return rc
    if argv[0] != "install":
        out(f"unknown command: {argv[0]} -- try --help")
        return 2
    args, source = argv[1:], None
    if "--file" in args:
        i = args.index("--file")
        source = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
        if not source:
            out("--file needs the file's path")
            return 2
    rows = _rows(cfg)
    if args == ["--missing"]:
        kinds = []
        for r in rows.values():
            k = r["install"]
            if k and r["needed"] and not r["here"] and k != "mercury" and k not in kinds:
                kinds.append(k)
        if not kinds:
            out(">> nothing missing")
            return 0
    else:
        kinds = []
        for a in args:
            if a not in IDS:
                out(f"unknown program: {a} -- one of {' '.join(sorted(set(IDS) - {'rigctl', 'meshchatx', 'rnsd'}))}")
                return 2
            kinds.append(IDS[a])
    rc = 0
    for kind in kinds:
        row = next((r for r in rows.values() if r["install"] == kind), None)
        if row and not source and not _wanted(row) and "--missing" not in args:
            out(f">> {row['name']}: already OffGrid's version ({row.get('have') or row['detail']})")
            continue
        out(f"== {row['name'] if row else kind}")
        for a in _argvs(kind, cfg, source):
            out("$ " + " ".join(a))
            r = run(a)
            if r != 0:
                out(f"!! stopped (code {r})")
                rc = r
                break
    return rc


if __name__ == "__main__":
    sys.exit(main())
