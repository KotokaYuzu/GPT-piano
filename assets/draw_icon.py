"""Draw the desktop piano icon using only Pillow and geometric shapes."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


OUT = Path(__file__).resolve().parent
SIZE = 1024
image = Image.new("RGBA", (SIZE, SIZE))
mask = Image.new("L", image.size)
ImageDraw.Draw(mask).rounded_rectangle((48, 48, 976, 976), radius=210, fill=255)

gradient = Image.new("RGBA", image.size)
draw = ImageDraw.Draw(gradient)
for y in range(SIZE):
    t = y / SIZE
    color = tuple(round(a + (b - a) * t) for a, b in zip((40, 49, 70), (14, 19, 31)))
    draw.line((0, y, SIZE, y), fill=(*color, 255))
image.paste(gradient, (0, 0), mask)

glow = Image.new("RGBA", image.size)
ImageDraw.Draw(glow).ellipse((420, 90, 1050, 750), fill=(255, 128, 153, 42))
glow = glow.filter(ImageFilter.GaussianBlur(100))
glow.putalpha(Image.composite(glow.getchannel("A"), Image.new("L", image.size), mask))
image = Image.alpha_composite(image, glow)
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((50, 50, 974, 974), radius=208, outline=(136, 151, 178, 65), width=4)

# The floating pink phrase above the instrument stays legible at icon size.
draw.line([(600, 295), (600, 195), (730, 168), (730, 265)], fill="#FF8099", width=24, joint="curve")
draw.ellipse((550, 269, 612, 313), fill="#FF8099")
draw.ellipse((680, 239, 742, 283), fill="#FF8099")
draw.line((602, 222, 730, 195), fill="#FF8099", width=14)

# Rounded piano case and a quiet rose edge match the existing floating UI.
draw.rounded_rectangle((133, 367, 891, 840), radius=66, fill=(5, 8, 15, 120))
draw.rounded_rectangle((133, 342, 891, 812), radius=64, fill="#111723", outline="#435069", width=5)
draw.rounded_rectangle((158, 366, 866, 462), radius=32, fill="#293247")
draw.rounded_rectangle((182, 388, 842, 401), radius=6, fill="#FF8099")
draw.rounded_rectangle((163, 445, 861, 787), radius=20, fill="#070C16")

left, top, key_width, gap = 178, 460, 94, 4
for i in range(7):
    x = left + i * (key_width + gap)
    pressed = i == 3
    draw.rounded_rectangle((x, top, x + key_width, 764), radius=13,
                           fill="#CD657F" if pressed else "#BCC6D6")
    draw.rounded_rectangle((x, top, x + key_width, 746), radius=11,
                           fill="#FF9DB4" if pressed else "#F3F5FB")
    if pressed:
        draw.rounded_rectangle((x + 12, 702, x + key_width - 12, 712), radius=5, fill="#FFE0E8")

# C major keyboard: black keys between C/D, D/E, F/G, G/A, A/B.
for i in (0, 1, 3, 4, 5):
    center = left + (i + 1) * (key_width + gap) - gap // 2
    draw.rounded_rectangle((center - 31, top - 2, center + 31, 646), radius=9, fill="#070C15")
    draw.rounded_rectangle((center - 23, top + 4, center + 23, 625), radius=6, fill="#283247")
    draw.line((center - 17, top + 15, center - 17, 611), fill="#3D4960", width=3)

draw.rounded_rectangle((368, 865, 656, 875), radius=5, fill="#FF8099")

image.save(OUT / "piano-ui-icon.png")
image.save(OUT / "piano-ui.ico", bitmap_format="bmp",
           sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(OUT / "piano-ui.ico")
