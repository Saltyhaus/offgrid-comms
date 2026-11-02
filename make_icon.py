"""Generate assets/icon.png: OffGrid Comms in the AG7JC logo colours --
dark tile, signal arcs in amber and bone, and the amber signal dot every
AG7JC mark ends in (same family as HF Contact and Shack Services).
Run: python3 make_icon.py   (needs Pillow)
"""

from PIL import Image, ImageDraw

S = 1024
BG, BONE, AMBER, RIM = "#121417", "#F3F1EC", "#F2A93B", "#2c3036"
R = int(S * 0.22)

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((0, 0, S - 1, S - 1), radius=R, fill=RIM)
d.rounded_rectangle((14, 14, S - 15, S - 15), radius=R - 14, fill=BG)
cx, cy = 512, 600
for i, r in enumerate((150, 250, 350)):
    d.arc((cx - r, cy - r, cx + r, cy + r), 205, 335, fill=BONE if i % 2 else AMBER, width=56)
d.ellipse((cx - 70, cy - 70, cx + 70, cy + 70), fill=AMBER)
img.resize((256, 256), Image.LANCZOS).save("assets/icon.png")
print("wrote assets/icon.png")
