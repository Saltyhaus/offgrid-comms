"""
The BTECH UV-PRO's own command protocol (the "Benshi" radios: UV-PRO, RadioOddity
GA-5WB / DB-50B, Vero VR-N76 / VR-N7500), so OffGrid can read the radio's frequency
and tune it -- over the same Bluetooth link its KISS TNC uses.

On that link the radio's command frames and KISS packets share the stream: KISS
frames start 0xC0, command frames are GAIA frames starting 0xFF 0x01
(tnc.kiss_and_gaia splits them). Layout, as published by the open benlink
project (Kyle Husmann, Apache-2.0) and used by tncd:

  GAIA frame   FF 01 flags n  <command group:16> <reply:1 command:15> <body: n bytes>  [checksum if flags&1]
  group 2 (BASIC):  GET_HT_STATUS 20, READ_SETTINGS 10, READ_RF_CH 13, WRITE_RF_CH 14
  settings     channel_a = bits 0-3 | bits 72-75 << 4, channel_b = bits 4-7 | 76-79 << 4,
               double_channel bits 10-11 (benlink's Settings)

Where the radio is: the channel in its SETTINGS (channel A), not the one in its
status -- the status keeps naming the last memory after you switch to VFO, while
settings channel A goes to 252, the VFO, whose record carries the dial frequency
(UV-PRO, Dec 15: memory 11 -> VFO 252 at 146.520, then 144.390).
  RF channel   25 bytes (27 with DMR): channel_id 8, tx_mod 2, tx_freq 30 (Hz), rx_mod 2,
               rx_freq 30, tx_tone 16, rx_tone 16, 12 flags, 4 pad, name 10 bytes

Tuning rewrites only the frequencies of the channel the radio is on, and only when
that channel is the radio's VFO (no name, id at or above VFO_MIN), simplex, and the
radio isn't in dual watch or transmitting -- the rules tncd uses, so a programmed
memory is never changed.
"""

import queue
import struct
import threading
import time

BASIC = 2
GET_HT_STATUS, READ_SETTINGS, READ_RF_CH, WRITE_RF_CH = 20, 10, 13, 14
READ_STATUS, REGISTER_NOTIFICATION, EVENT_NOTIFICATION, WRITE_SETTINGS = 5, 6, 9, 11
READ_BSS_SETTINGS, WRITE_BSS_SETTINGS, GET_POSITION = 33, 34, 76
# change notices (EVENT_NOTIFICATION body = type byte + the same bytes a read would give,
# without its status byte -- UV-PRO, Dec 16)
EV_STATUS, EV_CHANNEL, EV_SETTINGS, EV_BSS = 1, 5, 6, 11
BATTERY_PCT, BATTERY_MV = 4, 2                     # READ_STATUS types: percent; millivolts (8019 = 8.0 V)
POWER_HIGH_BIT, POWER_MED_BIT = 105, 110           # in an RF channel record: max power, medium power
SCAN_BIT, DUAL_BIT = 8, 10                         # in the settings: scan (1 bit), double_channel (2 bits)
OK = 0
VFO_MIN = 251             # channel ids from here up are the radio's VFOs (tncd's vfo_channel_min)
VFO_CH = 252              # where settings channel A points when the radio is on its VFO
RFCH_LEN, RFCH_DMR_LEN = 25, 27
TX_FREQ_BIT, RX_FREQ_BIT, NAME_BIT = 10, 42, 120


class Refused(Exception):
    pass


# ------------------------------------------------------------ frames

def message(cmd, body=b"", group=BASIC, reply=False):
    return struct.pack(">HH", group, (0x8000 if reply else 0) | (cmd & 0x7FFF)) + bytes(body)


def gaia(msg):
    """A command message in its GAIA frame (Bluetooth classic)."""
    return bytes([0xFF, 0x01, 0x00, len(msg) - 4]) + msg


def gaia_len(buf, i=0):
    """Total length of the GAIA frame at buf[i:], or None if it isn't all there yet."""
    if len(buf) - i < 4:
        return None
    n = 4 + 4 + buf[i + 3] + (1 if buf[i + 2] & 1 else 0)
    return n if len(buf) - i >= n else None


def parse(frame):
    """GAIA frame -> (group, cmd, is_reply, body)."""
    data = frame[4:4 + 4 + frame[3]]
    group, c = struct.unpack(">HH", data[:4])
    return group, c & 0x7FFF, bool(c & 0x8000), data[4:]


# ------------------------------------------------------------ bits

def _get(b, start, n):
    v = int.from_bytes(b, "big")
    return (v >> (len(b) * 8 - start - n)) & ((1 << n) - 1)


def _put(b, start, n, val):
    total = len(b) * 8
    v = int.from_bytes(b, "big")
    shift = total - start - n
    v = (v & ~(((1 << n) - 1) << shift)) | ((val & ((1 << n) - 1)) << shift)
    return v.to_bytes(len(b), "big")


def decode_status(body):
    """GET_HT_STATUS reply body -> dict (None if the radio said no)."""
    if not body or body[0] != OK:
        return None
    s = body[1:]
    out = {"power": bool(_get(s, 0, 1)), "tx": bool(_get(s, 1, 1)), "squelch_open": bool(_get(s, 2, 1)),
           "rx": bool(_get(s, 3, 1)), "dual": _get(s, 4, 2), "scan": bool(_get(s, 6, 1)),
           "fm_radio": bool(_get(s, 7, 1))}
    ch = _get(s, 8, 4)
    if len(s) >= 4:                                     # the extended status carries the upper bits
        ch |= _get(s, 26, 4) << 4
        out["rssi"] = round(_get(s, 16, 4) * 100 / 15)
        out["gps_lock"] = bool(_get(s, 12, 1))
        out["group"] = _get(s, 20, 6)                    # the channel group it's on (0-based; the radio shows 01-06)
    out["channel"] = ch
    return out


def decode_settings(body):
    """READ_SETTINGS reply body -> the channels A and B and dual watch (None if the radio said no)."""
    if not body or body[0] != OK or len(body) < 11:
        return None
    s = body[1:]
    return {"channel_a": _get(s, 0, 4) | (_get(s, 72, 4) << 4),
            "channel_b": _get(s, 4, 4) | (_get(s, 76, 4) << 4),
            "dual": _get(s, DUAL_BIT, 2), "scan": _get(s, SCAN_BIT, 1), "raw": bytes(s)}


def with_watch(raw, dual, scan):
    """The settings bytes with only dual watch and scan changed."""
    return _put(_put(bytes(raw), DUAL_BIT, 2, dual), SCAN_BIT, 1, scan)


def power_of(rec):
    """'H', 'M' or 'L' from an RF channel record."""
    return "H" if _get(rec, POWER_HIGH_BIT, 1) else "M" if _get(rec, POWER_MED_BIT, 1) else "L"


def with_power(rec, level):
    rec = _put(bytes(rec), POWER_HIGH_BIT, 1, 1 if level == "H" else 0)
    return _put(rec, POWER_MED_BIT, 1, 1 if level == "M" else 0)


def decode_channel(rec):
    """RF channel record -> dict, plus 'raw' (kept to write back unchanged but for the frequency)."""
    name = rec[NAME_BIT // 8:NAME_BIT // 8 + 10].split(b"\0")[0].decode("utf-8", "replace").strip()
    return {"id": _get(rec, 0, 8), "tx_hz": _get(rec, TX_FREQ_BIT, 30), "rx_hz": _get(rec, RX_FREQ_BIT, 30),
            "tx_mod": _get(rec, 8, 2), "rx_mod": _get(rec, 40, 2), "name": name,
            "power": power_of(rec) if len(rec) * 8 > POWER_MED_BIT else None, "raw": bytes(rec)}


# The radio's own location sharing (its BSS settings, Dec 16 probe): byte 3 is the
# interval in 10 s steps (0 = off, 36 = every 6 min) and the low nibble of byte 2 goes
# 8 with it; byte 1 bit 0x04 = APRS format (else Benshi's own BSS); bytes 38-39 the
# symbol, 40-45 the callsign (empty on his radio).
LOC_ON_DEFAULT = (0x08, 36)


def decode_bss(body):
    """READ_BSS_SETTINGS reply body -> dict (None if the radio said no)."""
    if not body or body[0] != OK or len(body) < 5:
        return None
    b = bytes(body[1:])

    def txt(i, n):
        return b[i:i + n].split(b"\0")[0].decode("ascii", "replace").strip() if len(b) >= i + n else ""
    return {"raw": b, "on": b[3] != 0, "every_s": b[3] * 10, "aprs": bool(b[1] & 0x04),
            "symbol": txt(38, 2), "call": txt(40, 6), "flag": b[2] & 0x0F}


def with_loc(raw, on, flag=LOC_ON_DEFAULT[0], every10=LOC_ON_DEFAULT[1]):
    """The BSS bytes with location sharing on (flag, interval) or off; nothing else touched."""
    b = bytearray(raw)
    b[2] = (b[2] & 0xF0) | ((flag & 0x0F) if on else 0)
    b[3] = (every10 & 0xFF) if on else 0
    return bytes(b)


def decode_position(body, now=None):
    """GET_POSITION reply body -> {lat, lon, alt_m, speed, heading, fix_time, acc, age_s} or None.
    Layout as HTCommander reads it (Apache-2.0): status, lat 24, lon 24 (signed, 1/30000 degree),
    alt, speed, heading 16 each, unix time 32, accuracy 16. The radio answers with its LAST fix
    even when it has none now (Dec 16: 20 minutes old, 'GPS locked' 0) -- age_s says how old."""
    if not body or body[0] != OK or len(body) < 7:
        return None

    def deg(raw):
        raw &= 0xFFFFFF
        if raw & 0x800000:
            raw -= 0x1000000
        return raw / 60.0 / 500.0
    out = {"lat": deg(int.from_bytes(body[1:4], "big")), "lon": deg(int.from_bytes(body[4:7], "big"))}
    if len(body) >= 13:
        out["alt_m"], out["speed"], out["heading"] = (int.from_bytes(body[i:i + 2], "big") for i in (7, 9, 11))
    if len(body) >= 17:
        t = int.from_bytes(body[13:17], "big")
        out["fix_time"] = t or None
        out["age_s"] = (now if now is not None else time.time()) - t if t else None
    if len(body) >= 19:
        out["acc"] = int.from_bytes(body[17:19], "big")
    if out["lat"] == 0 and out["lon"] == 0:
        return None
    return out


SET_REGION = 60


def with_channel(raw, slot):
    """Settings with channel A on SLOT of the group the radio is on (nothing else touched)."""
    raw = _put(bytes(raw), 0, 4, slot & 0x0F)
    return _put(raw, 72, 4, slot >> 4)


def is_vfo(ch, vfo_min=VFO_MIN):
    return bool(ch) and not ch["name"] and ch["id"] >= vfo_min


def retune(rec, hz):
    """The same record with both frequencies set to hz (nothing else touched)."""
    rec = _put(bytes(rec), TX_FREQ_BIT, 30, hz)
    return _put(rec, RX_FREQ_BIT, 30, hz)


def why_not(status, ch, vfo_min=VFO_MIN):
    """None when it's safe to retune this channel, else the reason (tncd's rules)."""
    if status is None:
        return "the radio didn't answer"
    if status["tx"]:
        return "the radio is transmitting"
    if status["dual"]:
        return "the radio is in dual watch -- turn it off to let OffGrid tune it"
    if ch is None:
        return "the radio didn't send its channel"
    if ch["name"] or ch["id"] < vfo_min:
        return (f"the radio is on a memory channel ({ch['name'] or ch['id']}) -- switch it to VFO "
                "and OffGrid will tune that, never a memory")
    if ch["tx_hz"] != ch["rx_hz"]:
        return "the VFO is set for a repeater (split) -- set it to simplex"
    return None


# ------------------------------------------------------------ talking to the radio

class UvPro:
    """Commands over a running KISS link (tnc.KissLink): it hands us the GAIA frames it
    pulls out of the stream (feed) and sends ours (send)."""

    def __init__(self, send, timeout=3.0, on_event=None):
        self._send = send
        self.timeout = timeout
        self.on_event = on_event          # change notices: on_event(type, body) on the reader thread
        self._q = queue.Queue()
        self._lock = threading.Lock()

    def feed(self, frame):
        try:
            group, c, reply, data = parse(frame)
        except (struct.error, IndexError):
            return
        if c == EVENT_NOTIFICATION and not reply and data:
            if self.on_event:
                try:
                    self.on_event(data[0], data[1:])
                except Exception:
                    pass
            return
        self._q.put((group, c, reply, data))

    # -- change notices and the rest of what the radio tells (Dec 16 probe)

    def notify(self, types=(EV_STATUS, EV_CHANNEL, EV_SETTINGS, EV_BSS)):
        """Ask the radio to say when these change (ends when the link closes)."""
        body = self.ask(REGISTER_NOTIFICATION, bytes(types))
        return bool(body) and body[0] in (OK, 5)        # the UV-PRO answers 05 and sends them anyway

    def battery(self):
        """(percent, volts) -- either may be None."""
        def one(t):
            b = self.ask(READ_STATUS, bytes([0, t]))
            if not b or b[0] != OK or len(b) < 4:
                return None
            return int.from_bytes(b[3:5], "big") if t == BATTERY_MV and len(b) >= 5 else b[3]
        pct, mv = one(BATTERY_PCT), one(BATTERY_MV)
        return pct, (round(mv / 1000, 2) if mv else None)

    def settings_full(self):
        return decode_settings(self.ask(READ_SETTINGS))

    def set_watch(self, dual, scan):
        """Dual watch and scan on or off, nothing else; read back to be sure. -> settings"""
        se = self.settings_full()
        if not se:
            raise Refused("the radio didn't send its settings")
        if se["dual"] == dual and se["scan"] == scan:
            return se
        body = self.ask(WRITE_SETTINGS, with_watch(se["raw"], dual, scan))
        if not body or body[0] != OK:
            raise Refused("the radio didn't take the change")
        got = self.settings_full()
        if not got or got["dual"] != dual or got["scan"] != scan:
            raise Refused("the radio reads back something else")
        return got

    def position(self):
        return decode_position(self.ask(GET_POSITION))

    def bss(self):
        return decode_bss(self.ask(READ_BSS_SETTINGS, b"\x02"))

    def set_bss(self, raw):
        """Write the radio's BSS settings back and read them back to be sure. -> decoded"""
        body = self.ask(WRITE_BSS_SETTINGS, bytes(raw))
        if not body or body[0] != OK:
            raise Refused("the radio didn't take the change")
        got = self.bss()
        if not got or got["raw"][:4] != bytes(raw)[:4]:
            raise Refused("the radio reads back something else")
        return got

    def set_power(self, level):
        """L / M / H on the VFO only -- a memory keeps the power it was programmed with."""
        st, ch = self.read()
        if st is None:
            raise Refused("the radio didn't answer")
        if st["tx"]:
            raise Refused("the radio is transmitting")
        if not is_vfo(ch):
            raise Refused("the radio is on a memory channel -- its power is set in the memory; "
                          "OffGrid only changes the VFO")
        if ch["power"] == level:
            return ch
        body = self.ask(WRITE_RF_CH, with_power(ch["raw"], level))
        if not body or body[0] != OK:
            raise Refused("the radio didn't take the power level")
        got = self.channel(ch["id"])
        if not got or got["power"] != level:
            raise Refused("the radio reads back a different power")
        return got

    def tune_net(self, rx_hz, tx_hz=None, tx_tone=0, rx_tone=0, wide=True, rx_only=False):
        """A net on the VFO: channel A onto the VFO if it's on a memory (memories are never
        changed), then the VFO set to the net -- receive, transmit (a repeater's input), tones,
        width. Power and the rest stay as the VFO had them. -> the VFO channel."""
        import uvpro_channels as uc
        st = self.status()
        if st is None:
            raise Refused("the radio didn't answer")
        if st["tx"]:
            raise Refused("the radio is transmitting")
        se = self.settings_full()
        if not se:
            raise Refused("the radio didn't send its settings")
        if se["channel_a"] != VFO_CH:
            body = self.ask(WRITE_SETTINGS, with_channel(se["raw"], VFO_CH))
            if not body or body[0] != OK:
                raise Refused("the radio wouldn't go to its VFO")
            got = self.settings_full()
            if not got or got["channel_a"] != VFO_CH:
                raise Refused("the radio stayed on its memory channel")
        cur = self.channel(VFO_CH)
        if not cur:
            raise Refused("the radio didn't send its VFO")
        base = bytes([VFO_CH]) + bytes(cur["raw"][1:uc.REC_LEN]) if len(cur["raw"]) >= uc.REC_LEN else None
        old = uc.decode(base) if base else None
        ch = dict(old or {"name": "", "power": "L", "scan": False, "talk_around": False, "emph_bypass": False,
                          "mute": False, "am": False})
        ch.update(rx_hz=int(rx_hz), tx_hz=int(tx_hz or rx_hz), tx_tone=int(tx_tone or 0), rx_tone=int(rx_tone or 0),
                  wide=bool(wide), rx_only=bool(rx_only), am=False)
        rec = uc.encode(ch, VFO_CH, base)
        if base and uc.same(base, rec):
            return cur
        body = self.ask(WRITE_RF_CH, rec)
        if not body or body[0] != OK:
            raise Refused("the radio didn't take the net's frequency")
        got = self.channel(VFO_CH)
        if not got or got["rx_hz"] != int(rx_hz) or got["tx_hz"] != int(tx_hz or rx_hz):
            raise Refused("the radio reads back a different frequency")
        return got

    def select(self, group, slot, rx_hz=None):
        """The radio onto memory SLOT of channel GROUP (0-based) -- a channel tagged APRS or MESH
        in the UV-PRO channel editor. RX_HZ: what the tag says is there; a different channel
        there means the layout changed, and it's refused. -> the channel."""
        st = self.status()
        if st is None:
            raise Refused("the radio didn't answer")
        if st["tx"]:
            raise Refused("the radio is transmitting")
        if st.get("group") != group:
            body = self.ask(SET_REGION, bytes([group]))
            if not body or body[0] != OK:
                raise Refused(f"the radio wouldn't go to group {group + 1:02d}")
            end = time.time() + 5
            while True:
                st = self.status()
                if st and st.get("group") == group:
                    break
                if time.time() > end:
                    raise Refused(f"the radio didn't show group {group + 1:02d}")
                time.sleep(0.3)
        ch = self.channel(slot)
        if not ch or not ch["rx_hz"]:
            raise Refused(f"group {group + 1:02d} channel {slot + 1} is empty -- tag the channel again in "
                          "UV-PRO channels")
        if rx_hz and ch["rx_hz"] != rx_hz:
            raise Refused(f"group {group + 1:02d} channel {slot + 1} is {ch['name'] or ''} {ch['rx_hz'] / 1e6:.4f} now, "
                          f"not {rx_hz / 1e6:.4f} -- the channels moved; tag it again in UV-PRO channels")
        se = self.settings_full()
        if not se:
            raise Refused("the radio didn't send its settings")
        if se["channel_a"] != slot:
            body = self.ask(WRITE_SETTINGS, with_channel(se["raw"], slot))
            if not body or body[0] != OK:
                raise Refused("the radio didn't take the channel")
            got = self.settings_full()
            if not got or got["channel_a"] != slot:
                raise Refused("the radio reads back a different channel")
        return ch

    def where(self):
        """What the radio is on, to put back later: {group, ch (channel A; VFO_CH for its VFO),
        vfo (the VFO's record, hex)} -- or None."""
        st, se = self.status(), self.settings_full()
        if not st or not se:
            return None
        vfo = self.ask(READ_RF_CH, bytes([VFO_CH]))
        return {"group": st.get("group"), "ch": se["channel_a"],
                "vfo": bytes(vfo[1:]).hex() if vfo and vfo[0] == OK and len(vfo) > 1 else None}

    def put_back(self, was):
        """The radio back to what where() saw: the VFO's own frequency, the group, memory channel or
        VFO. -> 'its VFO' / 'group 01 channel 11'. Raises Refused."""
        st = self.status()
        if st is None:
            raise Refused("the radio didn't answer")
        if st["tx"]:
            raise Refused("the radio is transmitting")
        if was.get("vfo"):
            raw = bytes.fromhex(was["vfo"])
            cur = self.ask(READ_RF_CH, bytes([VFO_CH]))
            if not cur or bytes(cur[1:]) != raw:
                body = self.ask(WRITE_RF_CH, raw)
                if not body or body[0] != OK:
                    raise Refused("the radio didn't take its VFO back")
        g = was.get("group")
        if g is not None and st.get("group") != g:
            body = self.ask(SET_REGION, bytes([g]))
            if not body or body[0] != OK:
                raise Refused(f"the radio wouldn't go back to group {g + 1:02d}")
            end = time.time() + 5
            while True:
                st = self.status()
                if st and st.get("group") == g:
                    break
                if time.time() > end:
                    raise Refused(f"the radio didn't show group {g + 1:02d}")
                time.sleep(0.3)
        se = self.settings_full()
        if not se:
            raise Refused("the radio didn't send its settings")
        ch = was["ch"]
        if se["channel_a"] != ch:
            body = self.ask(WRITE_SETTINGS, with_channel(se["raw"], ch))
            if not body or body[0] != OK:
                raise Refused("the radio didn't go back to its channel")
        return "its VFO" if ch == VFO_CH else f"group {(g or 0) + 1:02d} channel {ch + 1}"

    def ask(self, cmd, body=b""):
        with self._lock:
            while not self._q.empty():
                self._q.get_nowait()
            self._send(gaia(message(cmd, body)))
            end = time.time() + self.timeout
            while time.time() < end:
                try:
                    group, c, reply, data = self._q.get(timeout=max(0.05, end - time.time()))
                except queue.Empty:
                    break
                if group == BASIC and c == cmd and reply:
                    return data
        raise TimeoutError("the radio didn't answer")

    def status(self):
        return decode_status(self.ask(GET_HT_STATUS))

    def channel(self, ch_id):
        body = self.ask(READ_RF_CH, bytes([ch_id]))
        if not body or body[0] != OK or len(body) - 1 not in (RFCH_LEN, RFCH_DMR_LEN):
            return None
        return decode_channel(body[1:])

    def settings(self):
        try:
            return decode_settings(self.ask(READ_SETTINGS))
        except TimeoutError:
            return None

    def read(self):
        """-> (status, channel) of where the radio is now: settings channel A (the VFO is 252
        there), the status's channel only if the radio won't give its settings."""
        st = self.status()
        if not st:
            return st, None
        se = self.settings()
        return st, self.channel(se["channel_a"] if se else st["channel"])

    def frequency(self):
        """The receive frequency in Hz, or None (a VFO just switched to can read 0 for a moment)."""
        _st, ch = self.read()
        return ch["rx_hz"] if ch and ch["rx_hz"] else None

    def tune(self, hz):
        """Put the radio's VFO on hz (simplex). Raises Refused with the reason."""
        st, ch = self.read()
        why = why_not(st, ch)
        if why:
            raise Refused(why)
        if ch["rx_hz"] == hz and ch["tx_hz"] == hz:
            return ch
        body = self.ask(WRITE_RF_CH, retune(ch["raw"], hz))
        if not body or body[0] != OK:
            raise Refused("the radio didn't take the new frequency")
        got = self.channel(ch["id"])
        if not got or got["rx_hz"] != hz:
            raise Refused("the radio reads back a different frequency")
        return got


def with_radio(mac, fn, connect=None):
    """VHF is off (or the UV-PRO isn't the TNC): connect to it for a moment on its KISS channel,
    run fn(up) with a UvPro, let go. -> what fn returned. Bluetooth is switched off and on if the
    radio refuses (it does after any earlier connection) -- the usual UV-PRO dance."""
    import errno as _errno
    if connect is None:
        import tnc
        import tnc_rfcomm
        # a bridge left by an OffGrid that was killed (pkill after an update) still holds the radio:
        # 'Device or resource busy' until it's gone (Dec 17). VHF isn't on this radio, so it's stray.
        tnc.stop_stray_bridges(mac)

        def connect(m):
            return tnc_rfcomm.connect(m, 4, reset=getattr(tnc_rfcomm, "reset_adapter", None))
    # right after another connection let go (APRS stopping for a net), the radio refuses or
    # Bluetooth is still settling: try again a couple of times before giving up
    sock, last = None, None
    for attempt in range(4):
        try:
            sock = connect(mac)
            break
        except OSError as e:
            last = e
            if e.errno not in (_errno.ECONNREFUSED, _errno.EHOSTDOWN, _errno.EHOSTUNREACH, _errno.EBUSY,
                               _errno.ECONNRESET, _errno.ETIMEDOUT, None):
                raise
            time.sleep((3, 6, 10, 0)[attempt])
    if sock is None:
        raise last
    link = None
    up = UvPro(lambda d: link.send(d))           # every command goes out on this connection
    link = CtlLink(None, up.feed, sock=sock)
    try:
        return fn(up)
    finally:
        link.close()


class CtlLink:
    """The radio's command socket from tnc_rfcomm.py (ctl=PATH): its command frames,
    whoever holds the KISS side (APRS or Reticulum)."""

    def __init__(self, path, on_frame, on_close=None, sock=None):
        import socket
        self.on_frame, self.on_close = on_frame, on_close
        if sock is not None:                       # a connection already open (the radio's own RFCOMM channel)
            self.s = sock
        else:
            self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.s.settimeout(3)
            self.s.connect(str(path))
        self.s.settimeout(0.5)
        self.alive = True
        self._lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        import socket
        buf = b""
        while self.alive:
            try:
                got = self.s.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not got:
                break
            buf += got
            while buf:
                if buf[0] != 0xFF:
                    buf = buf[1:]
                    continue
                n = gaia_len(buf)
                if n is None:
                    break
                try:
                    self.on_frame(buf[:n])
                except Exception:
                    pass
                buf = buf[n:]
        was = self.alive
        self.close()
        if was and self.on_close:
            self.on_close()

    def send(self, data):
        with self._lock:
            self.s.sendall(data)

    def hold_tx(self, on):
        """The bridge drops APRS's / Reticulum's frames (on) or lets them through again (off)."""
        self.send(bytes([0xFF, 0x02, 1 if on else 0]))

    def close(self):
        self.alive = False
        try:
            self.s.close()
        except OSError:
            pass
