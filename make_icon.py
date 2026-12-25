"""Draws VoiceBar's logo: five sound bars that make a V, and at Christmas the same bars as a tree
with lights and a star. usage: python make_icon.py   writes icon.png/.ico and icon_christmas.png/.ico"""
import math
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
S = 1024


def gradient(*colors, angle=60):
    y, x = np.mgrid[0:S, 0:S] / (S - 1)
    t = x * math.cos(math.radians(angle)) + y * math.sin(math.radians(angle))
    t = (t - t.min()) / (t.max() - t.min())
    at = np.linspace(0, 1, len(colors))
    rgb = [np.interp(t, at, [c[i] for c in colors]) for i in range(3)]
    return Image.fromarray(np.dstack(rgb + [np.full((S, S), 255.0)]).astype(np.uint8), "RGBA")


def rounded(img):
    y, x = np.mgrid[0:S * 2, 0:S * 2] / (S * 2 - 1) * 2 - 1
    mask = Image.fromarray(((np.abs(x) ** 5 + np.abs(y) ** 5) < .995).astype(np.uint8) * 255).resize((S, S), Image.LANCZOS)
    out = Image.new("RGBA", (S, S))
    out.paste(img, (0, 0), mask)
    return out, mask


def glow(img, x, y, r, color, strength):
    a = Image.new("L", (S, S), 0)
    ImageDraw.Draw(a).ellipse([x - r, y - r, x + r, y + r], fill=strength)
    layer = Image.new("RGBA", (S, S), color + (0,))
    layer.putalpha(a.filter(ImageFilter.GaussianBlur(r * .55)))
    return Image.alpha_composite(img, layer)


def bars(img, boxes, w, fill, shadow=70):
    """Rounded upright bars [(middle, top, bottom)] filled with the image `fill`."""
    a = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(a)
    for x, top, bottom in boxes:
        d.rounded_rectangle([x - w / 2, top, x + w / 2, bottom], radius=w / 2, fill=255)
    dark = Image.new("RGBA", (S, S), (0, 10, 50, 0))
    dark.putalpha(a.filter(ImageFilter.GaussianBlur(22)).point(lambda v: v * shadow // 160))
    img = Image.alpha_composite(img, Image.alpha_composite(Image.new("RGBA", (S, S)), dark))
    fill = fill.copy()
    fill.putalpha(a)
    return Image.alpha_composite(img, fill)


def logo():
    img, _ = rounded(glow(gradient((99, 102, 241), (37, 99, 235), (6, 182, 212)), 250, 180, 420, (190, 180, 255), 130))
    boxes = [(512 + k * 158, top, bottom) for k, top, bottom in
             ((-2, 232, 494), (-1, 304, 650), (0, 436, 796), (1, 304, 650), (2, 232, 494))]
    return bars(img, boxes, 98, gradient((255, 255, 255), (208, 228, 255), angle=90))


def logo_christmas():
    img, mask = rounded(glow(gradient((22, 34, 84), (24, 58, 140), (15, 118, 110), angle=80), 512, 430, 440, (255, 220, 140), 60))
    r = random.Random(2)
    snow = Image.new("RGBA", (S, S))
    d = ImageDraw.Draw(snow)
    for x, y in ((130, 250), (225, 120), (300, 330), (800, 130), (890, 300), (730, 330), (150, 480), (880, 520), (690, 190)):
        k = r.choice((12, 16, 20))
        d.ellipse([x - k, y - k, x + k, y + k], fill=(255, 255, 255, r.randrange(130, 210)))
    d.ellipse([-300, 838, 700, 1500], fill=(228, 239, 255))
    d.ellipse([350, 872, 1400, 1500], fill=(255, 255, 255))
    snow.putalpha(Image.fromarray(np.minimum(np.array(snow.getchannel("A")), np.array(mask))))
    img = Image.alpha_composite(img, snow)
    foot = 858
    boxes = [(512 + k * 142, foot - h, foot) for k, h in ((-2, 205), (-1, 395), (0, 585), (1, 395), (2, 205))]
    img = bars(img, boxes, 98, gradient((120, 240, 170), (52, 211, 130), (12, 135, 82), angle=90))
    d = ImageDraw.Draw(img)
    red, gold, blue = (255, 92, 92), (255, 210, 90), (110, 200, 255)
    for x, y, c in ((370, 545, red), (512, 430, gold), (512, 610, blue), (654, 545, gold), (228, 740, blue),
                    (370, 730, gold), (512, 790, red), (654, 730, blue), (796, 740, red)):
        d.ellipse([x - 28, y - 28, x + 28, y + 28], fill=c)
    img = glow(img, 512, 208, 140, (255, 225, 120), 170)
    star = [(512 + q * math.cos(a), 208 + q * math.sin(a)) for k in range(10)
            for q, a in ((122 if k % 2 == 0 else 54, -math.pi / 2 + k * math.pi / 5),)]
    ImageDraw.Draw(img).polygon(star, fill=(255, 216, 96))
    return img


if __name__ == "__main__":
    for name, img in (("icon", logo()), ("icon_christmas", logo_christmas())):
        big = img.resize((256, 256), Image.LANCZOS)
        big.save(HERE / f"{name}.png")
        big.save(HERE / f"{name}.ico", sizes=[(k, k) for k in (16, 24, 32, 48, 64, 128, 256)])
        print("written:", name)
