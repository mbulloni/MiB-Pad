"""Genera l'icona MiB-Pad (stile MiB-Crude) in build/icons/ e ~/Scaricati/MiB-Pad.png."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = sys.argv[1]
OUT = Path(__file__).parent / "icons"
OUT.mkdir(exist_ok=True)
S = 2
N = 1024 * S
ACC, ACC2 = (25, 195, 166), (120, 240, 214)
BG = (20, 20, 22)


def s(v):
    return int(v * S)


def rr(d, box, r, **kw):
    d.rounded_rectangle([s(v) for v in box], radius=s(r), **kw)


img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
mask = Image.new("L", (N, N), 0)
rr(ImageDraw.Draw(mask), (24, 24, 1000, 1000), 215, fill=255)

# fondo con alone dall'alto
base = Image.new("RGBA", (N, N), BG + (255,))
glow = Image.new("RGBA", (N, N), (0, 0, 0, 0))
ImageDraw.Draw(glow).ellipse((s(100), s(-380), s(924), s(380)), fill=ACC + (150,))
base.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s(110))))
img.paste(base, mask=mask)

# bordo luminoso
ring = Image.new("RGBA", (N, N), (0, 0, 0, 0))
rr(ImageDraw.Draw(ring), (30, 30, 994, 994), 210, outline=ACC + (255,), width=s(9))
img.alpha_composite(ring.filter(ImageFilter.GaussianBlur(s(10))))
rr(ImageDraw.Draw(img), (30, 30, 994, 994), 210, outline=ACC + (200,), width=s(5))

d = ImageDraw.Draw(img)

# finestra editor
shadow = Image.new("RGBA", (N, N), (0, 0, 0, 0))
rr(ImageDraw.Draw(shadow), (130, 175, 830, 665), 36, fill=ACC + (110,))
img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(s(26))))
d = ImageDraw.Draw(img)
rr(d, (130, 175, 830, 665), 36, fill=(30, 32, 38), outline=(120, 125, 135), width=s(3))
rr(d, (130, 175, 830, 250), 36, fill=(44, 47, 55))
d.rectangle([s(131), s(220), s(829), s(250)], fill=(44, 47, 55))
for i, c in enumerate(((236, 86, 80), (245, 190, 60), (80, 200, 90))):
    x = 175 + i * 50
    d.ellipse([s(x - 17), s(195), s(x + 17), s(229)], fill=c)
# tab
rr(d, (330, 190, 520, 250), 14, fill=(30, 32, 38))
d.rectangle([s(340), s(215), s(440), s(225)], fill=(150, 155, 165))
rr(d, (535, 205, 640, 240), 10, fill=(58, 62, 72))

# gutter + codice con rientri a scala (indentazione intelligente)
for i in range(8):
    y = 285 + i * 45
    d.rectangle([s(160), s(y), s(190), s(y + 12)], fill=(95, 100, 110))
lines = [(0, 190, ACC2), (1, 250, (255, 170, 60)), (2, 150, (90, 170, 255)), (2, 210, (235, 235, 240)),
         (3, 170, ACC), (2, 120, (255, 170, 60)), (1, 90, (90, 170, 255)), (0, 60, ACC2)]
for i, (lvl, w, col) in enumerate(lines):
    y = 283 + i * 45
    x = 235 + lvl * 46
    rr(d, (x, y, x + w, y + 16), 8, fill=col)
    if lvl and i < 7:
        d.line([s(235 + 20), s(y - 40), s(235 + 20), s(y)], fill=(80, 84, 94), width=s(3))

# foglio bianco con { }
sh2 = Image.new("RGBA", (N, N), (0, 0, 0, 0))
rr(ImageDraw.Draw(sh2), (640, 270, 920, 650), 34, fill=ACC + (140,))
img.alpha_composite(sh2.filter(ImageFilter.GaussianBlur(s(22))))
d = ImageDraw.Draw(img)
pts = [(674, 270), (850, 270), (920, 340), (920, 616), (886, 650), (674, 650), (640, 616), (640, 304)]
d.polygon([(s(x), s(y)) for x, y in pts], fill=(245, 245, 247))
d.polygon([(s(850), s(270)), (s(850), s(325)), (s(920), s(340)), (s(920), s(340))], fill=(205, 208, 214))
d.polygon([(s(850), s(270)), (s(920), s(340)), (s(865), s(340)), (s(850), s(325))], fill=(205, 208, 214))
big = ImageFont.truetype(FONT, s(170))
d.text((s(780), s(430)), "{ }", font=big, fill=(30, 32, 38), anchor="mm")
small = ImageFont.truetype(FONT, s(62))
d.text((s(780), s(548)), "TXT", font=small, fill=(30, 32, 38), anchor="mm")

# badge rotondo: simbolo di rientro (freccia verso destra + righe)
bx, by, br = 850, 700, 100
sh3 = Image.new("RGBA", (N, N), (0, 0, 0, 0))
ImageDraw.Draw(sh3).ellipse([s(bx - br), s(by - br), s(bx + br), s(by + br)], fill=ACC + (170,))
img.alpha_composite(sh3.filter(ImageFilter.GaussianBlur(s(24))))
d = ImageDraw.Draw(img)
d.ellipse([s(bx - br), s(by - br), s(bx + br), s(by + br)], fill=ACC, outline=ACC2, width=s(6))
w = (20, 24, 26)
for k, y in enumerate((by - 46, by - 15, by + 16, by + 47)):
    x0 = bx - 52 if k in (0, 3) else bx - 6
    d.line([s(x0), s(y), s(bx + 52), s(y)], fill=w, width=s(11))
d.line([s(bx - 64), s(by - 18), s(bx - 64), s(by + 19)], fill=ACC, width=s(1))
ax, ay = bx - 60, by
d.line([s(ax - 6), s(ay), s(ax + 40), s(ay)], fill=w, width=s(11))
d.polygon([(s(ax + 36), s(ay - 28)), (s(ax + 36), s(ay + 28)), (s(ax + 72), s(ay))], fill=w)

# titolo
tf = ImageFont.truetype(FONT, s(160))
a, b = "MiB-", "PAD"
wa, wb = d.textlength(a, font=tf), d.textlength(b, font=tf)
x = (N - (wa + wb)) / 2
y = s(805)
d.text((x, y), a, font=tf, fill=(255, 255, 255))
d.text((x + wa, y), b, font=tf, fill=ACC2)

final = img.resize((1024, 1024), Image.LANCZOS)
final.save(OUT / "icon.png")
for size in (16, 24, 32, 48, 64, 128, 256, 512):
    final.resize((size, size), Image.LANCZOS).save(OUT / f"{size}x{size}.png")
final.save(Path.home() / "Scaricati" / "MiB-Pad.png")
print("ok")
