"""
The Console theme's radio settings panel (slides in over the Radios page from
SETTINGS on the rig display): one radio's connection, audio, setups, what it
can do, and its radio check -- the things you touch now and then, one tap
from the radio instead of a trip to Systems.

Pure logic here; radio_settings_gtk.py draws it.
"""

# (label, where Hamlib lists it, its name there) -- what the rig display can show for a radio
ABILITIES = [
    ("Frequency", None, None), ("Mode", None, None),
    ("S-meter", "get_levels", "STRENGTH"), ("Power", "get_levels", "RFPOWER"),
    ("SWR", "get_levels", "SWR"), ("ALC", "get_levels", "ALC"),
    ("Preamp", "get_levels", "PREAMP"), ("ATT", "get_levels", "ATT"), ("AGC", "get_levels", "AGC"),
    ("NB", "get_funcs", "NB"), ("NR", "get_funcs", "NR"), ("Notch", "get_funcs", "ANF"),
    ("RIT", "rit", None), ("XIT", "xit", None), ("Split", "split", None),
]


def abilities(caps):
    """[(label, has_it)] from Hamlib's capabilities; None when Hamlib couldn't say."""
    if not caps:
        return None
    out = []
    for label, group, name in ABILITIES:
        if group is None:
            has = True
        elif name is None:
            has = bool(caps.get(group))
        else:
            has = name in (caps.get(group) or set())
        out.append((label, has))
    return out


def connection(rc, caps=None):
    """[(label, value)] for the connection section."""
    model = rc.get("hamlib_model")
    name = (caps or {}).get("model")
    import radio_iface
    return [("Rig model", f"{name} ({model})" if name else str(model or "not set")),
            ("Interface", radio_iface.summary(rc)),
            ("Port", rc.get("device") or "not set"),
            ("Speed", str(rc.get("baud") or "")),
            ("rigctld port", str(rc.get("rigctld_port", 4532)))]


def audio_lines(st, saved=None):
    """The audio section from tx_audio.state(): [(label, percent or None, note)]."""
    if not st or st.get("error"):
        why = (st or {}).get("error") or "no sound card picked"
        return [("Sound card", None, why)]
    rows = [("Sound card", None, st.get("card") or "")]
    tx = st.get("percent")
    note = ("muted" if st.get("muted") else
            ("saved level" if saved is not None and tx is not None and abs(int(saved) - int(tx)) <= 3 else
             (f"saved {saved}%" if saved is not None else "not saved yet")))
    rows.append(("TX level", tx, note))
    if st.get("rx_percent") is not None:
        rows.append(("RX level", st["rx_percent"], "muted" if st.get("rx_muted") else ""))
    return rows


def check_summary(items):
    bad = sum(1 for it in items if it.get("ok") is False)
    return "All good" if not bad else f"{bad} thing{'s' if bad != 1 else ''} to fix"
