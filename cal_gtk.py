"""
Matching the TX-500MP's meter readings to its own screen (Dec 26).

The MP's SWR meter over CAT is dots (0-30) and its power is SM0 counts; the
screen shows SWR and watts. A few matched readings turn the dots and counts
into numbers (tx500.swr_estimate / watts_estimate). OffGrid asks after a
transmission only for a steady reading it hasn't been told about yet, and
never for 0 (1.0, nothing to learn). The tables are in Systems > Radio info.
"""
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

import config as cfgmod  # noqa: E402
import tx500  # noqa: E402

PICKS = ("1.5", "2.0", "2.5", "3.0", "4.0", "5.0")


def offer(w, radio, band, dots, raw):
    """After a transmission: a note with a Match button."""
    rc = w.cfg["radios"].get(radio) or {}
    text, _q = tx500.swr_text(dots, rc.get("swr_cal"))
    w.toast_action(f"SWR read {dots}/30 on {band} m -- match it to what the MP's screen showed?", "Match",
                   lambda: ask(w, radio, dots, raw), timeout=12)


def parse(text, lo, hi):
    try:
        v = float(str(text).strip().replace(",", "."))
    except ValueError:
        return None
    return round(v, 1) if lo <= v <= hi else None


def save(cfg, radio, dots=None, swr=None, raw=None, watts=None):
    """Into the radio's tables. -> what was saved, as text."""
    rc = cfg["radios"].setdefault(radio, {})
    done = []
    if dots is not None and swr is not None:
        rc.setdefault("swr_cal", {})[str(int(dots))] = swr
        done.append(f"{dots}/30 = SWR {swr:g}")
    if raw is not None and watts is not None:
        rc.setdefault("pwr_cal", {})[str(int(raw))] = watts
        done.append(f"power {raw} = {watts:g} W")
    if done:
        cfgmod.save_config(cfg, changed=["radios"])
    return ", ".join(done)


def ask(w, radio, dots, raw):
    rc = w.cfg["radios"].get(radio) or {}
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    swr = Gtk.Entry(placeholder_text="SWR on the screen, like 2.5", input_purpose=Gtk.InputPurpose.NUMBER)
    box.append(swr)
    picks = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6, column_spacing=4,
                        row_spacing=4)
    for p in PICKS:
        b = Gtk.Button(label=p, css_classes=["flat"])
        b.connect("clicked", lambda _b, v=p: swr.set_text(v))
        picks.append(b)
    box.append(picks)
    pw = None
    if raw:
        est = tx500.watts_estimate(raw, rc.get("pwr_cal"))
        pw = Gtk.Entry(placeholder_text=f"Watts on the screen (optional, ≈{est:g} W read)",
                       input_purpose=Gtk.InputPurpose.NUMBER)
        box.append(pw)

    def done(rid):
        if rid != "save":
            return
        v = parse(swr.get_text(), 1.0, 10.0)
        wt = parse(pw.get_text(), 0.0, 200.0) if pw is not None and pw.get_text().strip() else None
        if v is None and wt is None:
            w.toast("An SWR from 1.0 up, or the watts")
            return
        clash = tx500.backwards(rc.get("swr_cal"), dots, v) if v is not None else None
        if clash:
            w.confirm("That goes backwards",
                      f"{dots}/30 = SWR {v:g}, but {clash[0]}/30 is already SWR {clash[1]:g}: a higher reading "
                      "should be a higher SWR. Save it anyway? (Fix the table in Systems > Radio info.)",
                      lambda: _saved(w, radio, dots, v, raw, wt), yes="Save anyway")
            return
        _saved(w, radio, dots, v, raw, wt)

    w.ask(f"What did the MP show? ({dots}/30)",
          "Its screen during that transmission. One reading like this is enough for each meter value; "
          "OffGrid works out the rest in between.", done,
          [("cancel", "Not now", None), ("save", "Save", "suggested")], default="save", extra=box)


def _saved(w, radio, dots, v, raw, wt):
    txt = save(w.cfg, radio, dots=dots if v is not None else None, swr=v, raw=raw if wt is not None else None,
               watts=wt)
    if txt:
        w._log(f"[tx500] {radio}: matched {txt}")
        w.toast(f"Saved: {txt}")
        rd = getattr(w, "rig_display", None)
        if rd is not None:
            rd.render()
