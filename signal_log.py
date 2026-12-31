"""
Signal history: every HF contact (and every unanswered call) with the
band, time, SNR and speed, so you can see what works to home.

Fed from the connector/Mercury lines OffGrid already reads (link state,
"SN", "BITRATE"), and from Mercury's live status (mercury_status): how the
other station said it heard us (peer_snr), the fastest mode it could take
from us, and its dial error. One JSON line per contact in
~/.local/share/offgrid-comms/signal.jsonl, trimmed to the last 500.
"""

import json
import os
import re
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

PATH = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "offgrid-comms" / "signal.jsonl"
KEEP = 500

BANDS = [("160m", 1.8, 2.0), ("80m", 3.5, 4.0), ("60m", 5.3, 5.41), ("40m", 7.0, 7.3), ("30m", 10.1, 10.15),
         ("20m", 14.0, 14.35), ("17m", 18.068, 18.168), ("15m", 21.0, 21.45), ("12m", 24.89, 24.99),
         ("10m", 28.0, 29.7), ("6m", 50.0, 54.0)]


# Mercury's modes slowest to fastest (the BW2300/BW2750/BW500 ladders), to keep the best a peer reported
MODE_RANK = {m: i for i, m in enumerate(["MFSK500", "MFSK", "MFSK2K", "DATAC4", "PSK3", "DATAC15", "DATAC3", "DATAC1",
                                         "DATAN1", "DATAC17", "DATAC17W", "QAM16N1", "QAM16N2", "QAM16C2",
                                         "QAM16C2W", "QAM64C2", "QAM64C2W"])}


def band_of(hz):
    if not hz:
        return "?"
    mhz = hz / 1e6
    return next((name for name, lo, hi in BANDS if lo <= mhz <= hi), f"{mhz:.3f} MHz")


class SignalLog:
    def __init__(self, mycall="", path=None):
        self.mycall = (mycall or "").upper()
        self.path = Path(path or PATH)
        self.cur = None
        self.freq = 0

    # --- feeding -----------------------------------------------------------

    def on_state(self, state, text, now=None):
        """Link state from hf_mail.link_state_from_line. Returns the record
        written when a contact or a call attempt ends, else None."""
        now = time.time() if now is None else now
        if state == "connected":
            calls = re.findall(r"[A-Z0-9]{3,10}(?:-\d{1,2})?", text.upper().replace("CONNECTED", ""))
            peer = next((c for c in calls if c != self.mycall), calls[0] if calls else "?")
            self.cur = {"t": now, "peer": peer, "freq": self.freq, "snr": [], "bps": [], "peer_snr": [], "foff": []}
            return None
        if state == "failed" and self.cur is None:
            m = re.search(r"NO ANSWER (\S+)", text)
            if m:
                return self._write({"t": now, "peer": m.group(1), "freq": self.freq, "result": "no answer"})
            return None
        if state in ("idle", "off", "failed") and self.cur is not None:
            c, self.cur = self.cur, None
            rec = {"t": c["t"], "dur": round(now - c["t"]), "peer": c["peer"], "freq": c["freq"] or self.freq,
                   "result": "contact"}
            if c["snr"]:
                rec["snr"] = round(statistics.median(c["snr"]), 1)
                rec["snr_best"] = max(c["snr"])
            if c["bps"]:
                rec["bps"] = max(c["bps"])
            if c.get("peer_snr"):                    # how they heard us (Mercury 1.9.28's status)
                rec["peer_snr"] = round(statistics.median(c["peer_snr"]), 1)
                rec["peer_snr_low"] = min(c["peer_snr"])
            if c.get("peer_mode"):
                rec["peer_mode"] = c["peer_mode"]
            if c.get("foff"):
                rec["foff"] = round(statistics.median(c["foff"]))
            if c.get("crypto"):
                rec["encrypted"] = c["crypto"] == "enc"     # only when encryption was on: off says nothing
            return self._write(rec)
        return None

    def on_activity(self, kind, value):
        if self.cur is not None and kind in ("snr", "bps", "peer_snr", "foff"):
            self.cur.setdefault(kind, []).append(value)
        elif self.cur is not None and kind == "peer_mode" and value:
            best = self.cur.get("peer_mode")              # the fastest they said they could take
            if best is None or MODE_RANK.get(value, -1) >= MODE_RANK.get(best, -1):
                self.cur["peer_mode"] = value
        elif self.cur is not None and kind == "crypto" and value in ("enc", "clear"):
            self.cur["crypto"] = value              # Mercury's ENCRYPTED / UNENCRYPTED LINK

    def enc_windows(self, now=None, records=None):
        """(start, end) of every encrypted link in the log, plus the one going now."""
        now = time.time() if now is None else now
        wins = enc_windows(self.records() if records is None else records)
        if self.cur is not None and self.cur.get("crypto") == "enc":
            wins.append((self.cur["t"], now))
        return wins

    def set_freq(self, hz):
        self.freq = int(hz or 0)
        if self.cur is not None and not self.cur["freq"]:
            self.cur["freq"] = self.freq

    # --- storage -----------------------------------------------------------

    def _write(self, rec):
        rec["band"] = band_of(rec.get("freq"))
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a") as f:
                f.write(json.dumps(rec) + "\n")
            lines = self.path.read_text().splitlines()
            if len(lines) > KEEP + 100:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text("\n".join(lines[-KEEP:]) + "\n")
                os.replace(tmp, self.path)
        except OSError:
            pass
        return rec

    def records(self, peer=None, limit=KEEP):
        try:
            lines = self.path.read_text().splitlines()[-limit:]
        except OSError:
            return []
        out = []
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if peer is None or r.get("peer", "").upper() == peer.upper():
                out.append(r)
        return out


# a message is "encrypted" when it arrived (or its delivery was noticed) during an encrypted
# link: the mail file's time is when OffGrid saw it, a little after the bytes came in
ENC_SLACK = 120


def enc_windows(records):
    """[(start, end)] of the encrypted contacts in these records."""
    return [(r["t"], r["t"] + (r.get("dur") or 0)) for r in records
            if r.get("encrypted") and r.get("result") == "contact" and "t" in r]


def in_windows(t, wins, slack=ENC_SLACK):
    """Was time t (epoch seconds) during one of these encrypted links?"""
    return t is not None and any(a - 5 <= t <= b + slack for a, b in wins)


def summary(records):
    """[(band, text)] best first: how often calls got through, typical SNR,
    top speed, and the UTC hours that worked best."""
    by = {}
    for r in records:
        by.setdefault(r.get("band", "?"), []).append(r)
    rows = []
    for band, rs in by.items():
        ok = [r for r in rs if r.get("result") == "contact"]
        rate = len(ok) / len(rs)
        snrs = [r["snr"] for r in ok if "snr" in r]
        theirs = [r["peer_snr"] for r in ok if "peer_snr" in r]
        bps = [r["bps"] for r in ok if "bps" in r]
        hours = {}
        for r in ok:
            h = datetime.fromtimestamp(r["t"], timezone.utc).hour
            hours.setdefault(h, []).append(r.get("bps", 0))
        best_h = sorted(hours, key=lambda h: (-statistics.mean(hours[h]), h))[:2]
        parts = [f"{len(ok)}/{len(rs)} got through"]
        if snrs and theirs:
            parts.append(f"hear {statistics.median(snrs):+.0f} / heard {statistics.median(theirs):+.0f} dB")
        elif snrs:
            parts.append(f"SNR {statistics.median(snrs):+.0f} dB")
        if bps:
            parts.append(f"up to {max(bps)} bps")
        if best_h:
            parts.append("best " + ", ".join(f"{h:02d}z" for h in sorted(best_h)))
        enc = sum(1 for r in ok if r.get("encrypted"))
        if enc:
            parts.append(f"{enc} encrypted")
        rows.append((band, " · ".join(parts), rate, max(bps) if bps else 0))
    rows.sort(key=lambda x: (-x[2], -x[3]))
    return [(b, t) for b, t, _r, _m in rows]


def last_contact(records):
    ok = [r for r in records if r.get("result") == "contact"]
    if not ok:
        return None
    r = max(ok, key=lambda r: r.get("t", 0))
    when = datetime.fromtimestamp(r["t"]).strftime("%a %H:%M")
    bits = [f"{r.get('peer', '?')} on {r.get('band', '?')}", when]
    if "snr" in r and "peer_snr" in r:
        bits.append(f"hear {r['snr']:+.0f} / heard {r['peer_snr']:+.0f} dB")
    elif "snr" in r:
        bits.append(f"SNR {r['snr']:+.0f} dB")
    if "bps" in r:
        bits.append(f"{r['bps']} bps")
    if r.get("foff") is not None and abs(r["foff"]) >= 25:
        bits.append(f"their dial {r['foff']:+d} Hz off")
    if r.get("encrypted"):
        bits.append("ENC")
    return " · ".join(bits)
