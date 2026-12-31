"""
Reticulum over the VHF TNC (VHF on MESH): what MeshChatX should be set to for a 1200-baud
radio channel, and what EMCON holds back.

Learned on the Dec 16 dummy-load test (UV-PRO <-> TNC4):
- MeshChatX's background traffic (telemetry, the crawler) fills a 1200-baud channel unless
  its "limited bandwidth" mode is on.
- With "send failed messages to the propagation node" on and that node not reachable over
  the radio, one lost packet sends every later message to a node it can't reach, where they
  wait until MeshChatX restarts ("works for a few messages, then stops").

EMCON (his call, Dec 16): switching VHF to MESH announces once at EMCON 1, never above it.
At EMCON 2 with VHF on MESH nothing goes out by itself: MeshChatX's automatic announces
and the NomadNet node are held, and put back as they were at EMCON 1 or when VHF leaves
MESH. Taps still work. (EMCON 3-4 switch the TNC off altogether.)
"""

import re
import subprocess

HOLD_KEY = "mesh_hold"            # cfg[HOLD_KEY] = {"auto_announce_enabled": bool, "nomadnet": bool}
HASH = re.compile(r"<([0-9a-f]{32})>")


def known_paths(rnpath="rnpath", run=None):
    """Destination hashes this station has a route to (`rnpath -t`)."""
    run = run or subprocess.run
    try:
        out = run([rnpath, "-t"], capture_output=True, text=True, timeout=10).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return None
    got = set()
    for line in out.splitlines():
        m = HASH.search(line)
        if m:
            got.add(m.group(1))
    return got


def advice(conf, paths):
    """What to change in MeshChatX for the radio: [(id, text, {setting: value})]. paths: the
    hashes with a route, or None if unknown (then the propagation-node check is skipped)."""
    out = []
    if conf.get("limited_bandwidth_enabled") is not True:
        out.append(("limited",
                    "Limited bandwidth is off: MeshChatX's background traffic (telemetry, the crawler) "
                    "can fill a 1200-baud channel and your messages time out behind it.",
                    {"limited_bandwidth_enabled": True}))
    node = (conf.get("lxmf_preferred_propagation_node_destination_hash") or "").strip().lower()
    if conf.get("auto_send_failed_messages_to_propagation_node") and node and paths is not None \
            and node not in paths:
        out.append(("propagation",
                    f"Failed messages go to the propagation node {node[:8]}…, which this station has no "
                    "route to right now. One lost packet and later messages wait there until MeshChatX "
                    "restarts.",
                    {"auto_send_failed_messages_to_propagation_node": False}))
    return out


def want_hold(emcon_level, vhf_state):
    return vhf_state == "mesh" and int(emcon_level or 1) >= 2


def hold(api, cfg, nomadnet):
    """Hold back what goes out by itself, remembering in cfg what it changed. Safe to call
    again (e.g. once MeshChatX is up, or once it has its password): only does what isn't held
    yet. A NeedLogin goes up to the caller (it asks for the password) after the rest is done.
    -> [what it held now]"""
    from meshchatx_api import ApiError, NeedLogin
    rec, done = dict(cfg.get(HOLD_KEY) or {}), []
    if "nomadnet" not in rec:
        try:
            st = nomadnet.state()
        except Exception:
            st = {}
        rec["nomadnet"] = False
        if st.get("installed") and st.get("active"):
            ok, _m = nomadnet.stop()
            if ok:
                rec["nomadnet"] = True
                done.append("the NomadNet node")
    try:
        if "auto_announce_enabled" not in rec:
            try:
                if api.config().get("auto_announce_enabled"):
                    api.set_config(auto_announce_enabled=False)
                    rec["auto_announce_enabled"] = True
                    done.append("MeshChatX's automatic announces")
                else:
                    rec["auto_announce_enabled"] = False
            except NeedLogin:
                raise
            except ApiError:
                pass                               # not running: nothing announces; tried again once it's up
    finally:
        cfg[HOLD_KEY] = rec
    return done


def release(api, cfg, nomadnet):
    """Put back what hold() held. What can't be put back yet (MeshChatX not answering) stays
    remembered for next time; a NeedLogin goes up to the caller after the rest is done.
    -> [what it put back]"""
    from meshchatx_api import ApiError, NeedLogin
    rec, done = dict(cfg.get(HOLD_KEY) or {}), []
    if not rec:
        return []
    if rec.pop("nomadnet", False):
        nomadnet.start()
        done.append("the NomadNet node")
    try:
        if rec.get("auto_announce_enabled"):
            try:
                api.set_config(auto_announce_enabled=True)
                rec.pop("auto_announce_enabled")
                done.append("MeshChatX's automatic announces")
            except NeedLogin:
                raise
            except ApiError:
                pass
        else:
            rec.pop("auto_announce_enabled", None)
    finally:
        if rec:
            cfg[HOLD_KEY] = rec
        else:
            cfg.pop(HOLD_KEY, None)
    return done
