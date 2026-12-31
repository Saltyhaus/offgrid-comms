import time
now = time.time()
class FakeTnc:
    name = "UV-PRO"; p = {"kind": "ble", "name": "UV-PRO"}
    def is_bound(self): return True
w.uvpro = object()
w.uvpro_state = {"rx": False, "tx": False, "power": "HIGH", "vfo": True, "batt_pct": 82, "batt_v": 7.9,
                 "gps": True, "loc_on": False, "dual": False, "scan": False}
log = [{"dir": "rx", "t": now - 600 + i * 25, "line": f"N{i%9+1}DEMO-9>APRS,WIDE1-1,N6CALL-10*,WIDE2*:!data"} for i in range(22)]
log += [{"dir": "tx", "t": now - 300, "line": "N0CALL-7>APOGC,WIDE1-1:!pos"}]
vd = w.vhf_display
snap = {"state": "aprs", "wanted": True, "tnc": "UV-PRO", "call": "N0CALL-7", "path": "WIDE1-1,WIDE2-1",
        "freq_mhz": 144.39, "target": "APRS", "log": log, "pos_mode": "auto", "every_min": 30,
        "grid_only": False, "pos_at": now - 300, "igate": False, "gps": True, "queued": 0,
        "checked_at": now - 3600, "started_at": now - 2400, "rig_hz": 146520000, "rig_at": now - 5,
        "can_tune": True, "uv_net": {"name": "2 m simplex", "freq": 146.52, "held": True, "back": "aprs"}, "editing": False, "linked": True, "linking": False, "now": now}
vd.snapshot = lambda: dict(snap, now=time.time())
w._vhf_state = lambda: "aprs"
w.view.set_visible_child_name("radio")
def go():
    try:
        w._show_radio_tab("vhf"); w._update_radio_tabs(); vd.render()
    except Exception:
        import traceback; traceback.print_exc()
later(800, go)
later(2500, lambda: shot("vhf-net"))
