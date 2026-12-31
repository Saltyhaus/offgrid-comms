"""
Fonts that ship with OffGrid Comms (assets/fonts), made available to this
app only -- nothing is installed on the computer. Today that's Share Tech
Mono (SIL Open Font License, assets/fonts/ShareTechMono-OFL.txt), the
squared instrument-style face the Console theme uses for the frequency and
other readouts.

Must run before GTK opens the display: fontconfig is told about the files
(FcConfigAppFontAddFile), and Pango picks them up when it builds its font
list. If fontconfig can't be loaded the theme just falls back to the
system's monospace font.

    n = app_fonts.register()      # how many files were added
"""

import ctypes
import ctypes.util
import glob
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, "assets", "fonts")


def files(folder=FONT_DIR):
    return sorted(glob.glob(os.path.join(folder, "*.ttf")) + glob.glob(os.path.join(folder, "*.otf")))


def register(folder=FONT_DIR, loader=None):
    paths = files(folder)
    if not paths:
        return 0
    try:
        if loader:
            fc = loader()
        else:
            name = ctypes.util.find_library("fontconfig")
            if not name:
                return 0
            fc = ctypes.CDLL(name)
        fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        fc.FcConfigAppFontAddFile.restype = ctypes.c_int
    except (OSError, AttributeError):
        return 0
    n = 0
    for p in paths:
        try:
            if fc.FcConfigAppFontAddFile(None, p.encode()):
                n += 1
        except (OSError, ctypes.ArgumentError):
            continue
    return n
