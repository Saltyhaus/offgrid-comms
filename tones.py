"""CTCSS and DCS tones: parse what a person types, and write it back.

On its own so home (HBlinkX) can copy one file for comm_plans.py without the
UV-PRO's Bluetooth code (Dec 27). uvpro_channels.py imports these.

    parse_tone("100")  -> 10000   (CTCSS in hundredths of a Hz)
    parse_tone("D023") -> 23      (DCS code)
    tone_text(10000)   -> "100.0";  tone_text(23) -> "D023";  0 / "" -> no tone
"""
import re

CTCSS = [67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2,
         110.9, 114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2, 165.5,
         167.9, 171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5, 206.5, 210.7,
         218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1]
DCS = [23, 25, 26, 31, 32, 36, 43, 47, 51, 53, 54, 65, 71, 72, 73, 74, 114, 115, 116, 122, 125, 131, 132,
       134, 143, 145, 152, 155, 156, 162, 165, 172, 174, 205, 212, 223, 225, 226, 243, 244, 245, 246, 251,
       252, 255, 261, 263, 265, 266, 271, 274, 306, 311, 315, 325, 331, 332, 343, 346, 351, 356, 364, 365,
       371, 411, 412, 413, 423, 431, 432, 445, 446, 452, 454, 455, 462, 464, 465, 466, 503, 506, 516, 523,
       526, 532, 546, 565, 606, 612, 624, 627, 631, 632, 654, 662, 664, 703, 712, 723, 731, 732, 734, 743, 754]


def parse_tone(text):
    """'' / 0 / 'off' -> 0; '100' or '100.0' -> CTCSS; 'D023' / '023N' / DCS-looking ints -> DCS.
    The radio's CSV writes CTCSS with a decimal point (71.9) and DCS as a plain number (23)."""
    t = str(text).strip().upper().replace(" ", "")
    if t in ("", "0", "OFF", "NONE", "-"):
        return 0
    m = re.fullmatch(r"D?(\d{1,3})[NI]?", t)
    if m and (t.startswith("D") or t.endswith(("N", "I")) or "." not in t):
        n = int(m.group(1))
        if t.startswith("D") or t.endswith(("N", "I")) or n in DCS:
            if n not in DCS:
                raise ValueError(f"DCS {n:03d} isn't a DCS code")
            return n
    try:
        f = float(t)
    except ValueError:
        raise ValueError(f"'{text}' isn't a tone (100.0 or D023)")
    if round(f, 1) not in CTCSS:
        raise ValueError(f"{f} isn't a CTCSS tone")
    return int(round(f * 100))


def tone_text(v):
    if not v:
        return ""
    return f"D{v:03d}" if v < 6700 else f"{v / 100:.1f}"
