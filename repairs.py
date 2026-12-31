"""
One-time repairs for things an older version left behind.

undo_test_plan(): up to patch 63, update.sh ran the tests against this
computer's own folders, and the station-kit test left a "Club Plan" (an
ARES-style test plan) there, made it the active plan, and trusted its
throw-away test key as AG7JC. Every update did it again. This finds exactly
that leftover -- the test's plan, signed by a key that was only ever
trusted by the test -- removes it, puts AG7JC's real key back from your own
plans, and makes your plan active again.
"""

import json
import os
from pathlib import Path

import fsp
import keys

TEST_HOWS = ("station kit, words checked", "plan Club Plan v")


def _is_test_plan(p):
    ks = p.get("keys") or []
    return (p.get("name") == "Club Plan" and (p.get("scale") or {}).get("preset") == "ares"
            and len(ks) == 1 and ks[0]["call"] == "AG7JC" and ks[0]["role"] == "master")


def undo_test_plan(log=print, fsp_dir=None, state_path=None, keys_dir=None):
    plans = fsp.load_all(fsp_dir)
    bad = [p for p in plans if _is_test_plan(p)]
    if not bad:
        return False
    test_pubs = {p["keys"][0]["pub"] for p in bad}
    t = keys.trusted(keys_dir)
    cur = t.get("AG7JC")
    # only touch AG7JC's trust if it IS the test key and got there through the test
    trust_was_test = bool(cur and cur["pub"] in test_pubs and str(cur.get("how", "")).startswith(TEST_HOWS))
    for p in bad:
        try:
            os.unlink(p["_file"])
        except OSError:
            pass
    keep = [p for p in plans if p not in bad]
    restored = ""
    if trust_was_test:
        real = None
        for p in sorted(keep, key=lambda p: -Path(p["_file"]).stat().st_mtime):
            k = next((k for k in p.get("keys") or [] if k["call"] == "AG7JC" and k["pub"] not in test_pubs), None)
            if k:
                real = (k, p)
                break
        if real:
            k, p = real
            keys.trust("AG7JC", k["pub"], k["role"], f"restored from plan {p['name']} (after the test-plan fix)",
                       d=keys_dir)
            restored = f"AG7JC's key restored from {p['name']}"
        else:
            keys.forget("AG7JC", d=keys_dir)
            restored = "AG7JC's test key removed -- add home's key again (Plans > Keys, or a station kit)"
    st = fsp.load_state(state_path)
    if st.get("active") in {p["_id"] for p in bad} or st.get("active") not in {p["_id"] for p in keep}:
        st["active"] = (max(keep, key=lambda p: Path(p["_file"]).stat().st_mtime)["_id"] if keep else "")
        fsp.save_state(st, state_path)
    log(f"[repair] removed the test 'Club Plan' left by older updates"
        + (f"; {restored}" if restored else "")
        + (f"; active plan: {next((p['name'] for p in keep if p['_id'] == st['active']), 'none')}"))
    return True
