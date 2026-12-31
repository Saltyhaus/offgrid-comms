"""
Looks for OffGrid Comms: Console (graphite, like a radio's front panel,
with the icon status bar -- the default), Amber (amber on charcoal), Dark, Night (all red,
for night vision), Light, Follow the system, and Classic (the original
teal and orange). Picked on Systems > Look; text size there too.

Each theme sets the colours two ways: libadwaita 1.6+ (Ubuntu 26.04)
reads CSS variables (--window-bg-color ...), older libadwaita reads
@define-color. Only setting the old ones is why the window background
used to stay the same in every dark theme.
"""

THEMES = {
    "console": dict(label="Console (graphite)", scheme="dark", console=True,
                    bg="#0C0D0F", panel="#16181B", view="#101215", fg="#E4E6EA", border="#26292E",
                    header="#101215", sidebar="#121417",
                    accent="#33D17A", accent_bg="#1F5136", accent_fg="#FFFFFF", accent_press="#173D29",
                    warm="#F5B942", green="#33D17A", red="#FF4D4D", gray="#5C6168", teal="#4FD8F0",
                    title="#8E949C", call="#E4E6EA",
                    b_in="#1F2226", b_in_fg="#E4E6EA", b_out="#13261B", b_out_fg="#E4E6EA",
                    b_q="#22262B", b_q_fg="#C9D1D9", who="#8E949C",   # queued: graphite -- amber means encrypted
                    av_home=("#1F5136", "#E4E6EA"), av_station=("#22252A", "#9EF0C2"),
                    av_contact=("#2A1F0E", "#F5C76A"),
                    start="#1F7A49", stop="#B3262B", busy="#2D3137"),
    "amber": dict(label="Amber", scheme="dark",
                  bg="#121417", panel="#1a1d21", view="#0f1114", fg="#F3F1EC", border="#2c3036",
                  header="#0d0f11", sidebar="#16191c",
                  accent="#F2A93B", accent_bg="#F2A93B", accent_fg="#121417", accent_press="#c9862a",
                  warm="#F2A93B", green="#5cbf73", red="#ff6b5e", gray="#7d7a73", teal="#7cc4b8",
                  title="#F2A93B", call="#F3F1EC",
                  b_in="#1f2328", b_in_fg="#F3F1EC", b_out="#F2A93B", b_out_fg="#121417",
                  b_q="#2a2418", b_q_fg="#f2d29b", who="#F2A93B",
                  av_home=("#F2A93B", "#121417"), av_station=("#2c3036", "#F2A93B"),
                  av_contact=("#3a3126", "#F3F1EC"),
                  start="#2e7d4f", stop="#b23a2f", busy="#2c3036"),
    "dark": dict(label="Dark", scheme="dark",
                 bg="#222226", panel="#2e2e32", view="#1d1d20", fg="#f2f2f4", border="#3a3a40",
                 header="#2a2a2e", sidebar="#28282c",
                 accent="#78aeed", accent_bg="#3584e4", accent_fg="#ffffff", accent_press="#1c62c4",
                 warm="#ffa348", green="#5cc275", red="#ff7b63", gray="#8b8b93", teal="#62c3d3",
                 title="#78aeed", call="#f2f2f4",
                 b_in="#34343a", b_in_fg="#f2f2f4", b_out="#1c62c4", b_out_fg="#ffffff",
                 b_q="#3a2f17", b_q_fg="#f3d58f", who="#8cbaf2",
                 av_home=("#1c62c4", "#ffffff"), av_station=("#2f3b4d", "#cfe2ff"),
                 av_contact=("#3b2f4d", "#e6ccff"),
                 start="#26a269", stop="#c01c28", busy="#3a3a40"),
    "night": dict(label="Night (red)", scheme="dark",
                  bg="#000000", panel="#0c0000", view="#000000", fg="#ff6b5e", border="#3a0a07",
                  header="#060000", sidebar="#080000",
                  accent="#ff8a7e", accent_bg="#5a0c06", accent_fg="#ff8a7e", accent_press="#3d0703",
                  warm="#e0533f", green="#ff4a3a", red="#ff2a1f", gray="#6b1a14", teal="#ff7a6e",
                  title="#ff6b5e", call="#ff8a7e",
                  b_in="#120100", b_in_fg="#ff6b5e", b_out="#3d0703", b_out_fg="#ff8a7e",
                  b_q="#1c0200", b_q_fg="#ff7a6e", who="#ff8a7e",
                  av_home=("#3d0703", "#ff8a7e"), av_station=("#2a0503", "#ff6b5e"),
                  av_contact=("#1c0200", "#ff6b5e"),
                  start="#5a0c06", stop="#7a0f08", busy="#2a0503"),
    "light": dict(label="Light", scheme="light",
                  bg="#f6f6f8", panel="#ffffff", view="#fafafb", fg="#1f1f1f", border="#e0e0e4",
                  header="#ececf0", sidebar="#efeff3",
                  accent="#1a5fb4", accent_bg="#3584e4", accent_fg="#ffffff", accent_press="#1c62c4",
                  warm="#c64600", green="#26803a", red="#c01c28", gray="#77767b", teal="#0f7b8a",
                  title="#1a5fb4", call="#1f1f1f",
                  b_in="#ffffff", b_in_fg="#1f1f1f", b_out="#1c71d8", b_out_fg="#ffffff",
                  b_q="#fff4dc", b_q_fg="#4a3300", who="#1a5fb4",
                  av_home=("#1c71d8", "#ffffff"), av_station=("#dbeafe", "#1e3a8a"),
                  av_contact=("#f3e1ff", "#5b2a86"),
                  start="#26a269", stop="#c01c28", busy="#d0d0d6"),
    "classic": dict(label="Classic (teal)", scheme="dark",
                    bg="#12161a", panel="#1a1f24", view="#0c0f12", fg="#cfd8dc", border="#262d33",
                    header="#12161a", sidebar="#161b20",
                    accent="#00d9d9", accent_bg="#009a9a", accent_fg="#ffffff", accent_press="#00797a",
                    warm="#ff9500", green="#33cc66", red="#ff4444", gray="#5a6570", teal="#00d9d9",
                    title="#ff9500", call="#00d9d9",
                    b_in="#0e3b3d", b_in_fg="#cfd8dc", b_out="#4a2f08", b_out_fg="#cfd8dc",
                    b_q="#262c32", b_q_fg="#cfd8dc", who="#00d9d9",
                    av_home=("#0f5f5f", "#e9fbfb"), av_station=("#23384d", "#d8e8ff"),
                    av_contact=("#4a3420", "#ffe2c2"),
                    start="#1f8f4a", stop="#b71c1c", busy="#3a444d"),
}
CHOICES = [("console", "Console (graphite)"), ("amber", "Amber"), ("dark", "Dark"), ("night", "Night (red)"), ("light", "Light"),
           ("system", "Follow the system"), ("classic", "Classic (teal)")]
DEFAULT = "console"
# themes that were renamed: a station's saved choice keeps working (Dec 31: AG7JC -> Amber)
OLD_NAMES = {"ag7jc": "amber"}


def name_of(name):
    """The theme a saved choice means today (old names -> new); None -> the default."""
    return OLD_NAMES.get(name, name) if name else DEFAULT
SIZES = [(None, "Standard"), (1.0, "Small"), (1.2, "Large"), (1.4, "Larger"), (1.65, "Largest")]

# libadwaita colour name -> palette key (both the old @define-color and the new --variable)
NAMED = [
    ("accent_color", "accent"), ("accent_bg_color", "accent_bg"), ("accent_fg_color", "accent_fg"),
    ("window_bg_color", "bg"), ("window_fg_color", "fg"),
    ("view_bg_color", "view"), ("view_fg_color", "fg"),
    ("headerbar_bg_color", "header"), ("headerbar_fg_color", "fg"), ("headerbar_backdrop_color", "header"),
    ("headerbar_border_color", "border"),
    ("sidebar_bg_color", "sidebar"), ("sidebar_fg_color", "fg"), ("sidebar_backdrop_color", "sidebar"),
    ("sidebar_border_color", "border"),
    ("secondary_sidebar_bg_color", "sidebar"), ("secondary_sidebar_fg_color", "fg"),
    ("secondary_sidebar_backdrop_color", "sidebar"),
    ("card_bg_color", "panel"), ("card_fg_color", "fg"),
    ("popover_bg_color", "panel"), ("popover_fg_color", "fg"),
    ("dialog_bg_color", "panel"), ("dialog_fg_color", "fg"),
    ("thumbnail_bg_color", "panel"), ("thumbnail_fg_color", "fg"),
    ("destructive_bg_color", "stop"), ("success_bg_color", "start"),
    ("warning_color", "warm"), ("error_color", "red"), ("success_color", "green"), ("destructive_color", "red"),
]


# the security-plan level banner: background, text. Strong colours that read
# on any theme; the Night theme gets shades of red only (the level name is
# always written out, so colour is never the only sign).
BANNER = {"green": ("#2e7d4f", "#ffffff"), "blue": ("#1c62c4", "#ffffff"), "amber": ("#e0a020", "#141414"),
          "orange": ("#e66100", "#141414"), "red": ("#c01c28", "#ffffff"), "purple": ("#813d9c", "#ffffff"),
          "gray": ("#5e5c64", "#ffffff")}
BANNER_NIGHT = {"green": ("#1c0200", "#ff6b5e"), "blue": ("#1c0200", "#ff6b5e"), "amber": ("#3d0703", "#ff8a7e"),
                "orange": ("#3d0703", "#ff8a7e"), "red": ("#7a0f08", "#ffb3aa"), "purple": ("#3d0703", "#ff8a7e"),
                "gray": ("#120100", "#ff6b5e")}


def banner_css(p):
    colours = BANNER_NIGHT if p.get("label", "").startswith("Night") else BANNER
    out = [".level-banner { padding: 6px 12px; border-radius: 0; }",
           ".level-banner .lb-title { font-weight: bold; }",
           ".level-banner .lb-tag { font-weight: bold; font-family: monospace; padding: 0 6px;"
           " border: 1px solid currentColor; border-radius: 4px; }"]
    for k, (bg, fg) in colours.items():
        out.append(f"button.level-banner.lv-{k}, button.level-banner.lv-{k}:hover {{ background: {bg}; color: {fg}; }}")
    return "\n".join(out) + "\n"


def status_bar_css(p):
    """The icon status bar (status_bar_gtk) -- drawn in any theme's colours."""
    return f"""
.sbar {{ background: {p['header']}; padding: 3px 10px; border-bottom: 1px solid {p['border']}; }}
.sbar .sb-sep {{ min-width: 1px; min-height: 20px; background: {p['border']}; margin: 0 6px; }}
.sbar menubutton.sb-ic > button, .sbar .sb-audio > menubutton > button {{ padding: 4px 8px; min-height: 0; min-width: 0; border-radius: 8px; }}
.sbar .sb-dot {{ min-width: 7px; min-height: 7px; border-radius: 99px; background: {p['gray']}; margin: 0 -2px -2px 0; }}
.sbar .sb-dot.green  {{ background: {p['green']}; box-shadow: 0 0 6px {p['green']}; }}
.sbar .sb-dot.orange {{ background: {p['warm']};  box-shadow: 0 0 6px {p['warm']}; }}
.sbar .sb-dot.red    {{ background: {p['red']};   box-shadow: 0 0 6px {p['red']}; }}
.sbar menubutton.sb-ic.bad > button {{ background: alpha({p['red']}, 0.14); box-shadow: inset 0 0 0 1px alpha({p['red']}, 0.45); color: {p['red']}; }}
.sbar .sb-audio > menubutton.bad > button {{ background: alpha({p['red']}, 0.14); box-shadow: inset 0 0 0 1px alpha({p['red']}, 0.45); color: {p['red']}; }}
.sbar .sb-audio label {{ font-weight: bold; font-size: 0.9em; }}
.sbar .sb-words {{ font-weight: bold; font-size: 0.9em; }}
.sbar .sb-badge {{ background: {p['warm']}; color: #1A1206; border-radius: 8px; padding: 0 5px; font-size: 0.72em; font-weight: bold; margin: -3px -5px 0 0; }}
.sbar button.sb-net {{ background: alpha({p['warm']}, 0.14); box-shadow: inset 0 0 0 1px alpha({p['warm']}, 0.4); color: {p['warm']};
                      font-family: monospace; padding: 2px 10px; min-height: 0; border-radius: 8px; }}
.sbar button.sb-net.live {{ background: {p['warm']}; color: #1A1206; }}
.sbar button.sb-emcon {{ padding: 2px 8px; min-height: 0; }}
.sbar .sb-emcon-word {{ font-size: 0.75em; font-weight: bold; letter-spacing: 1px; color: {p['gray']}; }}
.sbar .sb-emcon-digit {{ font-family: "Share Tech Mono", monospace; font-size: 1.35em; color: {p['green']};
                        text-shadow: 0 0 8px alpha({p['green']}, 0.5); }}
.sbar .sb-clock {{ font-family: monospace; font-size: 0.88em; margin: 0 8px; }}
.sbar .sb-lamp {{ font-family: "Share Tech Mono", monospace; font-weight: bold; letter-spacing: 2px; padding: 3px 12px;
                 border-radius: 6px; border: 1px solid {p['border']}; color: {p['gray']}; }}
.sbar .sb-lamp.rx {{ background: alpha({p['green']}, 0.14); border-color: {p['green']}; color: {p['green']}; }}
.sbar .sb-lamp.tx {{ background: {p['red']}; border-color: {p['red']}; color: #FFFFFF; box-shadow: 0 0 12px {p['red']}; }}
.sbar .sb-enc {{ font-family: "Share Tech Mono", monospace; font-weight: bold; letter-spacing: 2px; padding: 3px 10px;
                border-radius: 6px; border: 1px solid alpha({p['warm']}, 0.5); color: alpha({p['warm']}, 0.75); }}
.sbar .sb-enc.live {{ background: alpha({p['warm']}, 0.16); border-color: {p['warm']}; color: {p['warm']}; }}
.sbar .sb-enc.clear {{ border-color: alpha({p['green']}, 0.6); color: {p['green']}; }}
.sbar .sb-enc.pending {{ border-color: {p['red']}; color: {p['red']}; }}
.sbar .sb-enc.mixed {{ border-style: dashed; color: alpha({p['warm']}, 0.6); }}   /* MIXED: may still go clear */
"""


def _lcd_css():
    """Console: the status bar's right side as one LCD panel, lit like the radio's frequency display."""
    return """
popover button.flat.current { background: rgba(84,214,138,0.14); color: #7DF0A8; }
popover button.sb-emcon-pick { padding: 4px 10px; }
button.flat.vhf-beacon-btn { padding: 0; min-height: 0; min-width: 0; background: none; box-shadow: none; }
button.flat.loc-level { padding: 0 2px; min-width: 16px; }
.sbar .sb-lcd { background-image: linear-gradient(180deg, #0B1116, #05070A); border: 1px solid #1B2630;
                border-radius: 8px; box-shadow: inset 0 0 14px rgba(0,0,0,0.8); padding: 1px 6px 1px 10px; }
.sbar .sb-lcd-sep { min-width: 1px; min-height: 18px; background: #1E2A31; }
.sbar .sb-lcd button.sb-net { background: none; box-shadow: none; padding: 0 2px; border-radius: 4px;
                              font-family: "Share Tech Mono", monospace; letter-spacing: 1px; color: #F5C76A;
                              text-shadow: 0 0 8px rgba(245,185,66,0.5); }
.sbar .sb-lcd button.sb-net.live { background: none; color: #FFE2A8; text-shadow: 0 0 10px rgba(245,185,66,0.8); }
.sbar .sb-lcd button.sb-net image { color: #F5C76A; }
.sbar .sb-lcd button.sb-emcon { padding: 0 2px; }
.sbar .sb-lcd .sb-emcon-word { font-family: "Share Tech Mono", monospace; letter-spacing: 2px; color: #6F8D99; }
.sbar .sb-lcd .sb-clock { font-family: "Share Tech Mono", monospace; font-size: 1.02em; letter-spacing: 1px;
                          margin: 0; color: #C8F6FF; text-shadow: 0 0 8px rgba(79,216,240,0.45); }
.sbar .sb-lcd .sb-lamp { background: none; border: 1px solid #26343D; padding: 1px 9px; margin: 3px 0;
                         color: #2C4048; }
.sbar .sb-lcd .sb-lamp.rx { border-color: #2E7D52; color: #7CE8AC; text-shadow: 0 0 8px rgba(51,209,122,0.6); }
.sbar .sb-lcd .sb-lamp.tx { background: #FF5A5F; border-color: #FF8A8E; color: #FFFFFF;
                            box-shadow: 0 0 12px rgba(255,90,95,0.6); }
.sbar .sb-lcd .sb-enc { background: none; border: 1px solid #8A6A28; padding: 1px 8px; margin: 3px 0;
                        color: #E0B457; }                         /* armed: plainly on, before any link */
.sbar .sb-lcd .sb-enc.live { border-color: #6B5320; color: #F5C76A; text-shadow: 0 0 8px rgba(245,185,66,0.6); }
.sbar .sb-lcd .sb-enc.clear { border-color: #2E7D52; color: #7CE8AC; text-shadow: 0 0 8px rgba(51,209,122,0.45); }
.sbar .sb-lcd .sb-enc.pending { border-color: #FF5A5F; color: #FF8A8E; text-shadow: 0 0 8px rgba(255,90,95,0.5); }
.sbar .sb-lcd .sb-enc.mixed { border: 1px dashed #6B5320; color: #A88440; }    /* MIXED, no link yet: not lit */
"""


def console_css(p):
    """Console only: graphite buttons with a light on top, glowing readouts in Share Tech Mono."""
    if not p.get("console"):
        return ""
    plain = ("window.ogc button:not(.flat):not(.suggested-action):not(.destructive-action)"
             ":not(.start-btn):not(.stop-btn):not(.busy-btn)")
    return f"""
{plain} {{ background-image: linear-gradient(#2D3137, #24272C); background-color: #24272C;
          border: 1px solid #363A41; color: #D7DBE0; box-shadow: inset 0 1px rgba(255,255,255,0.06); }}
{plain}:hover {{ background-image: linear-gradient(#33373D, #2A2D33); }}
{plain}:active {{ background-image: linear-gradient(#202328, #25282D); box-shadow: inset 0 2px 4px rgba(0,0,0,0.5); }}
{plain}:checked, {plain}.current, window.ogc .setup-btn.current, window.ogc .mode-btn:checked,
window.ogc .dest-btn:checked {{
    background-image: linear-gradient(#26332B, #1F2923); background-color: #1F2923; color: #FFFFFF;
    border: 1px solid #3F5A48; box-shadow: inset 0 3px 0 -1px {p['green']}, 0 0 8px alpha({p['green']}, 0.15); }}
window.ogc .boxed-list, window.ogc .card {{ border: 1px solid {p['border']}; }}
window.ogc headerbar {{ background-color: {p['header']}; }}
.ogc-title {{ font-family: "Share Tech Mono", monospace; letter-spacing: 2px; font-weight: normal; }}
.ogc-call  {{ font-family: "Share Tech Mono", monospace; }}
.big-readout, .panel-readout, .readout, .freq-dial label.freq-digit {{
    font-family: "Share Tech Mono", monospace; font-weight: normal; color: #C8F6FF;
    text-shadow: 0 0 10px rgba(79,216,240,0.55), 0 0 24px rgba(79,216,240,0.2); }}
.freq-dial label.freq-sel {{ box-shadow: inset 0 -3px {p['teal']}; }}
.freq-dial label.freq-hover {{ background-color: alpha({p['teal']}, 0.15); }}
.linkstate {{ font-family: "Share Tech Mono", monospace; letter-spacing: 1px; }}

/* the rig display (rig_display_gtk): a radio's screen set in a graphite bezel */
.rig-bezel {{ background-image: linear-gradient(#1E2125, #16181B); border: 1px solid #2E3238; border-radius: 14px;
              padding: 9px; box-shadow: inset 0 1px rgba(255,255,255,0.05), 0 6px 20px rgba(0,0,0,0.4); }}
.rig-screen {{ background-image: radial-gradient(ellipse at 30% 0%, #0B1116 0%, #05070A 60%); border: 1px solid #1B2630;
               border-radius: 9px; padding: 14px 18px; box-shadow: inset 0 0 30px rgba(0,0,0,0.8);
               font-family: "Share Tech Mono", monospace; color: #E8F4F8; }}
.rig-screen label {{ font-family: "Share Tech Mono", monospace; }}
.rig-tag {{ padding: 3px 9px; border-radius: 5px; border: 1px solid #26343D; font-size: 1.05em; letter-spacing: 1px;
            color: #E8F4F8; background-color: rgba(255,255,255,0.02); }}
.rig-tag.ghost {{ color: #1E2A31; border-color: #121A20; background-color: transparent; }}
.rig-tag.plain {{ color: #E8F4F8; }}
.rig-tag.dim {{ color: #3A4C56; border-color: #18222A; }}
.rig-tag.lit-amber {{ border-color: #6B5320; color: #F5C76A; }}
.rig-tag.mixed {{ border: 1px dashed #8A6A28; color: #C9A055; }}   /* MIXED, no link yet: on, but may still go clear */
.rig-tag.lit-amber.glow {{ background-color: rgba(245,185,66,0.16); border-color: #F5B942;
                           text-shadow: 0 0 8px rgba(245,185,66,0.6); }}      /* on an encrypted link */
.rig-tag.lit-red {{ border-color: #FF5A5F; color: #FF8A8E; text-shadow: 0 0 8px rgba(255,90,95,0.5); }}
.rig-tag.lit-cyan  {{ border-color: #2B8FA3; color: #8FE6F5; background-color: #08202A; }}
.rig-tag.lit-green {{ border-color: #2E7D52; color: #7CE8AC; }}
.rig-tag.rx {{ background-color: #12301F; border-color: {p['green']}; color: #9EF0C2; box-shadow: 0 0 10px alpha({p['green']}, 0.35); }}
.rig-tag.tx {{ background-color: {p['red']}; border-color: #FF8A8E; color: #FFFFFF; box-shadow: 0 0 14px alpha({p['red']}, 0.6); }}
.rig-band {{ font-size: 1.5em; letter-spacing: 2px; }}
.rig-scale {{ color: #C9E6EE; font-size: 0.9em; }}
.rig-scale.over {{ color: #FF6464; }}
.rig-seg {{ min-height: 18px; border-radius: 1px; background-color: #0D2A33; }}
.rig-seg.over {{ background-color: #3A1214; }}
.rig-seg.on {{ background-color: #2FC4E0; box-shadow: 0 0 6px rgba(47,196,224,0.6); }}
.rig-seg.over.on {{ background-color: #FF4D4D; box-shadow: 0 0 6px rgba(255,77,77,0.6); }}
.rig-sval {{ background-color: #000000; border: 1px solid #2A3A44; border-radius: 6px; padding: 4px 10px; font-size: 1.4em; }}
.rig-word {{ color: #C9E6EE; font-size: 1.15em; }}
.rig-offset {{ color: #8FE6F5; }}
.rig-offset.ghost {{ color: #1E2A31; }}
.rig-info {{ color: #6F8D99; }}
.rig-info.hi {{ color: #8FE6F5; }}
.rig-info.enc {{ color: #F5C76A; text-shadow: 0 0 8px rgba(245,185,66,0.55); }}   /* encrypted link */
.lk-segs .rig-seg {{ min-height: 9px; min-width: 7px; }}            /* the two-way link meter */
.rig-seg.lk-seg.on.lk-good {{ background-color: #3FD58A; box-shadow: 0 0 6px rgba(63,213,138,0.55); }}
.rig-seg.lk-seg.on.lk-fair {{ background-color: #F5B942; box-shadow: 0 0 6px rgba(245,185,66,0.55); }}
.rig-seg.lk-seg.on.lk-poor {{ background-color: #FF4D4D; box-shadow: 0 0 6px rgba(255,77,77,0.55); }}
.rig-freq label {{ font-size: 4.2em; color: #C8F6FF; text-shadow: 0 0 14px rgba(79,216,240,0.6), 0 0 34px rgba(79,216,240,0.25); }}
.rig-freq label.freq-dot {{ color: #4FD8F0; }}
.rig-freq label:last-child {{ font-size: 1.3em; color: #8FE6F5; text-shadow: none; }}
.rig-bezel.compact .rig-freq label {{ font-size: 3.4em; }}
.rig-bezel.tight .rig-freq label {{ font-size: 2.5em; }}
.rig-bezel.compact .rig-freq label:last-child, .rig-bezel.tight .rig-freq label:last-child {{ font-size: 1.1em; }}
.rig-bezel.compact .vhf-freq {{ font-size: 3.4em; }}
.rig-bezel.tight .vhf-freq {{ font-size: 2.5em; }}
.rig-bezel.tight button.rig-hw {{ letter-spacing: 0; padding: 8px 2px; font-size: 0.85em; }}
.rig-bezel.tight .rig-screen {{ padding: 10px 12px; }}
.rig-bezel.compact .rig-freq, .rig-bezel.tight .rig-freq {{ margin-top: 4px; }}
button.rig-tag.press {{ min-height: 0; min-width: 0; font-weight: normal; }}
button.rig-tag.press:hover {{ background-color: rgba(79,216,240,0.10); }}
button.rig-tag.press.ghost:hover {{ background-color: transparent; }}
.rig-side {{ min-width: 128px; padding: 4px 2px; }}
.rig-caption {{ font-family: "Share Tech Mono", monospace; font-size: 0.8em; letter-spacing: 3px; color: {p['teal']}; }}
.rig-sep {{ background-color: #2E3238; margin: 4px 0; }}
button.rig-hw {{ font-family: "Share Tech Mono", monospace; letter-spacing: 2px; padding: 10px 16px; }}
.rig-side button.rig-hw {{ padding: 10px 6px; }}
button.rig-hw.rs-btn {{ padding: 9px 14px; }}   /* Dec 20: the same mono hardware look as the rig's buttons */
button.rig-hw.on {{ box-shadow: inset 3px 0 0 {p['teal']}, inset 0 1px rgba(255,255,255,0.07); color: #FFFFFF; }}
button.rig-hw.net {{ color: {p['warm']}; border-color: #6B4A16; }}

/* radio tabs and the VHF screen (vhf_display_gtk) */
.rig-tabs togglebutton.rig-tab, .rig-tabs button.rig-tab {{ font-family: "Share Tech Mono", monospace; letter-spacing: 1px;
                       padding: 6px 14px; }}
.rig-tab .sb-dot {{ min-width: 8px; min-height: 8px; border-radius: 99px; background: {p['gray']}; }}
.rig-tab .sb-dot.green  {{ background: {p['green']}; box-shadow: 0 0 6px {p['green']}; }}
.rig-tab .sb-dot.orange {{ background: {p['warm']}; box-shadow: 0 0 6px {p['warm']}; }}
.rig-tab .sb-dot.red    {{ background: {p['red']}; box-shadow: 0 0 6px {p['red']}; }}
.vhf-reminder {{ border: 1px solid #6B5320; border-radius: 5px; padding: 2px 3px 2px 10px; }}
.vhf-reminder .vhf-reminder-text {{ color: #F5C76A; font-family: "Share Tech Mono", monospace; }}
.vhf-reminder.warn {{ border-color: {p['red']}; background-color: alpha({p['red']}, 0.12); }}
.vhf-reminder.warn .vhf-reminder-text {{ color: #FF8A8E; }}
button.vhf-confirm {{ font-family: "Share Tech Mono", monospace; padding: 2px 10px; min-height: 0;
                     background-image: none; background-color: #2A1F0E; border: 1px solid #6B5320; color: #FFE2A8; }}
.vhf-freq {{ font-family: "Share Tech Mono", monospace; font-size: 4.2em; color: #9FCFD8;
             text-shadow: 0 0 10px rgba(79,216,240,0.3); }}
.vhf-mhz {{ font-family: "Share Tech Mono", monospace; font-size: 1.3em; color: #8FE6F5; }}

/* the slim radio strip (rig_strip_gtk) across Messages */
.rig-bezel.strip {{ padding: 6px; border-radius: 12px; }}
.rig-screen.strip {{ padding: 8px 14px; }}
.strip-freq {{ font-family: "Share Tech Mono", monospace; font-size: 1.9em; color: #C8F6FF;
               text-shadow: 0 0 10px rgba(79,216,240,0.55); }}
.strip-segs {{ min-width: 130px; }}
.strip-segs .rig-seg {{ min-height: 12px; }}

/* Radio page in Console: HF USE under the screen; the radio picker beside the HF tab */
.hf-use {{ margin: 4px 2px; }}
button.setup-btn.rs-switch {{ font-family: "Share Tech Mono", monospace; letter-spacing: 1px; font-size: 0.9em;
                             padding: 6px 0; }}
.hf-use button.setup-btn {{ font-family: "Share Tech Mono", monospace; letter-spacing: 2px; padding: 8px 0; }}
.rig-tabs menubutton.pick > button {{ padding: 6px 8px; min-width: 0; }}

/* Plan & Nets (net_display_gtk) */
.plan-digit {{ font-family: "Share Tech Mono", monospace; font-size: 3.4em; min-width: 44px; }}
.plan-digit.green  {{ color: #9EF0C2; text-shadow: 0 0 12px alpha({p['green']}, 0.5); }}
.plan-digit.orange {{ color: #FFE2A8; text-shadow: 0 0 12px alpha({p['warm']}, 0.5); }}
.plan-digit.red    {{ color: #FF8A8E; text-shadow: 0 0 12px alpha({p['red']}, 0.5); }}
.plan-seg {{ min-height: 6px; border-radius: 3px; background-color: #24272C; }}
.plan-seg.green {{ background-color: {p['green']}; box-shadow: 0 0 6px alpha({p['green']}, 0.5); }}
.plan-seg.orange {{ background-color: {p['warm']}; }}
.plan-seg.red {{ background-color: {p['red']}; }}
.pace-letter {{ font-family: "Share Tech Mono", monospace; font-size: 1.4em; color: {p['teal']}; min-width: 22px; }}
.net-name {{ font-family: "Share Tech Mono", monospace; font-size: 1.9em; letter-spacing: 1px; color: #E8F4F8; margin-top: 8px; }}
.net-cd-word {{ font-family: "Share Tech Mono", monospace; color: {p['warm']}; margin-bottom: 10px; }}
.net-cd {{ font-family: "Share Tech Mono", monospace; font-size: 5.4em; color: #FFE2A8;
           text-shadow: 0 0 14px alpha({p['warm']}, 0.55), 0 0 34px alpha({p['warm']}, 0.2); }}
.rig-bezel.compact .net-cd {{ font-size: 4em; }}
.rig-bezel.tight .net-cd {{ font-size: 2.8em; }}
.rig-bezel.tight .net-name {{ font-size: 1.4em; }}
.rig-caption.amber {{ color: {p['warm']}; }}
button.rig-hw.on-amber {{ box-shadow: inset 3px 0 0 {p['warm']}, inset 0 1px rgba(255,255,255,0.07); color: #FFFFFF; }}
.net-card {{ padding: 14px 16px; margin: 0; }}
.net-row {{ padding: 8px 6px; border-bottom: 1px solid #202328; border-radius: 6px; }}
.net-row.next {{ background-color: alpha({p['warm']}, 0.07); }}
.net-state.done {{ color: {p['green']}; }}
.net-state.live, .net-state.next {{ color: {p['warm']}; font-weight: bold; }}
.net-state.later {{ color: {p['gray']}; }}
.net-overlap {{ font-family: "Share Tech Mono", monospace; font-size: 0.75em; letter-spacing: 1px; color: {p['warm']};
                border: 1px solid alpha({p['warm']}, 0.45); border-radius: 4px; padding: 0 5px; margin: 0 6px; }}

/* Systems: Station dashboard (station_dash_gtk) */
.dash-bezel {{ margin: 2px; }}
.dash-screen {{ padding: 12px 16px; }}
.dash-row {{ padding: 2px 0; }}
.dash-screen .rig-tag {{ font-size: 0.95em; padding: 2px 8px; }}
.dash-big {{ font-family: "Share Tech Mono", monospace; font-size: 1.5em; letter-spacing: 1px; color: #E8F4F8; }}
.dash-big.ok {{ color: #9EF0C2; text-shadow: 0 0 10px alpha({p['green']}, 0.4); }}
.dash-big.warn {{ color: #FFE2A8; text-shadow: 0 0 10px alpha({p['warm']}, 0.4); }}
button.rig-hw.small {{ padding: 2px 10px; min-height: 0; font-size: 0.8em; letter-spacing: 1px; }}
button.rig-hw:disabled {{ color: #4A4E55; }}

/* the navigation rail (nav_rail_gtk) */
.nav-rail {{ background-color: #121417; border-right: 1px solid #24272C; padding: 12px 6px; min-width: 76px; }}
.rail-logo {{ background-color: #1C1F23; border: 1px solid #2E3238; border-radius: 10px; padding: 9px;
             margin-bottom: 10px; color: {p['green']}; }}
.nav-rail button.rail-item {{ padding: 9px 4px; border-radius: 10px; color: #8E949C; min-width: 64px; }}
.nav-rail menubutton.rail-item > button {{ padding: 9px 4px; border-radius: 10px; color: #8E949C; min-width: 64px; }}
.nav-rail button.rail-item:checked {{ background-color: #22252A; color: #FFFFFF; box-shadow: inset 3px 0 {p['green']}; }}
.nav-rail .rail-label {{ font-size: 0.75em; }}
.nav-rail .rail-dot {{ min-width: 8px; min-height: 8px; border-radius: 4px; background-color: {p['green']}; }}
.nav-rail.compact button.rail-item, .nav-rail.compact menubutton.rail-item > button {{ padding: 8px 4px; }}
.bubble .who {{ font-weight: normal; font-size: 0.8em; color: {p['who']}; margin-bottom: 2px; }}

/* Messages in Console: the list and the conversation as two cards, the mockup's row layout */
window.ogc .msg-card {{ background-color: {p['panel']}; border: 1px solid {p['border']}; border-radius: 12px; margin: 6px; }}
window.ogc .msg-card .navigation-sidebar {{ background: transparent; }}
window.ogc .msg-card .chat {{ background: transparent; }}
window.ogc navigation-split-view > widget > navigation-view {{ background: transparent; }}
.conv-name {{ font-weight: bold; }}
/* Messages rows (msg_rows): a badge per kind, coloured by path -- teal HF, amber via home, green VHF */
.conv-badge {{ min-width: 32px; min-height: 32px; border-radius: 8px; border: 1px solid #22303A;
               background-color: #0B1116; }}
.conv-badge image {{ -gtk-icon-size: 16px; }}
.conv-badge.hf image {{ color: #8FE6F5; }}
.conv-badge.out image {{ color: #F5C76A; }}
.conv-badge.out {{ border-color: #3A2E14; }}
.conv-badge.vhf image {{ color: #7CE8AC; }}
.conv-badge.live {{ border-color: {p['green']}; box-shadow: 0 0 6px alpha({p['green']}, 0.45); }}
.conv-name.unread {{ color: #FFFFFF; }}
.msg-caption {{ margin: 12px 8px 2px 8px; }}
/* a conversation's header as a slim screen (Dec 20) */
box.conv-lcd {{ background-image: radial-gradient(ellipse at 30% 0%, #0B1116 0%, #05070A 60%);
                border: 1px solid #1B2630; border-radius: 9px; margin: 8px 8px 4px 8px; padding: 6px 10px;
                box-shadow: inset 0 0 20px rgba(0,0,0,0.7); }}
.conv-lcd-title {{ font-family: "Share Tech Mono", monospace; font-size: 1.25em; letter-spacing: 1px; color: #E8F4F8; }}
box.conv-lcd .rig-tag {{ font-size: 0.85em; padding: 2px 7px; }}
row.msg-caption-row {{ background: none; min-height: 0; }}
.conv-band {{ font-family: "Share Tech Mono", monospace; font-size: 0.75em; color: {p['gray']};
             border: 1px solid {p['border']}; border-radius: 4px; padding: 0 4px; }}
.conv-dot.vhf {{ background: {p['teal']}; box-shadow: 0 0 6px alpha({p['teal']}, 0.6); }}
window.ogc box.msg-seg {{ background-color: #0F1113; border: 1px solid #2A2D33; border-radius: 8px; padding: 3px; }}
window.ogc box.msg-seg > button.flat {{ padding: 3px 12px; min-height: 0; border-radius: 6px; margin: 0 1px;
                                       font-size: 0.85em; font-weight: bold; color: {p['title']}; }}
window.ogc box.msg-seg > button.flat:checked {{ background-color: #2D3137; color: #FFFFFF;
                                               box-shadow: inset 0 -2px {p['green']}; }}
.conv-time {{ font-family: "Share Tech Mono", monospace; font-size: 0.85em; color: {p['gray']}; }}
.conv-dot {{ min-width: 9px; min-height: 9px; border-radius: 99px; background: {p['gray']}; }}
.conv-dot.green  {{ background: {p['green']}; box-shadow: 0 0 6px {p['green']}; }}
.conv-dot.orange {{ background: {p['warm']}; box-shadow: 0 0 6px {p['warm']}; }}
.conv-dot.red    {{ background: {p['red']}; box-shadow: 0 0 6px {p['red']}; }}
.conv-dot.cyan   {{ background: #4FD8F0; box-shadow: 0 0 6px #4FD8F0; }}
.map-frame {{ border-radius: 12px; border: 1px solid #26292E; }}
.map-plot {{ border-radius: 12px; }}
.map-seg {{ background: alpha(#121418, 0.85); }}
.map-btn {{ min-width: 40px; min-height: 40px; padding: 0; }}
button.rig-hw.map-btn, menubutton.map-btn > button {{ padding: 8px; min-width: 40px; min-height: 40px; }}
.map-list {{ padding: 10px 6px; }}
.map-list-head {{ padding: 0 8px 4px; }}
.map-row {{ padding: 8px 10px; border-radius: 8px; }}
.map-row.current {{ background: #22252A; box-shadow: inset 3px 0 {p['green']}; }}
.map-row.stale {{ opacity: 0.5; }}
.map-call, .map-card-call {{ font-family: monospace; font-weight: 600; }}
.map-card-call {{ font-size: 1.1em; }}
.map-card-val {{ font-family: monospace; }}
.map-src {{ font-size: 0.75em; font-weight: 600; letter-spacing: 1px; padding: 0 5px; border-radius: 4px; }}
.map-src.hf {{ color: #F5C76A; border: 1px solid #6B5320; }}
.map-src.aprs {{ color: #8FE6F5; border: 1px solid #2B6F7E; }}
.map-src.me {{ color: #9EF0C2; border: 1px solid #2E6B47; }}
.map-card {{ background: alpha(#121418, 0.92); border: 1px solid alpha(#ffffff, 0.09); border-radius: 10px; padding: 12px 14px; }}
.map-note {{ background: alpha(#121418, 0.85); border-radius: 8px; padding: 8px 10px; color: #C9CDD3; }}
.map-pin-dot {{ min-width: 10px; min-height: 10px; border-radius: 99px 99px 99px 0; background: #C9CDD3; }}
.map-pin-dot.meet, .map-src.mark-meet {{ background: {p['green']}; }}
.map-pin-dot.hazard, .map-src.mark-hazard {{ background: #FF6B6B; }}
.map-pin-dot.water, .map-src.mark-water {{ background: #4FA8F0; }}
.map-pin-dot.camp, .map-src.mark-camp {{ background: #F5B942; }}
.map-pin-dot.note, .map-src.mark-note {{ background: #C9CDD3; }}
.map-src.mark-meet, .map-src.mark-hazard, .map-src.mark-water, .map-src.mark-camp, .map-src.mark-note {{ color: #0C0D0F; }}
.map-shared {{ border: 1px solid #2A2D33; border-radius: 10px; padding: 8px 10px; margin-top: 4px; }}
.map-caution {{ color: #F5B942; }}
.map-attrib {{ font-size: 0.75em; color: #8E949C; background: alpha(#0C0D0F, 0.7); padding: 1px 6px; border-radius: 4px; }}
.map-shared.forwarded {{ border-style: dashed; }}
.conv-dot.contact {{ background: transparent; box-shadow: inset 0 0 0 1.5px {p['gray']}; }}
.conv-new {{ background: {p['warm']}; color: #1A1206; border-radius: 9px; padding: 0 7px; font-size: 0.72em; font-weight: bold; }}
window.ogc .navigation-sidebar row:selected {{ background-color: #22252A; box-shadow: inset 3px 0 {p['green']}; }}
window.ogc .navigation-sidebar row:selected:hover {{ background-color: #262A2F; }}
.bubble.in {{ border-radius: 12px 12px 12px 4px; }}
.bubble.out, .bubble.queued {{ border-radius: 12px 12px 4px 12px; }}
.bubble.out {{ border: 1px solid #2E6B47; }}
.bubble.queued {{ border: 1px dashed #4A5058; }}
.bubble.enc {{ border: 1px solid #F5B942; box-shadow: 0 0 8px rgba(245,185,66,0.18); }}
.bubble.enc-wait {{ border: 1px solid alpha(#F5B942, 0.55); }}   /* queued, goes only encrypted (Dec 20) */
.bubble .enc-tag {{ color: #F5C76A; font-family: "Share Tech Mono", monospace; font-size: 0.75em; letter-spacing: 1px;
                    margin-top: 3px; }}
.bubble .enc-tag image {{ -gtk-icon-size: 12px; }}
.bubble.held {{ border: 1px dashed #F5B942; }}
.bubble .enc-tag.waiting {{ color: #FFE2A8; }}
.bubble .bubble-time {{ font-family: "Share Tech Mono", monospace; font-size: 0.8em; }}
.bubble .bubble-lock {{ color: #F5C76A; -gtk-icon-size: 12px; }}
.bubble .bubble-foot {{ font-size: 0.75em; opacity: 0.65; margin-top: 2px; }}
/* the lock beside SEND, lit: amber. A GTK4 toggle button's node is 'button' (the old 'togglebutton'
   selector never matched, so it lit green like any other); the :not()s outweigh Console's lit-button rule */
window.ogc button.enc-only:checked:not(.flat):not(.suggested-action):not(.destructive-action):not(.start-btn):not(.stop-btn):not(.busy-btn),
button.enc-only:checked {{ background-image: none; background-color: #2A1F0E; color: #F5C76A;
                          border: 1px solid #F5B942; box-shadow: 0 0 8px rgba(245,185,66,0.25); }}
window.ogc .compose button.rig-hw {{ padding: 0 18px; min-width: 90px; }}
window.ogc .compose entry {{ background-color: #0F1113; border: 1px solid #2A2D33; border-radius: 9px; min-height: 40px; }}
window.ogc .compose entry:focus-within {{ border-color: {p['teal']}; }}

/* the radio settings panel (radio_settings_gtk) */
.rs-panel {{ background-color: #15171A; border-left: 1px solid #2E3238; box-shadow: -20px 0 60px rgba(0,0,0,0.5); }}
.rs-head {{ padding: 16px 18px; border-bottom: 1px solid #24272C; background-color: #15171A; }}
.rs-title {{ font-weight: bold; font-size: 1.15em; }}
.rs-sub, .rs-note {{ color: #7E848C; font-size: 0.9em; }}
.rs-section {{ font-size: 0.75em; font-weight: bold; letter-spacing: 2px; color: #7E848C; margin-top: 14px; }}
.rs-row {{ padding: 4px 0; }}
.rs-value {{ font-family: monospace; color: #A9AEB5; }}
.rs-bar {{ min-height: 12px; }}
.rs-seg {{ min-height: 12px; border-radius: 2px; background-color: rgba(255,255,255,0.08); }}
.rs-seg.on {{ background-color: {p['green']}; box-shadow: 0 0 4px alpha({p['green']}, 0.5); }}
.rs-chip {{ padding: 3px 9px; border-radius: 7px; background-color: #1C1F23; border: 1px solid #2E3238; font-size: 0.9em; }}
.rs-chip.off {{ color: #5C6168; }}
.rs-chip .sb-dot, .rs-check .sb-dot, .rs-head .sb-dot {{ min-width: 8px; min-height: 8px; border-radius: 99px; background: {p['gray']}; }}
.rs-chip .sb-dot.green, .rs-check .sb-dot.green, .rs-head .sb-dot.green {{ background: {p['green']}; box-shadow: 0 0 6px {p['green']}; }}
.rs-check .sb-dot.red {{ background: {p['red']}; box-shadow: 0 0 6px {p['red']}; }}
.rs-check {{ padding: 6px 0; border-bottom: 1px solid #141C22; }}
/* the outbox: encrypted-only mail waiting apart, in amber (Dec 20) */
list.boxed-list.outbox-held {{ border: 1px dashed alpha({p['warm']}, 0.7); box-shadow: none; }}
list.boxed-list.outbox-held > row.held-row {{ background-color: alpha({p['warm']}, 0.08); }}
image.held-lock {{ color: {p['warm']}; }}
list.boxed-list.outbox-enc {{ border: 1px solid alpha({p['warm']}, 0.55); box-shadow: none; }}
.rig-tag.small-tag {{ font-size: 0.8em; padding: 1px 6px; }}
/* Radio settings as small LCDs (Dec 20) */
.rs-head box.conv-lcd {{ margin: 0; }}
.rs-card {{ margin: 0; }}
.rs-ctl {{ padding: 2px 6px 4px 6px; }}
.rs-lcd-val {{ font-family: "Share Tech Mono", monospace; }}
.rs-card .rig-tag {{ font-size: 0.85em; padding: 2px 7px; }}
.rs-head .rig-tag {{ font-size: 0.8em; padding: 1px 6px; }}
button.rs-x {{ min-height: 0; min-width: 0; padding: 0 4px; color: #6F8D99; }}
.rs-foot {{ padding: 12px 18px; border-top: 1px solid #24272C; }}
"""


def resolve(name, system_dark=True):
    """The palette for a theme name ('system' -> dark or light)."""
    if name == "system":
        return THEMES["dark" if system_dark else "light"]
    return THEMES.get(name_of(name)) or THEMES[DEFAULT]


def css(p):
    old = "\n".join(f"@define-color {n} {p[k]};" for n, k in NAMED)
    new = "\n".join(f"  --{n.replace('_', '-')}: {p[k]};" for n, k in NAMED)
    return f"""
{old}

:root {{
{new}
}}

/* belt and braces: the big surfaces painted directly too */
window.ogc, window.ogc .background {{ background-color: {p['bg']}; color: {p['fg']}; }}
window.ogc headerbar {{ background-color: {p['header']}; color: {p['fg']}; box-shadow: inset 0 -1px {p['border']}; }}
window.ogc viewswitcherbar, window.ogc .toolbar {{ background-color: {p['header']}; }}
window.ogc preferencespage, window.ogc preferencespage > scrolledwindow {{ background-color: {p['bg']}; }}
window.ogc .boxed-list, window.ogc .card, window.ogc list.boxed-list > row {{ background-color: {p['panel']}; color: {p['fg']}; }}
window.ogc .navigation-sidebar {{ background-color: {p['sidebar']}; color: {p['fg']}; }}
window.ogc .navigation-sidebar > row:selected {{ background-color: alpha({p['accent_bg']}, 0.25); }}
window.ogc entry, window.ogc textview text {{ color: {p['fg']}; }}
window.ogc switch:checked {{ background-color: {p['accent_bg']}; }}
window.ogc button.suggested-action, window.ogc button.suggested-action:checked {{
    background-color: {p['accent_bg']}; color: {p['accent_fg']}; }}
window.ogc togglebutton:checked, window.ogc button:checked {{ background-color: {p['accent_bg']}; color: {p['accent_fg']}; }}
window.ogc popover > contents, window.ogc popover > arrow {{ background-color: {p['panel']}; color: {p['fg']}; }}

.ogc-title {{ color: {p['title']}; font-family: monospace; font-weight: bold; letter-spacing: 1px; }}
.ogc-call  {{ color: {p['call']}; font-family: monospace; font-weight: bold; }}
.mono      {{ font-family: monospace; }}
.readout   {{ font-family: monospace; color: {p['accent']}; }}
.dimmed    {{ opacity: 0.68; }}
.c-gray    {{ color: {p['gray']}; }}
.c-green   {{ color: {p['green']}; }}
.c-red     {{ color: {p['red']}; }}
.c-orange  {{ color: {p['warm']}; }}
.c-teal    {{ color: {p['teal']}; }}

.light {{ min-width: 12px; min-height: 12px; border-radius: 999px; background: {p['gray']}; }}
.light.green  {{ background: {p['green']};  box-shadow: 0 0 6px {p['green']}; }}
.light.red    {{ background: {p['red']};    box-shadow: 0 0 6px {p['red']}; }}
.light.orange {{ background: {p['warm']};   box-shadow: 0 0 6px {p['warm']}; }}
.light.teal   {{ background: {p['teal']};   box-shadow: 0 0 6px {p['teal']}; }}

.status-strip {{ background: {p['panel']}; padding: 4px 10px; border-bottom: 1px solid {p['border']}; }}
.status-strip label {{ font-size: 0.9em; }}
.status-line {{ padding: 6px 12px; }}
.status-line label {{ font-size: 0.95em; }}
.linkstate {{ font-family: monospace; font-weight: bold; }}

.chat {{ background: {p['view']}; }}
.bubble {{ border-radius: 14px; padding: 6px 12px; }}
.bubble.in     {{ background: {p['b_in']}; color: {p['b_in_fg']}; border: 1px solid {p['border']}; }}
.bubble.out    {{ background: {p['b_out']}; color: {p['b_out_fg']}; }}
.bubble.queued {{ background: {p['b_q']}; color: {p['b_q_fg']}; }}
/* Dec 20: amber means encrypted -- queued to go encrypted, or held for an encrypted link */
.bubble.queued.enc-wait {{ background: #2A1F0E; color: #F5C76A; border: 1px solid #F5B942; }}
.bubble.queued.held {{ background: #241A0C; color: #F5C76A; border: 1px dashed #F5B942; }}
.bubble .meta  {{ font-size: 0.8em; opacity: 0.75; }}
.enc-meta {{ color: #F5C76A; opacity: 1; }}       /* came over an encrypted link (amber, like ENC) */
.bubble .who   {{ font-weight: bold; color: {p['who']}; }}
.bubble.out .who, .bubble.queued .who {{ color: inherit; }}
.compose {{ padding: 6px; background: {p['panel']}; border-top: 1px solid {p['border']}; }}
.avatar-home, .avatar-station, .avatar-contact {{ border-radius: 20px; font-weight: bold; }}
.avatar-home    {{ background: {p['av_home'][0]}; color: {p['av_home'][1]}; }}
.avatar-station {{ background: {p['av_station'][0]}; color: {p['av_station'][1]}; }}
.avatar-contact {{ background: {p['av_contact'][0]}; color: {p['av_contact'][1]}; }}
.big-readout {{ font-family: monospace; font-size: 2em; font-weight: bold; color: {p['accent']}; }}
.freq-dial label.freq-digit {{ padding: 0 1px; border-radius: 4px; }}
.freq-dial label.freq-hover {{ background-color: alpha({p['accent']}, 0.18); }}
.freq-dial label.freq-sel {{ box-shadow: inset 0 -3px {p['accent']}; }}
.freq-dial:focus-visible {{ outline: 1px dashed alpha({p['accent']}, 0.6); }}
.panel-readout {{ font-family: monospace; font-size: 1.5em; font-weight: bold; color: {p['accent']}; }}

/* solid colors replace libadwaita's own hover/pressed shading, so give
   them their own -- otherwise a tap looks like nothing happened */
.start-btn, .stop-btn, .busy-btn {{ color: white; font-weight: bold; background-image: none;
                                    transition: background-color 90ms, box-shadow 90ms; }}
.start-btn         {{ background-color: {p['start']}; }}
.start-btn:hover   {{ box-shadow: inset 0 0 0 100px rgba(255,255,255,0.08); }}
.start-btn:active  {{ box-shadow: inset 0 3px 6px rgba(0,0,0,0.55); }}
.stop-btn          {{ background-color: {p['stop']}; }}
.stop-btn:hover    {{ box-shadow: inset 0 0 0 100px rgba(255,255,255,0.08); }}
.stop-btn:active   {{ box-shadow: inset 0 3px 6px rgba(0,0,0,0.55); }}
.busy-btn, .busy-btn:disabled {{ background-color: {p['busy']}; color: {p['fg']}; }}
.start-btn:disabled, .stop-btn:disabled {{ opacity: 0.5; }}
.mode-btn:checked {{ background: {p['accent_bg']}; color: {p['accent_fg']}; }}
.setup-btn {{ font-weight: bold; min-width: 64px; }}
.setup-btn.current {{ background-color: {p['accent_bg']}; color: {p['accent_fg']}; }}
.setup-btn:active {{ background-color: {p['accent_press']}; color: {p['accent_fg']};
                     box-shadow: inset 0 3px 6px rgba(0,0,0,0.55); }}
.hf-label {{ font-weight: bold; color: {p['gray']}; }}
.dest-btn:checked {{ background: {p['accent_bg']}; color: {p['accent_fg']}; }}

textview.log, textview.netstat {{ font-family: monospace; font-size: 0.85em; }}
.heard-head label {{ font-weight: bold; color: {p['gray']}; }}
""" + banner_css(p) + status_bar_css(p) + console_css(p) + (_lcd_css() if p.get("console") else "")
