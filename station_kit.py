"""
Station kit: one file from home (HBlinkX, or any OffGrid station) that sets
up a new field station -- home's callsign and public key, the other field
stations and their names, the security plan (as home exported it: signed,
and locked with a passphrase), comm plans, and shared settings.

    offgrid-station-kit/1   (JSON, saved as <HOME>-station-kit.ogkit)

    {"format": "offgrid-station-kit/1", "made": 1795300000,
     "home": {"call": "AG7JC", "name": "Home", "key": "offgrid-key:AG7JC:<base64>"},
     "stations": [{"call": "AG7JC-2", "name": "MSI"}, ...],
     "plan": "<the .fsp file's text, as exported>"       (optional),
     "comm_plans": [<offgrid-comm-plan/1>, ...]          (optional),
     "settings": <offgrid-settings/1>                    (optional; see settings_share),
     "mercury_keys": [{"call": "AG7JC", "pub": "<base64, 32 bytes>"}, ...]
                                                         (optional; Mercury encryption public keys,
                                                          see mercury_crypto -- never the private key)}

Nothing private is readable in it: the plan stays locked with its
passphrase, keys are public. It goes by USB or any file share -- not over
the air (the plan is private even locked).

On the new station: OffGrid's first-run setup (or Systems > Station >
Import station kit) shows home's key as six words to compare once, then
trusts it as master; the plan imports as "verified" because home signed it.
"""

import base64
import json
import os
import re
import tempfile
import time

import comm_plans
import fsp
import keys
import settings_share

FORMAT = "offgrid-station-kit/1"
EXT = ".ogkit"
CALL_RE = re.compile(r"^[A-Z0-9]{3,10}(-[0-9]{1,2})?$")


class Bad(ValueError):
    pass


def _call(c):
    c = str(c or "").strip().upper()
    if not CALL_RE.match(c):
        raise Bad(f"not a callsign: {c!r}")
    return c


def build(home_call, home_pub, stations, plan_text=None, comm_plan_list=None, settings=None, home_name="Home",
          mercury_keys=None):
    """The kit (a dict). stations: [(call, name)]. plan_text: an exported
    .fsp file's text. home_pub: base64 or a .pub line. mercury_keys:
    [(call, 32-byte public key)] for Mercury's encryption."""
    call = _call(home_call)
    pub = keys.read_pub_file(home_pub)[1] if str(home_pub).startswith("offgrid-key:") else keys.clean_pub(home_pub)
    kit = {"format": FORMAT, "made": int(time.time()),
           "home": {"call": call, "name": str(home_name or "Home")[:40], "key": keys.pub_file_text(call, pub).strip()},
           "stations": [{"call": _call(c), "name": str(n or "")[:40]} for c, n in stations]}
    if plan_text:
        kit["plan"] = plan_text if isinstance(plan_text, str) else json.dumps(plan_text)
    if comm_plan_list:
        kit["comm_plans"] = [comm_plans.validate(p) for p in comm_plan_list]
    if settings:
        kit["settings"] = settings
    if mercury_keys:
        kit["mercury_keys"] = [{"call": _call(c), "pub": base64.b64encode(bytes(p)).decode()}
                               for c, p in mercury_keys if len(bytes(p)) == 32]
    return kit


def dumps(kit):
    return json.dumps(kit, indent=1, ensure_ascii=False)


def file_name(kit):
    return f"{kit['home']['call']}-station-kit{EXT}"


def loads(text):
    """Read and check a kit. Raises Bad."""
    try:
        k = json.loads(text)
    except ValueError:
        raise Bad("not a station kit (not JSON)")
    if not isinstance(k, dict) or k.get("format") != FORMAT or not isinstance(k.get("home"), dict):
        raise Bad("not an OffGrid station kit")
    h = k["home"]
    h["call"] = _call(h.get("call"))
    try:
        kcall, pub = keys.read_pub_file(h.get("key") or "")
    except (ValueError, keys.KeyError_):
        raise Bad("home's key in the kit is unreadable")
    if kcall.upper() != h["call"]:
        raise Bad(f"the key in the kit is for {kcall}, not {h['call']}")
    h["pub"] = pub
    h["name"] = str(h.get("name") or "Home")[:40]
    st = []
    for s in k.get("stations") or []:
        if isinstance(s, dict):
            st.append({"call": _call(s.get("call")), "name": str(s.get("name") or "")[:40]})
    k["stations"] = st
    if k.get("plan") is not None and not isinstance(k["plan"], str):
        raise Bad("the plan in the kit isn't a plan file")
    cps = []
    for p in k.get("comm_plans") or []:
        try:
            cps.append(comm_plans.validate(p))
        except (ValueError, TypeError):
            continue
    k["comm_plans"] = cps
    if k.get("settings") is not None:
        try:
            k["settings"] = settings_share.loads(json.dumps(k["settings"]))
        except settings_share.Bad as e:
            raise Bad(f"the settings in the kit: {e}")
    mk = []
    for e in k.get("mercury_keys") or []:
        try:
            pub = base64.b64decode(e["pub"], validate=True)
            if len(pub) == 32:
                mk.append({"call": _call(e["call"]), "pub": pub})
        except (KeyError, TypeError, ValueError, Bad):
            continue
    k["mercury_keys"] = mk
    return k


def describe(k):
    """One line per part, for the import screen."""
    out = [f"Home: {k['home']['call']} ({k['home']['name']})"]
    if k["stations"]:
        out.append("Stations: " + ", ".join(f"{s['call']}" + (f" ({s['name']})" if s["name"] else "")
                                           for s in k["stations"]))
    if k.get("plan"):
        locked = '"offgrid-sealed/' in k["plan"][:200]
        out.append("Security plan" + (" (locked -- you'll need its passphrase)" if locked else ""))
    if k["comm_plans"]:
        out.append("Comm plans: " + ", ".join(p["name"] for p in k["comm_plans"]))
    if k.get("settings"):
        out.append("Settings: " + ", ".join(sorted(k["settings"]["parts"])))
    if k.get("mercury_keys"):
        import mercury_crypto
        out.append("Encryption keys: " + ", ".join(f"{e['call']} ({mercury_crypto.fingerprint(e['pub'])})"
                                                   for e in k["mercury_keys"]))
    return out


def home_words(k):
    return keys.fingerprint(k["home"]["pub"])


def trust_home(k, d=None):
    """After the six words were compared: trust home's key as master."""
    keys.trust(k["home"]["call"], k["home"]["pub"], "master",
               f"station kit, words checked {time.strftime('%Y-%m-%d')}", d=d)


def apply(k, cfg, my_call, plans_dir=None, key_dir=None, trusted=False):
    """Home, stations, names, comm plans and settings into cfg. Returns
    (changed config keys, notes). The plan is separate: apply_plan().
    trusted: the person compared home's six words (trust_home) -- only then are the
    kit's Mercury keys added as peers (Dec 27, asked by the HBlinkX chat)."""
    my = _call(my_call)
    mc = cfg.setdefault("mercury", {})
    home = k["home"]["call"]
    mc["peers"] = [home]
    calls = [s["call"] for s in k["stations"] if s["call"] != home]
    if my not in calls:
        calls.append(my)
    mc["field_stations"] = calls
    names = dict(mc.get("station_names") or {})
    names[home] = names.get(home) or k["home"]["name"]
    for s in k["stations"]:
        if s["name"]:
            names[s["call"]] = s["name"]
    mc["station_names"] = names
    changed, notes = {"mercury"}, [f"home {home}, stations {', '.join(calls)}"]
    for p in k["comm_plans"]:
        comm_plans.save(p, d=plans_dir)
        notes.append(f"comm plan {p['name']}")
    if k.get("settings"):
        parts = [p for p in k["settings"]["parts"] if p != "stations"]     # the kit's own list wins
        merc = k["settings"]["parts"].get("mercury")
        if isinstance(merc, dict) and merc.get("ini"):
            # Dec 29: mercury.ini levels (tx_gain_db...) belong to this station's radio and sound
            # card -- home's FT-991A level would undo the tablet's TX-500MP -13. Never from a kit.
            k["settings"]["parts"]["mercury"] = {x: y for x, y in merc.items() if x != "ini"}
            notes_ini = ["Mercury audio levels in the kit not used: each station sets its own (Set drive)"]
        else:
            notes_ini = []
        ch, n2, _need = settings_share.apply(k["settings"], cfg, parts)
        changed |= set(ch)
        notes += n2 + notes_ini
    if k.get("mercury_keys") and not trusted:
        notes.append("encryption keys in the kit not added: home's words weren't compared")
    elif k.get("mercury_keys"):
        import mercury_crypto           # trusted with the kit (home's words were compared); never our own call
        added = []
        for e in k["mercury_keys"]:
            if e["call"] != my:
                mercury_crypto.add_peer(e["call"], e["pub"], d=key_dir)
                added.append(e["call"])
        if added:
            notes.append("encryption keys: " + ", ".join(added))
    return sorted(changed), notes


def apply_plan(k, passphrase=None, my_call="", my_pub="", d=None):
    """Import the kit's plan and make it the active one. Raises
    fsp.NeedPassphrase / ValueError; refuses one home didn't sign."""
    fd, path = tempfile.mkstemp(suffix=".fsp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(k["plan"])
        plan, env = fsp.read_file(path, passphrase)
    finally:
        os.unlink(path)
    v = fsp.verdict(plan, env, my_call, my_pub, d=d)
    if v["state"] not in ("verified", "mine"):
        raise ValueError(f"the plan in the kit isn't signed by a key you trust ({v['text']})")
    saved = fsp.use(plan, d=d)
    fsp.save_state(fsp.switch_active(fsp.load_state(), saved["_id"]))
    keys.trust_from_plan(saved, v["call"])
    return saved
