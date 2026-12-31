"""
A pretend TX-500 behind a pretend rigctld, built from Lab599's CAT
specification rev. 4 -- for the tests and for trying OffGrid's TX-500 page
without the radio:

    python3 tx500_sim.py 4536          # then OffGrid's TX-500 page on port 4536

It speaks rigctld's raw `w <CAT>` the way Hamlib 4.6 answers it (the
radio's reply, then a NUL byte), plus `t` (PTT state) and `q`.
"""

import re
import socket
import sys
import threading


class Radio:
    def __init__(self, model="500"):
        self.model = model
        self.v = {"ID": model, "VL": "12.4 ", "TM": "14:05:00", "MD": "2", "FA": "00014105000", "PC": "100",
                  "MA": "020", "TP": "010", "FL": "20", "NR": "0", "NB": "0", "NT": "0", "PA": "00",
                  "RA": "0000", "VX": "0", "PR": "0", "MG": "050", "PL": "050", "VD": "0500", "VG": "050",
                  "RL": "050", "NL": "050", "AG0": "100", "PT": "0", "RM": "00000",
                  "RG": "000", "GT": "010", "SQ": "0000", "AL": "0", "IS": "00000", "ML": "100", "MO": "0",
                  "SM0": "0000"}
        self.bands = [1_840_000, 3_573_000, 7_074_000, 10_136_000, 14_074_000, 18_100_000, 21_074_000,
                      24_915_000, 28_074_000, 50_313_000]
        self.mem = {}                    # ch -> 47-character body after MR00nn... (P4 onwards)
        self.mem[0] = "00007074000" + "6" + "0" + "0" + "00" + "00" + "000" + "0" + "0" + "0" * 9 + "00" + "0" + " " * 8
        self.lock = threading.Lock()
        self.log = []
        # the MP's tuner: AC P2 (in/bypass), a cycle that runs tune_secs and walks SWR down
        self.atu_on, self.tune_until, self.tune_secs = False, 0.0, 1.2
        self.like_real_mp = False          # Dec 26: garbage, then silence while tuning; AC never says 1
        self.swr_start, self.swr_end = 18, 3
        self.meter_sel = "0"
        if model == "505":
            self.v.update(CT="0", CN="12")

    def _tuning(self):
        import time
        return time.monotonic() < self.tune_until

    def _mp(self, c):
        """The MP's AC / RM; None when it's not one of those."""
        import time
        if c == "AC":
            if self.tune_until and not self._tuning():
                self.v["PT"] = "0"
            return f"AC0{int(self.atu_on)}{0 if self.like_real_mp else int(self._tuning())}"
        m = re.fullmatch(r"AC0([01])([01])", c)
        if m:
            self.atu_on = m.group(1) == "1"
            if m.group(2) == "1":
                self.tune_until = time.monotonic() + self.tune_secs
                self.v["PT"] = "1"
            else:
                self.tune_until = 0.0
                self.v["PT"] = "0"
            return ""
        return None

    def _rm(self, c):
        import time
        if c in ("RM0", "RM1", "RM2", "RM3"):
            self.meter_sel = c[2]
            return ""
        if c == "RM":
            dots = 0
            if self.meter_sel == "1" and self._tuning():
                left = (self.tune_until - time.monotonic()) / self.tune_secs
                dots = int(round(self.swr_end + (self.swr_start - self.swr_end) * max(0.0, left)))
            elif self.meter_sel == "1" and self.v["PT"] == "1":
                dots = self.swr_end
            return f"RM{self.meter_sel}{dots:04d}"
        return None

    def one(self, c):
        """One command (without ';') -> the answer (without ';'), or '' for a set, or '?'."""
        self.log.append(c)
        if c.startswith("AC") or c.startswith("CT") or c.startswith("CN"):
            if self.model != "505":
                return "?"
            if c.startswith("AC"):
                a = self._mp(c)
                return "?" if a is None else a
        if c.startswith("RM"):
            a = self._rm(c)
            return "?" if a is None else a
        if c == "SM0" and self.model == "505" and self._tuning():
            return "SM00010"                               # 5 W while tuning at TUNE power
        if self.model == "505" and (c in ("BU", "BD") or c.startswith("FB")):
            return "?"                                     # not on the MP (rev. 4)
        m = re.fullmatch(r"MR00(\d\d)", c)
        if m:
            n = int(m.group(1))
            body = self.mem.get(n, "0" * 35 + " " * 8)           # empty: 43 characters after MR00nn
            return f"MR00{m.group(1)}{body}"
        m = re.fullmatch(r"MW00(\d\d)(\d{11})(\d)(\d)(.{30})", c)
        if m:
            n = int(m.group(1))
            if int(m.group(2)) == 0:
                self.mem.pop(n, None)
            else:
                self.mem[n] = m.group(2) + m.group(3) + m.group(4) + m.group(5)
            return ""
        if c.startswith("MW"):
            return "?"
        if c in ("BU", "BD"):                   # next/previous band
            f = int(self.v["FA"])
            if c == "BU":
                nxt = [b for b in self.bands if b > f + 500_000]
                f = nxt[0] if nxt else self.bands[0]
            else:
                prv = [b for b in self.bands if b < f - 500_000]
                f = prv[-1] if prv else self.bands[-1]
            self.v["FA"] = f"{f:011d}"
            return ""
        if c == "SQ":
            return "SQ" + self.v["SQ"]
        if c.startswith("SQ"):
            val = c[2:]
            if not (len(val) == 4 and val.isdigit()):
                return "?"
            self.v["SQ"] = val[0] + (val[1:] if int(val[1:]) <= 100 else "000")   # above 100 -> 0 (rev. 4)
            return ""
        if c == "PT":
            return "PT" + self.v["PT"]
        if c == "TX":
            self.v["PT"] = "1"
            return ""
        if c == "RX":
            self.v["PT"] = "0"
            return ""
        for key in sorted(self.v, key=len, reverse=True):
            if c == key:                                  # a read
                return key + self.v[key]
            if c.startswith(key) and key not in ("ID", "VL", "PT", "SM0"):
                val = c[len(key):]
                if key == "PA":
                    val = val + "0"
                if key == "RA":
                    val = val + "00"
                if key == "TM" and not re.fullmatch(r"\d\d:\d\d:\d\d", val):
                    return "?"
                if key in ("MA", "PC", "TP", "RG", "RL", "NL", "GT") and not (val.isdigit() and len(val) == 3):
                    return "?"
                if key == "IS" and len(val) != 5:
                    return "?"
                self.v[key] = val
                return ""
        return "?"

    def handle(self, line):
        """rigctld's reply to one line, or None: no reply at all (the real MP while it tunes)."""
        line = line.strip()
        if self.like_real_mp and line.startswith("w ") and self._tuning():
            return None                                      # nothing comes back while it transmits
        if self.like_real_mp and line.startswith("w ") and "AC011" in line:
            self.log.append("AC011")
            self._mp("AC011")
            return "\\0xA7\\0x6B\\0xFF\\0x7F\\0xEB 52\n"   # what rigctld passed on as it keyed up
        if line == "t":
            return self.v["PT"] + "\n"
        if line.startswith("w "):
            out = []
            with self.lock:
                for c in [x for x in line[2:].split(";") if x]:
                    a = self.one(c)
                    if a:
                        out.append(a + ";")
            return "".join(out) + "\0"
        return "RPRT -11\n"


class Server:
    def __init__(self, port=0, radio=None):
        self.radio = radio or Radio()
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", port))
        self.srv.listen()
        self.port = self.srv.getsockname()[1]
        self.addr = f"127.0.0.1:{self.port}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _a = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def _client(self, c):
        buf = b""
        with c:
            while True:
                try:
                    d = c.recv(4096)
                except OSError:
                    return
                if not d:
                    return
                buf += d
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.strip() == b"q":
                        return
                    out = self.radio.handle(line.decode("ascii", "replace"))
                    if out is not None:
                        c.sendall(out.encode("latin-1"))

    def close(self):
        self.srv.close()


if __name__ == "__main__":
    s = Server(int(sys.argv[1]) if len(sys.argv) > 1 else 4536)
    print(f"pretend TX-500 on {s.addr} -- Ctrl-C to stop")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
