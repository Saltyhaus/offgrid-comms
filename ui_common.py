"""
Shared by the OffGrid GTK window and its page modules: imports, colours
and small widget helpers (moved out of gtk_app.py).
"""


import os
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

import battery  # noqa: E402
import config as cfgmod  # noqa: E402
import gps_clock  # noqa: E402
import gps_push  # noqa: E402
import comm_plans  # noqa: E402
import emcon  # noqa: E402
import features  # noqa: E402
import fsp as fspmod  # noqa: E402
import keys  # noqa: E402
import notices  # noqa: E402
import mercury_check  # noqa: E402
import outbox  # noqa: E402
import relay  # noqa: E402
import settings_share  # noqa: E402
import standin  # noqa: E402
import hf_mail  # noqa: E402
import other_apps  # noqa: E402
import outside_field  # noqa: E402
import radio_devices  # noqa: E402
import signal_log  # noqa: E402
import themes  # noqa: E402
import threads  # noqa: E402
import tnc as tncmod  # noqa: E402
import aprs  # noqa: E402
import aprs_gtk  # noqa: E402
from modem_control import ModemControlClient  # noqa: E402
from process_manager import OffGridStack, SleepInhibitor  # noqa: E402
from systems_page import SystemsPage  # noqa: E402

APP_ID = "net.ag7jc.OffGridComms"

# Adw.ToolbarView / Adw.Breakpoint arrived in libadwaita 1.4 (Ubuntu 24.04
# ships 1.5). main.py checks this and falls back to the Tk UI if it's older.
MIN_ADW = (1, 4)

BG = "#12161a"
PANEL_BG = "#1a1f24"
FG = "#cfd8dc"
TEAL = "#00d9d9"
ORANGE = "#ff9500"
GREEN = "#33cc66"
RED = "#ff4444"
GRAY = "#5a6570"

LIGHT_CLASSES = ("gray", "green", "red", "orange", "teal")
CHANNEL_LIGHT = {"idle": "gray", "rx": "teal", "tx": "orange"}
LINK_STYLE = {"off": "gray", "idle": "teal", "calling": "orange", "connected": "green", "failed": "red",
              "paused": "orange"}

# the stylesheet is themes.css(palette), picked on Systems > Look


def touchscreen_present():
    """udev's database is world-readable and already tags the tablet's
    panel as a touchscreen -- same check as touch_ui.py (copied so this
    module doesn't import tkinter)."""
    import glob
    for path in glob.glob("/run/udev/data/c13:*"):
        try:
            with open(path, errors="replace") as f:
                if "E:ID_INPUT_TOUCHSCREEN=1" in f.read():
                    return True
        except OSError:
            continue
    return False


def adw_ok():
    return (Adw.get_major_version(), Adw.get_minor_version()) >= MIN_ADW


# -- small widget helpers ---------------------------------------------------

class Light(Gtk.Box):
    def __init__(self, color="gray"):
        super().__init__(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        self.add_css_class("light")
        self._color = None
        self.set_color(color)

    def set_color(self, color):
        if color == self._color:
            return
        for c in LIGHT_CLASSES:
            self.remove_css_class(c)
        if color != "gray":
            self.add_css_class(color)
        self._color = color


def set_text_color(widget, color):
    for c in LIGHT_CLASSES:
        widget.remove_css_class("c-" + c)
    if color:
        widget.add_css_class("c-" + color)


def lit(label_text, color="gray"):
    """A light with a caption, for the status strip / rows."""
    box = Gtk.Box(spacing=5)
    light = Light(color)
    box.append(light)
    box.append(Gtk.Label(label=label_text))
    return box, light


def button(label, cb, css=None, tooltip=None, icon=None):
    b = Gtk.Button()
    if icon:
        content = Adw.ButtonContent(icon_name=icon, label=label)
        b.set_child(content)
    else:
        b.set_label(label)
    if css:
        for c in css.split():
            b.add_css_class(c)
    if tooltip:
        b.set_tooltip_text(tooltip)
    b.connect("clicked", lambda _b: cb())
    return b


def wrap_label(text, css="dimmed", xalign=0.0):
    lbl = Gtk.Label(label=text, wrap=True, xalign=xalign)
    lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if css:
        for c in css.split():
            lbl.add_css_class(c)
    return lbl


def text_view(css, monospace=True, wrap=Gtk.WrapMode.NONE):
    tv = Gtk.TextView(editable=False, cursor_visible=False, monospace=monospace, wrap_mode=wrap)
    tv.add_css_class(css)
    tv.set_left_margin(8)
    tv.set_right_margin(8)
    tv.set_top_margin(6)
    tv.set_bottom_margin(6)
    return tv


# -- the app -------------------------------------------------------------


def row_menu(row, items):
    """Right-click or long-press on a list row: a small popover of [(label, callback, destructive)]."""
    def show(x, y):
        pop = Gtk.Popover(has_arrow=True)
        pop.set_parent(row)
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = int(x), int(y), 1, 1
        pop.set_pointing_to(r)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for label, cb, bad in items:
            b = Gtk.Button(label=label, css_classes=["flat"] + (["error"] if bad else []))
            b.connect("clicked", lambda _b, cb=cb: (pop.popdown(), cb()))
            box.append(b)
        pop.set_child(box)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()
    rc = Gtk.GestureClick(button=3)
    rc.connect("pressed", lambda _g, _n, x, y: show(x, y))
    row.add_controller(rc)
    lp = Gtk.GestureLongPress()
    lp.connect("pressed", lambda _g, x, y: show(x, y))
    row.add_controller(lp)


def _check_proc_alive(name):
    """True/False, or None if pgrep isn't there (gray, not a false red).
    -f because console scripts like rnsd show up as python3."""
    try:
        return subprocess.run(["pgrep", "-f", name], capture_output=True, timeout=5).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def _check_systemd_user_active(unit):
    """None (gray) if the unit isn't installed here at all -- e.g. the tablet."""
    try:
        result = subprocess.run(["systemctl", "--user", "show", "-p", "LoadState", "-p", "ActiveState", unit],
                                capture_output=True, text=True, timeout=5)
        props = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if props.get("LoadState") == "not-found":
            return None
        return props.get("ActiveState") == "active"
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


__all__ = [n for n in dir() if not n.startswith("__")]
