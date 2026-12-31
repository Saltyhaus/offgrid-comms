"""The app icon (Dec 2026, Console theme): a graphite case, a dark glass screen,
one glowing cyan signal wave and a green status light.

  assets/icon.svg         the icon (32 px and up)
  assets/icon-small.svg   16-24 px: no case, heavier wave
  assets/icon.png         256 px, for the .desktop launcher
  assets/icons/hicolor/<size>/apps/net.ag7jc.OffGridComms.png (+ scalable .svg),
                          the window and About icon

HBlinkX uses the same case and glass with three connected nodes and an amber
light. Run this to make the PNGs again after changing the SVGs (needs rsvg-convert:
apt install librsvg2-bin).
"""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent / "assets"
if not shutil.which("rsvg-convert"):
    sys.exit("needs rsvg-convert (apt install librsvg2-bin)")
for size in (16, 24, 32, 48, 64, 128, 256, 512):
    src = HERE / ("icon-small.svg" if size <= 24 else "icon.svg")
    out = HERE / "icons" / "hicolor" / f"{size}x{size}" / "apps" / "net.ag7jc.OffGridComms.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), "-o", str(out), str(src)], check=True)
shutil.copy(HERE / "icons/hicolor/256x256/apps/net.ag7jc.OffGridComms.png", HERE / "icon.png")
shutil.copy(HERE / "icon.svg", HERE / "icons/hicolor/scalable/apps/net.ag7jc.OffGridComms.svg")
print("icons written")
