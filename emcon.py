"""
EMCON -- how much this station transmits. Separate from any alert level
(the FSP's MARSEC); a rule may tie them, nothing here does.

  1 Routine    as normal
  2 Essential  nothing goes on the air by itself: no automatic mail
               resume, no Reticulum on HF (it beacons); VHF on MESH: no
               automatic MeshChatX announces, the NomadNet node waits
  3 Silence    only on a tap: mail is held in the outbox, "Send now"
               sends it in one session and OffGrid goes quiet again; the
               the VHF TNC is off (Reticulum announces)
  4 Blackout   OffGrid transmits nothing: HF off, Pat off, the radio isn't
               lent, the TNC is off; mail waits

Receive is never blocked -- only what OffGrid itself starts.
"""

LEVELS = {
    1: ("Routine", "As normal."),
    2: ("Essential", "Nothing goes on the air by itself. No automatic mail resume, no Reticulum on HF; "
                     "with VHF on MESH, no automatic announces and the NomadNet node waits."),
    3: ("Silence", "Only on a tap. Mail waits in the outbox; Send now sends it in one session, then quiet. "
                   "VHF TNC off."),
    4: ("Blackout", "OffGrid transmits nothing. HF, Pat, other apps and the TNC are off; mail waits."),
}

DEFAULT_NAMES = [LEVELS[n][0] for n in (1, 2, 3, 4)]
_names = list(DEFAULT_NAMES)


def set_names(names=None):
    """The active security plan may call the levels something else; what
    each level stops stays fixed (it's about safety and the law, not words)."""
    global _names
    _names = list(names) if names and len(names) == 4 else list(DEFAULT_NAMES)


def name(level):
    return _names[min(max(int(level or 1), 1), 4) - 1]


# what each thing needs: the highest EMCON it may still run at
LIMITS = {
    "auto_resume": 1,      # mail resuming by itself after Pause mail
    "reticulum_hf": 1,     # modem73 on HF
    "mail_auto": 2,        # the connector calling home whenever mail is queued
    "tnc": 2,              # KISS TNC (Reticulum announces)
    "mail_manual": 3,      # Send now / Check mail
    "pat": 3,              # Pat on the radio, by hand
    "other_apps": 3,       # WSJT-X / JS8Call, by hand
    "hf": 3,               # anything on the HF radio at all
    "net_send": 3,         # a Net line or I'm here, always by hand
}


def allows(level, what):
    return int(level or 1) <= LIMITS[what]


def label(level):
    n = min(max(int(level or 1), 1), 4)
    return f"EMCON {n} · {name(n)}"


def blocked_text(level, what):
    names = {"reticulum_hf": "Reticulum on HF", "mail_manual": "Sending mail", "pat": "Pat on the radio",
             "other_apps": "Lending the radio", "hf": "The HF radio", "tnc": "The TNC",
             "mail_auto": "Mail going out by itself", "auto_resume": "Mail resuming by itself",
             "net_send": "Sending on the Net"}
    return (f"{names.get(what, what)} is off at {label(level)}. "
            "Lower EMCON on the Radios page first.")
