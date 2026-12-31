"""
SWR while transmitting, on a TX-500MP (Dec 26).

AG7JC-3's MP answers CAT cleanly while Mercury transmits (0.05 s), and its
SWR meter (RM1) reads during normal transmit: 0 on the tuned antenna, 10 on
a 4.6:1 one -- and its power folded back from ~15 to 2-7 on SM0. So while
Mercury is keyed, OffGrid reads RM; and SM0; about once a second (no extra
transmissions), shows it on the radio screen, keeps the worst reading of each
burst for the band, and says so once if it's high.

The meter has to be on SWR for RM; to read it: switched once per HF run
(the radio's own meter shows SWR then) and put back when HF stops. The
reads go through the same rigctld Mercury keys PTT on, so: one read in
flight at a time, never faster than READ_S, and none while Mercury isn't
transmitting.
"""
import threading
import time

import mp_field
import tx500
from radio_profile import CatError

READ_S = 0.5               # one RM;SM0; read at most this often while keyed (~0.1 s each)
ALERT_EVERY_S = 1800       # high-SWR toast at most this often per band
CLOCK_TRIES = 3            # clock set attempts per HF run before saying so


def bad(dots, cal=None):
    _text, q = tx500.swr_text(dots, cal)
    return q == "bad"


class Watcher:
    def __init__(self, w, opener=None, clock=time.monotonic, wall=time.time, run=None, idle=None, slow_opener=None):
        self.w = w
        self.open = opener or (lambda addr: tx500.TX500(addr, timeout=1))
        self.clock, self.wall = clock, wall
        self.run = run or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self._idle_fn = idle
        self.busy = False
        self.last = 0.0
        self.switched = None            # (radio, meter shown before) while we hold the meter on SWR
        self.burst = None               # {"radio", "hz", "max", "watts"} while keyed
        self.alerted = {}               # (radio, band) -> wall time
        self.live = None                # (dots, watts) of the last read, for the screen
        self.asked = set()              # (radio, dots) asked about this run
        self.on_new = None              # on_new(radio, band, dots, raw_power): a steady reading to match
        self.on_bad = None              # on_bad(radio, band, text): a transmission read bad SWR
        self.on_band = None             # on_band(radio, band): the dial moved to another band (HF on)
        self.volts = None               # (volts, when) of the last battery reading
        self.idle_at = 0.0              # when the battery was last read while idle
        self.low_warned = {}            # radio -> wall time of the last low-battery warning
        self.band = None
        self.clock_set = set()          # radios whose clock was set (or given up on) this HF run
        self.clock_tries = {}
        self.open_slow = slow_opener or (lambda addr: tx500.TX500(addr, timeout=3))

    # -------------------------------------------------------------- which radio

    def _radio(self):
        st = self.w.stack
        if not st.mercury_running:
            return None
        name = getattr(st, "rigctld_radio", None) or getattr(self.w, "_radio", None)
        rc = self.w.cfg["radios"].get(name or "") or {}
        if not tx500.is_mp(rc) or rc.get("swr_on_tx") is False:
            return None
        return name

    def _addr(self, radio):
        rc = self.w.cfg["radios"].get(radio) or {}
        return f"127.0.0.1:{rc.get('rigctld_port', 4532)}"

    # -------------------------------------------------------------- the tick (main thread, ~2/s)

    def tick(self, transmitting, hz=None):
        radio = self._radio()
        if radio is None:
            self._end_burst()
            if self.switched and not self.w.stack.mercury_running:
                self._put_meter_back()
            if not self.w.stack.mercury_running:
                self.clock_set.clear()
                self.clock_tries.clear()
                self.band = None
            return
        band = tx500.band_of(hz) if hz else None
        if band and band != self.band:
            old, self.band = self.band, band
            if old is not None and self.on_band:
                self.on_band(radio, band)
        if not transmitting:
            self._end_burst()
            now = self.clock()
            if not self.busy and (now - self.idle_at >= mp_field.IDLE_VOLTS_S or radio not in self.clock_set):
                self.busy, self.idle_at = True, now
                addr = self._addr(radio)
                self.run(lambda: self._read_idle(radio, addr))
            return
        if self.burst is None or self.burst["radio"] != radio:
            self.burst = {"radio": radio, "hz": hz, "max": None, "watts": None}
        if hz:
            self.burst["hz"] = hz
        now = self.clock()
        if self.busy or now - self.last < READ_S:
            return
        self.busy, self.last = True, now
        addr, first = self._addr(radio), self.switched is None
        self.run(lambda: self._read(radio, addr, first))

    # -------------------------------------------------------------- the read (worker thread)

    def _read(self, radio, addr, first):
        res, shown = None, None
        try:
            with self.open(addr) as r:
                if first:
                    shown, _d = r.meter_now()
                    if shown != "1":
                        r._try("RM1;RM;", "RM")
                a = r._try("RM;", "RM")
                dots = int(a[1:5]) if a and a[:1] == "1" and a[1:5].isdigit() else None
                res = (dots, r.out_raw(), tx500.volts(r._try("VL;")))
        except (CatError, OSError, ValueError):
            res = None
        self._idle(lambda: self._got(radio, res, first, shown))

    def _read_idle(self, radio, addr):
        """While HF runs and nothing transmits: the battery, and the clock once per HF run."""
        v, clock, err = None, None, None
        rc = self.w.cfg["radios"].get(radio) or {}
        try:
            with self.open(addr) as r:
                v = tx500.volts(r._try("VL;"))
        except (CatError, OSError, ValueError):
            pass
        if radio not in self.clock_set and rc.get("clock_auto", True):
            # Dec 27: the MP takes ~1.1 s to answer a set -- longer than the 1 s meter reads allow,
            # so 285's clock set timed out without a word
            try:
                with self.open_slow(addr) as r:
                    import datetime as dt
                    when = dt.datetime.now(dt.timezone.utc) if rc.get("clock_utc", True) else dt.datetime.now()
                    clock = r.set_clock(when)
            except (CatError, OSError, ValueError) as e:
                err = str(e) or type(e).__name__
        self._idle(lambda: self._got_idle(radio, v, clock, err, rc.get("clock_auto", True)))

    def _got_idle(self, radio, v, clock, err=None, auto=True):
        self.busy = False
        if radio not in self.clock_set:
            if clock or not auto:
                self.clock_set.add(radio)
                if clock:
                    self.w._log(f"[tx500] {radio}: clock set to {clock} as HF started")
            else:
                n = self.clock_tries.get(radio, 0) + 1
                self.clock_tries[radio] = n
                if n >= CLOCK_TRIES:
                    self.clock_set.add(radio)
                    self.w._log(f"[tx500] {radio}: couldn't set the clock ({err}) -- set it from the side panel")
        self._volts(radio, v, sag=False)

    def _volts(self, radio, v, sag):
        if v is None:
            return
        self.volts = (v, self.wall())
        rd = getattr(self.w, "rig_display", None)
        if rd is not None and hasattr(rd, "battery"):
            rd.battery(v, sag)
        rc = self.w.cfg["radios"].get(radio) or {}
        bad = mp_field.is_cut(rc, v) if sag else mp_field.is_low(rc, v)
        key = (radio, "tx" if sag else "idle")
        if not bad or self.wall() - self.low_warned.get(key, 0) <= mp_field.LOW_WARN_EVERY_S:
            return
        self.low_warned[key] = self.wall()
        if sag:
            line = (f"battery sagged to {v:.1f} V while transmitting -- under {mp_field.cut_volts(rc):g} V the "
                    "radio may drop out. Less power, or charge it.")
        else:
            line = f"battery low: {v:.1f} V (warning under {mp_field.low_volts(rc):g} V). Charge or change it soon."
        self.w._log(f"[tx500] {radio}: {line}")
        if hasattr(self.w, "toast"):
            self.w.toast(f"{radio} {line}")

    def _idle(self, fn):
        if self._idle_fn is not None:
            return self._idle_fn(fn)
        try:
            from gi.repository import GLib
            GLib.idle_add(lambda: (fn(), False)[1])
        except ImportError:                 # tests
            fn()

    # -------------------------------------------------------------- back on the main thread

    def _got(self, radio, res, first, shown):
        self.busy = False                   # first, whatever happens below: never stuck "busy"
        try:
            self._got_now(radio, res, first, shown)
        except Exception as e:              # noqa: BLE001 -- show it once, keep reading
            if not getattr(self, "_err", None):
                self._err = str(e)
                self.w._log(f"[tx500] {radio}: SWR/power reading not shown: {e}")

    def _got_now(self, radio, res, first, shown):
        if first:
            self.switched = (radio, shown)
            self.w._log(f"[tx500] {radio}: reading SWR and power while transmitting -- first read "
                        + ("got nothing (CAT didn't answer)" if res is None else
                           f"SWR {res[0] if res[0] is not None else '?'} dots, power {res[1]}")
                        + (f"; meter was {shown}, now SWR" if shown not in (None, "1") else ""))
        if res is None:
            return
        dots, raw = res[0], res[1]
        rc = self.w.cfg["radios"].get(radio) or {}
        if len(res) > 2 and res[2] is not None:
            b0 = self.burst
            if b0 is not None and b0["radio"] == radio:
                b0["vmin"] = res[2] if b0.get("vmin") is None else min(b0["vmin"], res[2])
            self._volts(radio, res[2], sag=True)
        watts = tx500.watts_estimate(raw, rc.get("pwr_cal")) if raw else None
        self.live = (dots, watts)
        b = self.burst
        if b is not None and b["radio"] == radio and dots is not None:
            b["max"] = dots if b["max"] is None else max(b["max"], dots)
            if watts and watts >= (b.get("watts") or 0):
                b["watts"], b["raw"] = watts, raw          # the burst's peak, not whatever was read last
            if dots == b.get("prev") and dots:
                b["steady"] = (dots, raw)              # the same twice running: worth matching
            b["prev"] = dots
        rd = getattr(self.w, "rig_display", None)
        if rd is not None and hasattr(rd, "swr_tx"):
            rd.swr_tx(dots, watts)

    def _end_burst(self):
        b, self.burst = self.burst, None
        rd = getattr(self.w, "rig_display", None)
        if rd is not None and hasattr(rd, "swr_tx") and self.live is not None:
            rd.swr_tx(None, None)
        self.live = None
        if not b or b["max"] is None:
            return
        rc = self.w.cfg["radios"].get(b["radio"])
        band = tx500.band_of(b["hz"])
        if rc is None or not band:
            return
        if b["max"] == 0 and not b["watts"]:
            # Dec 27: three 40 m bursts read 0 dots with no power -- with no RF out the SWR meter reads
            # 0 too, so that's no reading, not "≈1.0"
            self.w._log(f"[tx500] {b['radio']}: no power read on {band} m while transmitting -- SWR not kept"
                        " (drive or TX gain too low, or the burst too short to read)")
            return
        entry = {"dots": b["max"], "hz": b["hz"], "at": int(self.wall()), "watts": b["watts"]}
        if b.get("vmin") is not None:
            entry["volts"] = b["vmin"]                     # the lowest the battery read while keyed
        rc.setdefault("tx_swr", {})[band] = entry
        mp_field.record(rc, "tx", band, entry)
        try:
            import config as cfgmod
            cfgmod.save_config(self.w.cfg, changed=["radios"])
        except Exception:                  # noqa: BLE001 -- a reading is never worth an error
            pass
        text, _q = tx500.swr_text(b["max"], rc.get("swr_cal"))
        self.w._log(f"[tx500] {b['radio']}: SWR {text} ({b['max']} dots) on {band} m while transmitting"
                    + (f", {b['watts']:g} W" if b["watts"] else ""))
        st = b.get("steady")
        if st and str(st[0]) not in {str(k) for k in (rc.get("swr_cal") or {})} \
                and (b["radio"], st[0]) not in self.asked and self.on_new:
            self.asked.add((b["radio"], st[0]))
            self.on_new(b["radio"], band, st[0], b.get("raw") or st[1])   # power: the burst's peak
        key = (b["radio"], band)
        if bad(b["max"], rc.get("swr_cal")) and self.on_bad:
            self.on_bad(b["radio"], band, text)
        if bad(b["max"], rc.get("swr_cal")) and self.wall() - self.alerted.get(key, 0) > ALERT_EVERY_S:
            self.alerted[key] = self.wall()
            if hasattr(self.w, "toast") and not self.on_bad:
                self.w.toast(f"High SWR on {band} m while transmitting: {text}. The MP turns its power down "
                             f"-- check the antenna, or TUNE.")

    def _put_meter_back(self):
        radio, shown = self.switched
        self.switched = None
        if shown in (None, "1"):
            return
        addr = self._addr(radio)

        def work():
            try:
                with self.open(addr) as r:
                    r._try(f"RM{shown};RM;", "RM")
            except (CatError, OSError):
                pass
        self.run(work)
