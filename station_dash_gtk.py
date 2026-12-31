"""
The Console theme's Systems page: two tabs, STATION (how it's running now)
and SETUP (the settings you set once -- the Systems list as before).

STATION is a dashboard of cards:
  SERVICES        a light per program (the same lights as Status and updates)
  STANDING IN     home on the air, or this station standing in -- TAKE OVER / HAND BACK
  POWER           battery, and the computer's power mode (Power saver / Balanced / Performance)
  SIGNAL TO HOME  the HF link now: state, SNR, speed; when home was last heard
  VERSIONS        OffGrid, Mercury, the connector, Pat
"""

import subprocess
import threading

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

import standin  # noqa: E402
import tx_audio  # noqa: E402

def build_label(repo, run=None):
    """'build 208 · 9b72327 · Dec 18' for the checkout -- the same on every station that has the same
    patches (Dec 18: it showed the last commit's title up to its first ':'). '' when there's no git."""
    def _run(args):
        try:
            return subprocess.run(["git", "-C", repo] + args, capture_output=True, text=True,
                                  timeout=5).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return ""
    run = run or _run
    if not repo:
        return ""
    n, head = run(["rev-list", "--count", "HEAD"]), run(["log", "-1", "--format=%h %cs"])
    if not n or not head:
        return ""
    h, _sp, day = head.partition(" ")
    try:
        import datetime
        d = datetime.date.fromisoformat(day)
        day = f"{d:%b} {d.day}"
    except ValueError:
        pass
    return f"build {n} · {h} · {day}"


SERVICES = [("mercury", "Mercury"), ("connector", "Connector"), ("rigctld", "rigctld"),
            ("anytone", "TNC"), ("rnsd", "Reticulum"), ("nomadnet", "Propagation node"), ("modem73", "modem73"),
            ("meshchatx", "MeshChatX")]
PROFILES = [("power-saver", "Power saver"), ("balanced", "Balanced"), ("performance", "Performance")]
REFRESH_S = 3


def _clear(box):
    child = box.get_first_child()
    while child:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def _dot(colour):
    return Gtk.Box(css_classes=["conv-dot"] + ([colour] if colour in ("green", "orange", "red") else []),
                   valign=Gtk.Align.CENTER)


def _card(title):
    """A small LCD in a graphite bezel, like the radio screens (Dec 18). -> (bezel, head, body): the
    title sits on the screen as a caption; head takes buttons on the bezel, right of the screen's
    title row; anything appended to the bezel itself sits under the screen, like a radio's buttons."""
    c = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["rig-bezel", "dash-bezel"])
    screen = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["rig-screen", "dash-screen"])
    head = Gtk.Box(spacing=8)
    head.append(Gtk.Label(label=f"- {title} -", xalign=0, hexpand=True, css_classes=["rig-caption", "dash-cap"]))
    screen.append(head)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    screen.append(body)
    c.append(screen)
    return c, head, body


COLUMNS_MIN = 980          # under this much room, the cards stack in one column


def columns_need(cols):
    """Room two columns need: the columns are the same width, so each needs as much as the widest
    card in either (a long plan name or PACE step makes a card wider), never less than COLUMNS_MIN."""
    widest = 0
    child = cols.get_first_child()
    while child:
        widest = max(widest, child.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        child = child.get_next_sibling()
    return max(COLUMNS_MIN, 2 * widest + cols.get_spacing())


def fit_columns(cols, w):
    """Two columns of cards when there's room, one when there isn't (the tablet, or the TX-500 panel
    taking a slice) -- two side by side would push the page wider than the window."""
    from rig_display_gtk import room_for
    room = room_for(w)
    want = Gtk.Orientation.HORIZONTAL if room >= columns_need(cols) else Gtk.Orientation.VERTICAL
    if cols.get_orientation() != want:
        cols.set_orientation(want)
        # side by side the two columns share the width evenly; stacked, each is just as tall as its cards
        cols.set_homogeneous(want == Gtk.Orientation.HORIZONTAL)


LOOK = {"green": "lit-green", "orange": "lit-amber", "red": "lit-red"}


def _row(label, value, colour=None):
    """One line on a station LCD: the name in the screen's dim text; a state (colour given) as a lit
    tag -- green, amber, red, or dim when it's off; a plain value (a version) in the screen's bright text."""
    r = Gtk.Box(spacing=10, css_classes=["dash-row"])
    r.append(Gtk.Label(label=label.upper(), xalign=0, width_chars=11, max_width_chars=22, wrap=True,
                       valign=Gtk.Align.CENTER, css_classes=["rig-info"]))
    if colour is not None:
        r.append(Gtk.Box(hexpand=True))
        text = (value or "--").upper()
        t = Gtk.Label(label=text, ellipsize=3, width_chars=min(len(text) + 2, 26), max_width_chars=26, xalign=0.5,
                      tooltip_text=value, valign=Gtk.Align.CENTER, css_classes=["rig-tag", LOOK.get(colour, "dim")])
        r.append(t)
    else:
        r.append(Gtk.Label(label=value, xalign=1, hexpand=True, wrap=True, max_width_chars=40,
                           css_classes=["rig-info", "hi"]))
    return r


class StationDash:
    def __init__(self, w):
        self.w = w
        self._profile = None
        tabs = Gtk.Box(css_classes=["msg-seg"], halign=Gtk.Align.START)
        self.tab = {}
        first = None
        for key, label in (("station", "Station"), ("setup", "Setup")):
            b = Gtk.ToggleButton(label=label, css_classes=["flat"], group=first)
            first = first or b
            b.connect("toggled", lambda btn, k=key: btn.get_active() and self.show(k))
            tabs.append(b)
            self.tab[key] = b
        self.tabs = tabs
        self.hint = Gtk.Label(label="Station = how it's running now · Setup = things you set once",
                              css_classes=["rs-note"], hexpand=True, xalign=1)

        cols = Gtk.Box(spacing=12, homogeneous=True)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        cols.append(left)
        cols.append(right)
        self.cols = cols

        c, head, self.svc = _card("SERVICES")
        more = Gtk.Button(label="Status and updates", css_classes=["rig-hw", "small"])
        more.connect("clicked", lambda _b: self._setup("status"))
        log = Gtk.Button(label="Log", css_classes=["rig-hw", "small"],
                         tooltip_text="Everything OffGrid and the radio programs say")
        log.connect("clicked", lambda _b: self.w.show_log())     # daily use: not under Setup (Dec 18)
        btns = Gtk.Box(spacing=8, homogeneous=True)        # on the bezel, under the screen
        btns.append(log)
        btns.append(more)
        c.append(btns)
        left.append(c)
        c, _h, self.ver = _card("VERSIONS")
        left.append(c)

        c, _h, self.home = _card("STANDING IN FOR HOME")
        self.home_big = Gtk.Label(xalign=0, css_classes=["dash-big"])
        self.home_note = Gtk.Label(xalign=0, wrap=True, css_classes=["rig-info"])
        self.home.append(self.home_big)
        self.home.append(self.home_note)
        hb = Gtk.Box(spacing=8, homogeneous=True, margin_top=6)
        self.b_take = Gtk.Button(label="TAKE OVER", css_classes=["rig-hw"])
        self.b_take.connect("clicked", lambda _b: w.take_over_home())
        self.b_back = Gtk.Button(label="HAND BACK", css_classes=["rig-hw"])
        self.b_back.connect("clicked", lambda _b: w.hand_back_home())
        hb.append(self.b_take)
        hb.append(self.b_back)
        c.append(hb)                               # on the bezel, under the screen
        right.append(c)

        c, _h, self.power = _card("POWER")
        self.power_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.power.append(self.power_rows)
        seg = Gtk.Box(css_classes=["msg-seg"], halign=Gtk.Align.START, margin_top=4)
        self.pbtn = {}
        firstp = None
        for key, label in PROFILES:
            b = Gtk.ToggleButton(label=label, css_classes=["flat"], group=firstp)
            firstp = firstp or b
            b.connect("toggled", lambda btn, k=key: btn.get_active() and self._set_profile(k))
            seg.append(b)
            self.pbtn[key] = b
        self.pseg = seg
        self.power.append(seg)
        right.append(c)

        c, _h, self.sig = _card("SIGNAL TO HOME")
        right.append(c)

        self.station = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.station.append(cols)
        self.top = Gtk.Box(spacing=10)
        self.top.append(tabs)
        self.top.append(self.hint)
        self._quiet = False
        GLib.timeout_add_seconds(REFRESH_S, self._tick)

    # ------------------------------------------------------------ tabs

    def show(self, key):
        stack = getattr(self.w, "systems_stack", None)
        if stack is not None:
            stack.set_visible_child_name(key)
        if key == "station":
            self.render()

    def _setup(self, section):
        self.tab["setup"].set_active(True)
        self.w.systems.open_section(section)

    # ------------------------------------------------------------ power

    def _set_profile(self, key):
        if self._quiet or key == self._profile:
            return
        self.w.tx_audio.balanced(key)
        GLib.timeout_add_seconds(2, lambda: (self._read_profile(), False)[1])

    def _read_profile(self):
        def work():
            p = tx_audio.power_profile()
            GLib.idle_add(self._got_profile, p)
        threading.Thread(target=work, daemon=True).start()

    def _got_profile(self, p):
        self._profile = p
        self.pseg.set_visible(p is not None)
        if p in self.pbtn and not self.pbtn[p].get_active():
            self._quiet = True
            self.pbtn[p].set_active(True)
            self._quiet = False
        return False

    # ------------------------------------------------------------ drawing

    def _tick(self):
        if getattr(self.w, "_console", False) and self.station.get_mapped():
            fit_columns(self.cols, self.w)
            self.render()
        return True

    def render(self):
        w = self.w
        sp = w.systems
        _clear(self.svc)
        for key, label in SERVICES:
            row, light = (getattr(sp, "status", {}) or {}).get(key, (None, None))
            if row is None:
                continue
            sub = row.get_subtitle() or ""
            colour = getattr(light, "_color", "gray")
            if colour == "gray" and sub in ("", "…", "off", "stopped", "not running") and key in ("modem73", "meshchatx"):
                continue                                  # not used on this station: leave it off the card
            if key == "nomadnet" and (sub in ("", "…") or sub.startswith("not set up")):
                continue
            self.svc.append(_row(label, sub if sub != "…" else "", colour))

        _clear(self.ver)
        vr = getattr(sp, "ver_rows", {}) or {}
        mv = (sp.status.get("mercury_version") or (None, None))[0] if hasattr(sp, "status") else None
        for label, text in (("OffGrid", self._offgrid_version()),
                            ("Mercury", mv.get_subtitle() if mv else ""),
                            ("Connector", vr["connector"].get_subtitle() if "connector" in vr else ""),
                            ("Pat", vr["pat"].get_subtitle() if "pat" in vr else "")):
            if text and text != "…":
                self.ver.append(_row(label, text))

        mc = w.cfg["mercury"]
        acting = standin.acting(mc)
        home = standin.home_call(mc)
        me = (mc.get("mycall") or "").upper()
        if me and me == home:
            self.home_big.set_label("THIS IS HOME")
            self.home_note.set_label("Take over is for a field station.")
            self.b_take.set_sensitive(False)
            self.b_back.set_sensitive(False)
        elif acting:
            self.home_big.set_label(f"STANDING IN FOR {acting}")
            self.home_big.remove_css_class("ok")
            self.home_big.add_css_class("warn")
            held = len(standin.held(mc))
            self.home_note.set_label(f"Answering as {acting}; holding {held} message{'s' if held != 1 else ''} "
                                     "for home. Hand back when home is on the air again.")
            self.b_take.set_sensitive(False)
            self.b_back.set_sensitive(True)
        else:
            h = w._home_status() if hasattr(w, "_home_status") else {"colour": "gray", "detail": ""}
            self.home_big.set_label("HOME ON THE AIR" if h["colour"] == "green" else f"HOME ({home})")
            self.home_big.remove_css_class("warn")
            (self.home_big.add_css_class if h["colour"] == "green" else self.home_big.remove_css_class)("ok")
            self.home_note.set_label(f"{home}: {h['detail']} Take over only if home goes quiet.")
            self.b_take.set_sensitive(True)
            self.b_back.set_sensitive(False)

        _clear(self.power_rows)
        if w.battery_box.get_visible():
            self.power_rows.append(_row("Battery", w.battery_label.get_label().capitalize(),
                                        getattr(w.lights.get("battery"), "_color", "gray")))
        else:
            self.power_rows.append(_row("Battery", "none (mains)"))
        if self._profile is None:
            self._read_profile()

        _clear(self.sig)
        st = w.stack
        state = getattr(w, "_link_state", "off") if st.mercury_running else "off"
        peer = getattr(w, "_link_peer", None) or home
        word = {"connected": f"linked to {peer}", "calling": f"calling {peer}",
                "failed": getattr(w, "_retry_sentence", None) or "link failed"}.get(
            state, "listening" if st.mercury_running else "HF off")
        colour = {"connected": "green", "calling": "orange",
                  "failed": "orange" if getattr(w, "_link_soft", False) else "red"}.get(
            state, "green" if st.mercury_running else "gray")
        self.sig.append(_row("Link", word, colour))
        s = getattr(w, "_signal", None) or {}
        import mercury_status
        if s.get("live") and (s.get("snr") is not None or s.get("they") is not None):
            # Mercury's live status: both directions
            me = ((w.cfg.get("mercury") or {}).get("mycall") or "").upper()
            them = (s.get("peer") or peer or "").upper()
            self.sig.append(_row(f"{me} hears" if me else "We hear them", mercury_status.db_text(s.get("snr")) +
                                 (f" · {s['rx_mode']}" if s.get("rx_mode") else ""),
                                 mercury_status.colour(s.get("snr"))))
            they = (mercury_status.db_text(s["they"], s.get("they_edge")) if s.get("they") is not None
                    else "not reported yet")
            self.sig.append(_row(f"{them} hears" if them else "They hear us", they + (f" · could take {s['they_mode']}" if s.get("they_mode") else ""),
                                 mercury_status.colour(s.get("they"))))
            if s.get("one_way"):
                self.sig.append(_row("Path", s["one_way"], "orange"))
        elif s.get("snr") is not None:
            self.sig.append(_row("SNR", f"{s['snr']:+.0f} dB"))
        if s.get("bps") is not None:
            self.sig.append(_row("Speed", f"{s['bps']} bps"))
        if s.get("progress") and (s["progress"]["tx"] or s["progress"]["rx"]):
            self.sig.append(_row("Moved", mercury_status.progress_text(s["progress"])))
        if s.get("foff") is not None and abs(s["foff"]) >= 25:
            self.sig.append(_row("Their dial", f"{s['foff']:+d} Hz off", "orange"))
        if hasattr(w, "_home_status"):
            self.sig.append(_row("Home", w._home_status()["detail"].rstrip(".")))
        return False

    _og = None

    def _offgrid_version(self):
        if StationDash._og is None:
            import os
            repo = os.path.expanduser(self.w.systems._upd_cfg().get("repo") or "")   # the checkout
            StationDash._og = build_label(repo) or "installed copy"
        return StationDash._og
