"""
One row design for every list on Messages (Dec 20): a badge (what kind of conversation, coloured by
the path it travels), the name, the time or NEW on the right, a one-line preview under it.

  home     ogc-home   teal   HF  (home, over Mercury)
  station  ogc-radio  teal   HF  (your field stations)
  email    ogc-mail   amber  out (email via home)
  text     ogc-phone  amber  out (text via home)
  aprs     ogc-chat   green  VHF (an APRS chat)
  pos      ogc-pin    green  VHF (APRS positions only)

A station's or home's badge lights (green edge) when it was heard from lately -- what the dot did.
Captions ("- STATIONS -") are rows nobody can select. Console theme only; the other themes keep theirs.
"""

from datetime import datetime

from gi.repository import Gtk, Pango

ICONS = {"home": "ogc-home-symbolic", "station": "ogc-radio-symbolic", "email": "ogc-mail-symbolic",
         "text": "ogc-phone-symbolic", "aprs": "ogc-chat-symbolic", "pos": "ogc-pin-symbolic"}
PATH = {"home": "hf", "station": "hf", "email": "out", "text": "out", "aprs": "vhf", "pos": "vhf"}
WHAT = {"home": "Home, over HF", "station": "Your station, over HF", "email": "Email, via home",
        "text": "Text, via home", "aprs": "APRS chat", "pos": "APRS positions"}


def contact_kind(t):
    """A threads.py conversation -> a kind above."""
    if t.get("kind") == "contact":
        return "text" if t.get("note") == "Text" else "email"
    return "home" if t.get("kind") == "home" else "station"


def when_text(when, now=None):
    if not when:
        return ""
    now = now or datetime.now()
    return when.strftime("%H:%M") if when.date() == now.date() else when.strftime("%a")


def badge(kind, live=False):
    b = Gtk.Box(css_classes=["conv-badge", PATH.get(kind, "hf")] + (["live"] if live else []),
                valign=Gtk.Align.CENTER, halign=Gtk.Align.START, hexpand=False, tooltip_text=WHAT.get(kind, ""))
    b.set_size_request(34, 34)
    img = Gtk.Image.new_from_icon_name(ICONS.get(kind, "ogc-radio-symbolic"))
    img.set_halign(Gtk.Align.CENTER)
    img.set_valign(Gtk.Align.CENTER)
    img.set_hexpand(True)                 # inside the fixed 34 px box: centred, the box doesn't grow
    b.append(img)
    b.set_hexpand(False)
    return b


def body(kind, name, preview, when=None, unread=False, live=False, band=None):
    """The row's content: badge | name (time / NEW) over preview."""
    box = Gtk.Box(spacing=12, margin_top=5, margin_bottom=5, margin_start=2)
    box.append(badge(kind, live))
    mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER, spacing=1)
    top = Gtk.Box(spacing=6)
    nm = Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                   css_classes=["conv-name"] + (["unread"] if unread else []))
    top.append(nm)
    if band:
        top.append(Gtk.Label(label=band, css_classes=["conv-band"], valign=Gtk.Align.CENTER))
    if unread:
        top.append(Gtk.Label(label="NEW", css_classes=["conv-new"], valign=Gtk.Align.CENTER))
    elif when:
        top.append(Gtk.Label(label=when_text(when), css_classes=["conv-time"], valign=Gtk.Align.CENTER))
    mid.append(top)
    if kind == "pos" or str(preview or "").startswith("📍 "):
        preview = str(preview or "").replace("📍 ", "", 1)          # the pin badge says it
    pv = Gtk.Label(label=preview or "", xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["caption"])
    if not unread:
        pv.add_css_class("dimmed")
    mid.append(pv)
    box.append(mid)
    return box


def caption_row(text):
    row = Gtk.ListBoxRow(selectable=False, activatable=False, css_classes=["msg-caption-row"])
    row.set_child(Gtk.Label(label=f"- {text} -", xalign=0, css_classes=["rig-caption", "msg-caption"]))
    row._key = row.key = None
    return row


def tag_box():
    """A header's tags, one line under the name. Squeezed (a narrow window), each shortens with …
    rather than push the page wider than the screen."""
    box = Gtk.Box(spacing=6, halign=Gtk.Align.START, margin_top=3)
    # in a frame that clips, never widens the page: a narrow window shows the first tags whole
    sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vscrollbar_policy=Gtk.PolicyType.NEVER,
                            propagate_natural_width=True, propagate_natural_height=True, hexpand=True,
                            child=box, visible=False)
    sw.tags = box
    return sw


def set_tags(box, tags):
    """Fill a header's tag box: [(text, look)], look as on the radio screens (lit-cyan, lit-amber…)."""
    box = getattr(box, "tags", box)
    c = box.get_first_child()
    while c:
        n = c.get_next_sibling()
        box.remove(c)
        c = n
    for text, look in tags:
        box.append(Gtk.Label(label=text, css_classes=["rig-tag", look], valign=Gtk.Align.CENTER))


def set_badge(holder, kind, live=False):
    c = holder.get_first_child()
    if c is not None:
        holder.remove(c)
    if kind:
        holder.append(badge(kind, live))


def crypto_tags(cfg, link_state=None, link_crypto=None, link_peer=None, peer=None):
    """The encryption tags for an HF conversation header: nothing when encryption is OFF; else the mode
    (MIXED / ENCRYPTED ONLY) in amber, and -- while linked with this station -- whether the link is."""
    import mercury_crypto
    if not mercury_crypto.armed(cfg):
        return []
    mode = mercury_crypto.settings(cfg)["mode"]
    tags = [(mercury_crypto.LABELS[mode], "lit-amber")]
    if link_state == "connected" and link_crypto and (not peer or not link_peer
                                                      or link_peer.strip().upper() == peer.strip().upper()):
        tags.append(("LINK ENC", "lit-green") if link_crypto == "enc" else ("LINK CLEAR", "lit-red"))
    return tags
