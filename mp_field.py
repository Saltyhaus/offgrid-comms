"""
The TX-500MP in the field (Dec 27): what OffGrid keeps and decides about it,
apart from the screen.

  battery   VL while HF runs (every IDLE_VOLTS_S, and during each transmission,
            where it sags). The reading at rest is the charge: warned under the
            radio's low_volts (LOW_V). The lowest while keyed warns only under
            cut_volts (CUT_V), where the radio may drop out.
  antennas  the radio's antennas by name (rc["antennas"]) and which is on
            (rc["antenna"]); tune and transmit readings also go under
            rc["by_antenna"][antenna][band], so you can compare them.
  tune      offered on a band with no tune on this antenna in TUNE_FRESH_S, or
            whose last transmission read bad.
  hold      bad SWR on a transmission holds automatic mail until a tune, another
            antenna, or Resume (gtk side: hold_mail_swr).
  clock     set from this computer's clock when HF starts (rc["clock_auto"]).
  memories  a plan's HF nets written into channels from a starting number.
  checks    extra rows for CHECK on an MP.
"""
import time

import tx500

LOW_V = 11.0               # volts at rest: under this, a warning (Systems > Radio info changes it per radio)
CUT_V = 10.5               # volts while transmitting: under this the radio may drop out mid-transmission
                           # (Dec 27: AG7JC-3's MP read 12.2 V idle, 11.4 V keyed at ~7.5 W -- sag is normal)
IDLE_VOLTS_S = 30          # read the battery this often while HF runs and nothing transmits
TUNE_FRESH_S = 14 * 86400  # a tune on this band and antenna newer than this needs no offer
LOW_WARN_EVERY_S = 3600


# ------------------------------------------------------------------ antennas

def antennas(rc):
    return [a for a in (rc.get("antennas") or []) if str(a).strip()]


def antenna(rc):
    a = rc.get("antenna")
    return a if a in antennas(rc) else None


def add_antenna(rc, name):
    name = " ".join(str(name or "").split())[:24]
    if not name or name.lower() in {a.lower() for a in antennas(rc)}:
        return None
    rc.setdefault("antennas", []).append(name)
    if not antenna(rc):
        rc["antenna"] = name
    return name


def rename_antenna(rc, old, new):
    new = " ".join(str(new or "").split())[:24]
    if not new or old not in antennas(rc) or new.lower() in {a.lower() for a in antennas(rc) if a != old}:
        return False
    rc["antennas"] = [new if a == old else a for a in antennas(rc)]
    if rc.get("antenna") == old:
        rc["antenna"] = new
    ba = rc.get("by_antenna") or {}
    if old in ba:
        ba[new] = ba.pop(old)
    return True


def remove_antenna(rc, name):
    rc["antennas"] = [a for a in antennas(rc) if a != name]
    (rc.get("by_antenna") or {}).pop(name, None)
    if rc.get("antenna") == name:
        rc["antenna"] = antennas(rc)[0] if antennas(rc) else None


def record(rc, kind, band, entry):
    """A tune ("tune") or a transmission ("tx") on band, under the antenna that's on."""
    ant = antenna(rc)
    if not ant or not band:
        return
    rc.setdefault("by_antenna", {}).setdefault(ant, {}).setdefault(band, {})[kind] = dict(entry)


def for_antenna(rc, ant, band):
    return ((rc.get("by_antenna") or {}).get(ant) or {}).get(band) or {}


# ------------------------------------------------------------------ battery

def low_volts(rc):
    try:
        return float(rc.get("low_volts") or LOW_V)
    except (TypeError, ValueError):
        return LOW_V


def is_low(rc, volts):
    return volts is not None and volts < low_volts(rc)


def cut_volts(rc):
    try:
        return float(rc.get("cut_volts") or CUT_V)
    except (TypeError, ValueError):
        return CUT_V


def is_cut(rc, volts):
    return volts is not None and volts < cut_volts(rc)


def look(rc, idle, tx=None):
    """The tag's colour: by the reading at rest (amber within 0.3 V of the warning, red under it),
    red too when a transmission sagged under the cutting-out level."""
    if (idle is not None and idle < low_volts(rc)) or is_cut(rc, tx):
        return "lit-red"
    if idle is not None and idle < low_volts(rc) + 0.3:
        return "lit-amber"
    return "plain"


# ------------------------------------------------------------------ tune offers

def tune_reason(rc, band, now=None):
    """Why a tune is worth offering on band (with the antenna that's on), or None."""
    if not band:
        return None
    now = now or time.time()
    ant = antenna(rc)
    rec = for_antenna(rc, ant, band) if ant else {}
    tune = rec.get("tune") if ant else (rc.get("tune_log") or {}).get(band)
    tx = rec.get("tx") if ant else (rc.get("tx_swr") or {}).get(band)
    if tx and tx.get("dots") is not None and tx500.swr_text(tx["dots"], rc.get("swr_cal"))[1] == "bad" \
            and (not tune or tune.get("at", 0) < tx.get("at", 0)):
        return f"the last transmission on {band} m read SWR {tx500.swr_text(tx['dots'], rc.get('swr_cal'))[0]}"
    if not tune or now - tune.get("at", 0) > TUNE_FRESH_S:
        return f"no tune on {band} m" + (f" with the {ant}" if ant else "") + " lately"
    return None


# ------------------------------------------------------------------ memories from a plan

def plan_channels(plans, start=90, limit=10):
    """[(channel, hz, mode code, net name)] for the HF nets of the plans that are on, from channel
    start up, at most limit -- the TX-500's 0.5-56 MHz only, each frequency once."""
    out, seen = [], set()
    for p in plans or []:
        if not p.get("enabled"):
            continue
        for n in p.get("nets") or []:
            try:
                hz = int(round(float(n.get("freq_mhz")) * 1e6))
            except (TypeError, ValueError):
                continue
            if not tx500.HF_LOW <= hz <= tx500.HF_HIGH or hz in seen:
                continue
            mode = str(n.get("mode") or "").upper()
            code = tx500.MODE_CODE.get({"DATA": "DIG", "SSB": "USB" if hz >= 10e6 else "LSB"}.get(mode, mode),
                                       tx500.MODE_CODE["USB" if hz >= 10e6 else "LSB"])
            ch = start + len(out)
            if ch > max(tx500.CHANNELS) or len(out) >= limit:
                return out
            seen.add(hz)
            out.append((ch, hz, code, str(n.get("name") or "")))
    return out


# ------------------------------------------------------------------ CHECK

def checks(rc, st):
    """Rows for CHECK on an MP, from the side panel's last reading st (tx500.status) or None."""
    if not tx500.is_mp(rc):
        return []
    if not st:
        return [{"what": "TX-500MP", "ok": None, "detail": "open the radio's side panel once for its battery, "
                                                           "TUNE power and tuner"}]
    out = []
    v = st.get("volts")
    if v is not None:
        out.append({"what": "Battery", "ok": not is_low(rc, v),
                    "detail": f"{v:.1f} V" + (f" -- under {low_volts(rc):g} V: charge or change it"
                                              if is_low(rc, v) else "")})
    tp = st.get("tune")
    if tp is not None:
        out.append({"what": "TUNE power", "ok": tp > 0, "detail": f"{tp}%" + ("" if tp else " -- 0 is off: the "
                                                                                    "tuner can't tune")})
    atu = st.get("atu")
    if atu is not None:
        out.append({"what": "Tuner", "ok": bool(atu.get("on")),
                    "detail": "in" if atu.get("on") else "in bypass -- TUNE switches it in"})
    ant = antenna(rc)
    out.append({"what": "Antenna", "ok": None if ant else None,
                "detail": ant or "none named -- name yours in Systems > Radio info, for SWR per antenna"})
    return out
