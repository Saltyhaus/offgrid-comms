"""Is this station's key the one home trusts?

The security plan home signs lists each station's key. After any restore --
OffGrid's backup, Console's, a Timeshift snapshot -- an older copy can bring
back an older station key than the plan has. Home then won't trust this
station, and nothing says why. (Dec 30: three complete backups, any of which
can go back over the others.)

check(call, pub, plans) -> None when it's fine or can't tell (no plan lists
this call), else {"plan", "plan_pub", "my_pub", "plan_words", "my_words"}.
Checked at every start; warned about once per key pair, and always shown in
Systems > Station > Check this computer.
"""
import json
from pathlib import Path

import config as cp
import keys

SEEN = Path(cp.CONFIG_DIR) / "key-check-seen.json"


def check(call, pub, plans):
    call = (call or "").upper()
    base = call.split("-")[0]
    if not call or not pub:
        return None
    for plan in plans or []:
        for k in plan.get("keys") or []:
            if (k.get("call") or "").upper() != call:
                continue
            try:
                theirs, mine = keys.clean_pub(k.get("pub")), keys.clean_pub(pub)
            except keys.KeyError_:
                continue
            if theirs == mine:
                return None
            return {"plan": plan.get("name") or plan.get("_id") or "the plan", "plan_pub": theirs, "my_pub": mine,
                    "plan_words": keys.fingerprint(theirs), "my_words": keys.fingerprint(mine),
                    "base": base}
    return None


def asides(root=None):
    """Folders a restore set aside (newest first): where the other key may be."""
    root = Path(root or cp.CONFIG_DIR)
    try:
        return sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith(("before-restore-",
                                                                                     "before-reset-"))),
                      key=lambda p: p.name, reverse=True)
    except OSError:
        return []


def aside_has_plan_key(res, root=None):
    """The set-aside folder whose station key is the plan's, if one is."""
    for d in asides(root):
        try:
            if keys.station_pub(d=d / "keys", create=False) == res["plan_pub"]:
                return d
        except Exception:                          # noqa: BLE001 -- only a hint
            continue
    return None


def new_to_warn(res, path=None):
    """True once per (this key, the plan's key): the start-up warning isn't repeated."""
    p = Path(path or SEEN)
    tag = res["my_pub"][:16] + ":" + res["plan_pub"][:16]
    try:
        seen = json.loads(p.read_text())
    except (OSError, ValueError):
        seen = []
    if tag in seen:
        return False
    try:
        p.write_text(json.dumps((seen + [tag])[-20:]))
    except OSError:
        pass
    return True


def text(res, aside=None):
    """(title, body) for the warning."""
    body = (f"This computer's station key isn't the one in {res['plan']}, which home signed. Home won't trust "
            f"this station's messages or keys until they match.\n\n"
            f"This station:  {res['my_words']}\nThe plan:      {res['plan_words']}\n\n"
            "Usually an older backup came back over a newer one -- OffGrid's, Console's or a Timeshift "
            "snapshot. Restore the newer OffGrid backup (Systems > Station > Restore…).")
    if aside:
        body += f"\n\nThe key the plan has is in {aside} -- set aside by the last restore."
    body += ("\n\nIf this station really has a new key, home needs it: send home this station's key file "
             "(by USB) and import a new kit.")
    return "Station key doesn't match the plan", body
