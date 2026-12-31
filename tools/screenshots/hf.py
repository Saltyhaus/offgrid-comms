import time
caps = {"get_funcs": {"NB", "NR"}, "set_funcs": {"NB", "NR"}, "get_levels": {"STRENGTH", "ATT", "PREAMP", "AGC"},
        "set_levels": {"ATT", "PREAMP", "AGC"}, "modes": ["USB", "LSB", "CW", "PKTUSB", "PKTLSB", "AM", "FM"],
        "rit": True, "xit": True, "split": True, "model": "TX-500", "tx_ranges": [(1800000, 54000000)],
        "rx_ranges": [(500000, 56000000)]}
st = {"freq": 14105000, "mode": "PKTUSB", "passband": 2400, "ptt": False, "strength": -18,
      "nb": False, "nr": True, "att": 0, "preamp": 0, "agc": 3, "rit": 0, "xit": 0, "split": False}
type(w.stack).mercury_running = property(lambda s: True)
w._link_state = "listening"
w.view.set_visible_child_name("radio")
rd = w.rig_display
rd.caps = lambda: caps
rd._reading = lambda: (st, "rigctld")
rd.dial.set_hz(14105000)
def go():
    try:
        rd.render()
        w._sync_radio_page(True)
        rd.render()
    except Exception:
        import traceback; traceback.print_exc()
later(800, go)
later(2700, lambda: shot("hf"))
def again():
    try:
        rd.dial.set_hz(14105000); rd.render()
    except Exception:
        import traceback; traceback.print_exc()
later(2200, again)
