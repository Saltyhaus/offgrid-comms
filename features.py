"""
Features you can switch on and off (Systems > Features), so a station can
start as just HF mail to home and grow. Off hides the feature; nothing
already received or saved is deleted, and switching it back on brings it
all back.

config.json:  "features": {"fsp": true, "plans": true, ...}
"""

# key: (title, what it is) -- in the order shown
FEATURES = {
    "fsp": ("Security plan", "Your plan's level banner, level and status on the Plan & Nets page, suggested EMCON"),
    "plans": ("Comm plans and PACE", "Nets with reminders (a regional net, ARES...), templates, your PACE list"),
    "attachments": ("Attachments", "Photos and small files in HF messages"),
    "direct": ("Direct calling", "Call other field stations straight, not only via home"),
    "relay": ("Relay", "Send through another field station when home or a direct call doesn't answer; "
                       "relay for others"),
    "outside": ("Email and text", "Email and text people through home"),
    "other_apps": ("Other apps", "Lend the radio to WS (WSJT-X), JS8Call, GridTracker"),
    "vhf": ("VHF / APRS", "The TNC, APRS chat (Messages > VHF), positions, the iGate"),
    "mesh": ("Mesh", "MeshChatX and Reticulum on the Radios page"),
    "uvpro_channels": ("UV-PRO channel editor", "Edit, import and export a UV-PRO's channel groups "
                                                "(Radios and TNCs > TNCs)"),
}
DEFAULTS = {k: True for k in FEATURES}

# Systems > Features > Preset: a starting point; the switches still say what's on
PRESETS = {
    "basic": ("Basic", "HF mail to home and your stations -- nothing else", set()),
    "field": ("Field", "Plus the security plan, comm plans, attachments, direct, relay, email/text and VHF",
              {"fsp", "plans", "attachments", "direct", "relay", "outside", "vhf", "uvpro_channels"}),
    "everything": ("Everything", "All of it", set(FEATURES)),
}


def preset_of(cfg):
    """Which preset the switches match now, or None (custom)."""
    now = {k for k in FEATURES if on(cfg, k)}
    return next((p for p, (_t, _d, keys) in PRESETS.items() if keys == now), None)


def apply_preset(cfg, preset):
    keys = PRESETS[preset][2]
    for k in FEATURES:
        set_on(cfg, k, k in keys)


def on(cfg, key):
    f = (cfg or {}).get("features") or {}
    return bool(f.get(key, DEFAULTS.get(key, True)))


def set_on(cfg, key, value):
    cfg.setdefault("features", dict(DEFAULTS))[key] = bool(value)
