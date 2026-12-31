"""
What of the mesh (Reticulum) starts when OffGrid opens (Dec 20) -- and nothing with the computer.

Three switches, each "When OffGrid opens" on or off:
  rnsd       Reticulum itself; on by itself when MeshChatX or the node is on (they ride it)
  meshchatx  MeshChatX
  nomadnet   the NomadNet propagation node (nomadnet_svc: "offgrid" on, "button" off)

Saved as cfg["mesh"]["start"] = {"rnsd": bool, "meshchatx": bool}; the node keeps its own
cfg["nomadnet"]["start"]. The node's old third choice, "with the computer" (its systemd unit enabled,
so it ran at login), is retired: migrate() turns it into "when OffGrid opens" and disables the unit.
Radio software starts only from OffGrid.
"""

import nomadnet_svc as nn

DEFAULTS = {"rnsd": True, "meshchatx": False}       # rnsd always started with OffGrid before
NAMES = {"rnsd": "Reticulum (rnsd)", "meshchatx": "MeshChatX", "nomadnet": "Propagation node (NomadNet)"}


def _own(cfg):
    return (cfg.get("mesh") or {}).get("start") or {}


def wants(cfg, what, run=None):
    """Set to start when OffGrid opens?"""
    if what == "nomadnet":
        return nn.mode(cfg, run=run) in ("offgrid", "login")
    return bool(_own(cfg).get(what, DEFAULTS[what]))


def riders(cfg, run=None):
    """Which of MeshChatX / the node want rnsd at start."""
    return [w for w in ("meshchatx", "nomadnet") if wants(cfg, w, run=run)]


def rnsd_on_open(cfg, run=None):
    return wants(cfg, "rnsd") or bool(riders(cfg, run=run))


def set_wants(cfg, what, on, run=None):
    """-> (ok, message)."""
    if what == "nomadnet":
        return nn.set_mode(cfg, "offgrid" if on else "button", run=run)
    cfg.setdefault("mesh", {}).setdefault("start", {})[what] = bool(on)
    return True, ("starts when OffGrid opens" if on else "starts when you press Start")


def migrate(cfg, run=None):
    """The node set (or enabled by hand) to run with the computer: now 'when OffGrid opens', and its
    unit disabled so nothing starts at boot or login. -> a log line, or ''."""
    st = nn.state(run)
    if not st["installed"]:
        return ""
    saved = (cfg.get("nomadnet") or {}).get("start")
    if saved == "login" or st["enabled"]:
        ok, msg = nn.set_mode(cfg, "offgrid", run=run)
        if ok:
            return ("[mesh] propagation node: no longer starts with the computer -- it starts when OffGrid "
                    "opens (Setup > Mesh)")
        return f"[mesh] propagation node: couldn't stop it starting with the computer: {msg}"
    return ""
