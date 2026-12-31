"""A made-up station (N0CALL-3, home N0CALL, a TX-500 and an FT-991A) in the Console theme at
the tablet's 1280x800, then STEPS: python with w (the window), shot(name), later(ms, fn).
Run by make.sh with a throw-away HOME, so no real settings, plans or keys are read or written."""
import os, sys
sys.path.insert(0, os.getcwd())
OUT = os.environ.get("OUT", "/tmp/shots")
os.makedirs(OUT, exist_ok=True)
import config as cfgmod
cfg = cfgmod.load_config(); cfg["setup_done"] = 1
mc = cfg["mercury"]; mc["mycall"] = "N0CALL-3"; mc["peers"] = ["N0CALL"]
mc["field_stations"] = ["N0CALL-2", "N0CALL-4"]
mc["station_names"] = {"N0CALL": "Home", "N0CALL-2": "Truck", "N0CALL-3": "Tablet", "N0CALL-4": "Laptop"}
cfg.setdefault("aprs", {})["call"] = "N0CALL-7"
cfg.setdefault("ui", {})["theme"] = "console"
if os.environ.get("TOUCH"):
    cfg.setdefault("ui", {})["profile"] = "touch"
cfg["window_size"] = {"w": int(os.environ.get("WW", 1280)), "h": int(os.environ.get("WH", 800)), "max": False}
cfg["radios"] = {"TX-500": {"hamlib_model": 2050, "device": "/dev/demo0", "baud": 9600, "rigctld_port": 4536, "interface": "digirig-mobile", "ptt": "cat", "rts": "OFF", "dtr": "OFF"}, "FT-991A": {"hamlib_model": 1035, "device": "/dev/demo1", "baud": 38400, "rigctld_port": 4532}}
cfg["radio"] = "TX-500"
if os.environ.get("EXTRA_CFG"):
    exec(os.environ["EXTRA_CFG"], {"cfg": cfg})
cfgmod.save_config(cfg)
import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import GLib, Gtk
import gtk_app
try:
    import app_fonts; app_fonts.register()
except Exception:
    pass
def shot(name, win=None):
    win = win or w.win
    pt = Gtk.WidgetPaintable.new(win); s = Gtk.Snapshot()
    pt.snapshot(s, win.get_width(), win.get_height())
    win.get_native().get_renderer().render_texture(s.to_node(), None).save_to_png(f"{OUT}/{name}.png")
    print("SHOT", name, win.get_width(), win.get_height(), flush=True)
def later(ms, fn):
    GLib.timeout_add(ms, lambda: (fn(), False)[1])
app = gtk_app.OffGridApp()
w = None
def go(a):
    GLib.timeout_add(300, lambda: (setup(a), False)[1])
def setup(a):
    global w
    w = a.window
    def run():
        try:
            exec(os.environ["STEPS"], {"w": w, "shot": shot, "later": later, "GLib": GLib, "Gtk": Gtk, "app": app})
        except Exception as e:
            import traceback; traceback.print_exc()
        return False
    GLib.timeout_add(3000, run)
app.connect("activate", go)
GLib.timeout_add(int(os.environ.get("LIMIT", "25000")), app.quit)
app.run([])
