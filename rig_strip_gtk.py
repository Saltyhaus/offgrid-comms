"""
The Console theme's slim radio strip: one line of a radio screen across
the top of Messages, so you can see the radio while you type. It follows
the chat that's open (Dec 18): HF chat shows the HF rig -- RX/TX, the
frequency, DATA/VOICE, a short S-meter, Mercury's link and signal; APRS
chat shows the VHF screen -- RX/TX, its frequency, APRS/MESH, packets
heard, the TNC's link. A small tag on the right says how the other one is.
RADIO opens the Radios page on the same tab.

It draws what the Radios page's rig display already knows; that display
reads the radio for both (one reader, never two), and keeps reading while
this strip is on screen.
"""

import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

import rig_state  # noqa: E402
import vhf_state  # noqa: E402
from rig_display_gtk import set_look, tag  # noqa: E402

SEGS = 10


class RigStrip:
    def __init__(self, w):
        self.w = w
        screen = Gtk.Box(spacing=12, hexpand=True, css_classes=["rig-screen", "strip"])
        self.t_rx, self.t_tx = tag("RX", "ghost"), tag("TX", "ghost")
        screen.append(self.t_rx)
        screen.append(self.t_tx)
        self.freq = Gtk.Label(css_classes=["strip-freq"])
        screen.append(self.freq)
        self.t_setup = tag()
        screen.append(self.t_setup)
        segs = Gtk.Box(spacing=2, homogeneous=True, valign=Gtk.Align.CENTER, css_classes=["rig-segs", "strip-segs"])
        self.segs = []
        for i in range(SEGS):
            b = Gtk.Box(css_classes=["rig-seg"] + (["over"] if i >= 9 else []))
            segs.append(b)
            self.segs.append(b)
        self.meter = segs
        screen.append(segs)
        self.info = Gtk.Label(xalign=0, hexpand=True, css_classes=["rig-info"], ellipsize=3)   # END
        screen.append(self.info)
        self.vhf = tag("VHF", "ghost")              # the other radio, small (named for its first use)
        screen.append(self.vhf)

        go = Gtk.Button(label="RADIO", css_classes=["rig-hw"], valign=Gtk.Align.CENTER,
                        tooltip_text="The Radios page, on this radio's tab")
        go.connect("clicked", lambda _b: self.open())
        self.band = "hf"
        self.box = Gtk.Box(spacing=8, css_classes=["rig-bezel", "strip"], visible=False)
        self.box.append(screen)
        self.box.append(go)

    def set_fit(self, mode):
        """Narrow (tablet portrait): just the lights, the frequency and the setup."""
        self.meter.set_visible(mode != "tight")
        self.info.set_visible(mode != "tight")

    def which(self):
        """The radio for the chat that's open: 'vhf' for APRS chat, else 'hf'."""
        w = self.w
        return "vhf" if getattr(w, "_band", "hf") == "vhf" and features_on(w, "vhf") else "hf"

    def open(self):
        w = self.w
        if hasattr(w, "_show_radio_tab"):
            w._show_radio_tab(self.which())
        w.view.set_visible_child_name("radio")

    def render(self):
        self.band = self.which()
        if self.band == "vhf":
            return self._render_vhf()
        return self._render_hf()

    def _render_vhf(self):
        """APRS chat: the VHF screen's frequency and state, and the HF rig's state small."""
        w = self.w
        vd = getattr(w, "vhf_display", None)
        if vd is None:
            return False
        m = vhf_state.model(vd.snapshot())
        set_look(self.t_rx, m["rx"])
        set_look(self.t_tx, m["tx"])
        self.freq.set_label(f"{m['freq_hz'] / 1e6:.3f}" if m["freq_hz"] else "--.---")
        mode = next((t for t in m["tags"] if t["label"].split()[0] in ("APRS", "MESH", "VHF")), None)
        if mode:
            self.t_setup.set_label(mode["label"])
            set_look(self.t_setup, mode["look"])
        self.t_setup.set_visible(bool(mode))
        self.segs[-1].remove_css_class("over")        # packets have no 'over S9'
        lit = m["lit"] * SEGS // vhf_state.SEGS if m["on"] else 0
        for i, seg in enumerate(self.segs):
            (seg.add_css_class if i < lit else seg.remove_css_class)("on")
        self.meter.set_tooltip_text(f"{m['packets']} packets heard in the last 10 min" if m["on"] else "VHF off")
        bits = []
        link = m["tags"][0] if m["tags"] and m["tags"][0]["label"].split()[0] not in ("APRS", "MESH", "VHF",
                                                                                       "1200") else None
        if link:
            bits.append(link["label"])
        if m["reminder"].get("text"):
            bits.append(m["reminder"]["text"])
        elif m["line2"] or m["line1"]:
            bits.append(m["line2"] or m["line1"])
        self.info.set_label(" · ".join(bits) or "VHF OFF")
        try:
            hs = w._hf_state()
        except AttributeError:
            hs = "off"
        self.vhf.set_label("HF " + {"mercury": "MERCURY", "reticulum": "RETICULUM", "apps": "APPS"}.get(hs, "OFF"))
        set_look(self.vhf, "lit-green" if hs != "off" else "ghost")
        self.vhf.set_visible(True)
        return False

    def tx_tags(self):
        """RX / TX on the strip: Mercury's own PTT while it runs (rig_display.transmitting)."""
        if getattr(self, "band", None) == "vhf":
            return                                       # the VHF screen's own RX/TX show there
        w = self.w
        light = getattr(w.lights.get("tx"), "_color", "gray") == "red"
        hf = bool(w.stack.mercury_running or w.stack.modem73_running)
        tx = light if hf else (light or bool(getattr(self, "_polled_ptt", False)))
        set_look(self.t_rx, "rx" if hf and not tx else "ghost")
        set_look(self.t_tx, "tx" if tx else "ghost")

    def _render_hf(self):
        w = self.w
        rd = getattr(w, "rig_display", None)
        if rd is None:
            return
        self.segs[-1].add_css_class("over")
        st, src = rd._reading()
        self._polled_ptt = bool(st.get("ptt"))
        self.tx_tags()
        hz = st.get("freq") or getattr(rd.dial, "hz", None)
        self.freq.set_label(f"{hz / 1e6:,.3f}".replace(",", ".") if hz else "--.---")
        scr = rig_state.screen(None, st, setup=rd._saved_setup(), polled=bool(st))
        if scr["setup"]:
            self.t_setup.set_label(scr["setup"]["label"])
            set_look(self.t_setup, scr["setup"]["look"])
        self.t_setup.set_visible(bool(scr["setup"]))
        po = rd.power_now() if hasattr(rd, "power_now") else None
        if po is not None:                           # a TX-500MP transmitting: power, as on the Radio page
            self.segs[-1].remove_css_class("over")
            lit = int(round(min(1.0, po["peak"] / po["full"]) * SEGS))
        else:
            lit = scr["s_lit"] * SEGS // 15 if st.get("strength") is not None else 0
        for i, seg in enumerate(self.segs):
            (seg.add_css_class if i < lit else seg.remove_css_class)("on")
        self.meter.set_tooltip_text(f"Output {po['peak']:g} W (peak of the last few seconds)" if po else
                                    scr["s_label"] if st.get("strength") is not None else "No S-meter reading")
        rd._info()                                   # Mercury's line, as on the Radio page
        line = rd.info1.get_label()
        if po is not None:
            line = f"PO {po['peak']:g} W · " + line
        vt, _look = rd.volts_text() if hasattr(rd, "volts_text") else (None, None)
        if vt:
            line = vt + " · " + line
        if rd.info2.get_label() and rd.info2.get_visible():
            line += " · " + rd.info2.get_label()
        if src == "panel":
            line += " · TX-500 PANEL"
        self.info.set_label(line)

        try:
            vs = w._vhf_state()
        except AttributeError:
            vs = "off"
        log = ((getattr(w, "aprs_stats", None) or {}).get("log")) or []
        now = time.time()
        n = sum(1 for e in log if e.get("dir") == "rx" and now - e.get("t", 0) <= vhf_state.WINDOW_S)
        self.vhf.set_label(f"VHF {n} PKT" if vs == "aprs" else ("VHF MESH" if vs == "mesh" else "VHF OFF"))
        set_look(self.vhf, "lit-green" if vs == "aprs" else ("lit-cyan" if vs == "mesh" else "ghost"))
        self.vhf.set_visible(features_on(w, "vhf"))
        return False


def features_on(w, name):
    try:
        import features
        return features.on(w.cfg, name)
    except Exception:
        return True
