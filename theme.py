"""How VoiceBar looks: its everyday look, and Christmas with a winter night, fairy lights and snow.

"Look" in the settings is auto, christmas or classic; auto is Christmas from 1 December to 7 January.
"""
import ctypes
import datetime
import math
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
CLASSIC = {"PILL": "#20252f", "EDGE": "#353c4a", "DIM": "#98a0ad", "TRACK": "#171b22", "LINE": "#2c323e",
           "ROW_HI": "#2a3140", "OPTION_HI": "#2c3442", "RING": "#2f3644"}
CHRISTMAS = {"PILL": "#16233f", "EDGE": "#3a527f", "DIM": "#a9b8d2", "TRACK": "#0b1429", "LINE": "#2d4066",
             "ROW_HI": "#2a4170", "OPTION_HI": "#2b4070", "RING": "#2c4270"}


def current(setting, today=None):
    if setting in ("christmas", "classic"):
        return setting
    d = today or datetime.date.today()
    return "christmas" if d.month == 12 or (d.month == 1 and d.day <= 7) else "classic"


def colors(name):
    return CHRISTMAS if name == "christmas" else CLASSIC


def icon(name, kind="png"):
    """The logo that goes with this look."""
    path = HERE / f"icon_christmas.{kind}"
    return path if name == "christmas" and path.exists() else HERE / f"icon.{kind}"


def animations_on():
    """False when Windows is set to show no animations."""
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)      # SPI_GETCLIENTAREAANIMATION
    return bool(on.value)


def winter(w, h, s):
    """The night behind the settings: sky, a little northern light, stars, hills and firs. RGBA, w x h."""
    y = np.linspace(0, 1, h)[:, None]
    rgb = [np.repeat(np.interp(y, [0, .55, 1], [a, b, c]), w, 1) for a, b, c in ((15, 25, 45), (24, 42, 68), (52, 84, 122))]
    img = Image.fromarray(np.dstack(rgb + [np.full((h, w), 255.0)]).astype(np.uint8), "RGBA")
    light = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(light)
    for k, (c, a) in enumerate((((60, 220, 190), 34), ((90, 140, 255), 34), ((150, 110, 240), 22))):
        pts = [(x, h * (.16 + .09 * k) + math.sin(x / w * 5 + k * 1.3) * h * .035) for x in range(-20, w + 21, 8)]
        d.line(pts, fill=c + (a,), width=int(h * .11))
    img = Image.alpha_composite(img, light.filter(ImageFilter.GaussianBlur(h * .05)))
    r = random.Random(7)
    for _ in range(26):
        img.alpha_composite(Snow._stamp(r.choice((.2, .3, .6)) * s, r.randrange(40, 90)), (r.randrange(w - 6), int(r.random() ** 1.4 * h * .7)))
    big = 3
    ground = Image.new("RGBA", (w * big, h * big))
    d = ImageDraw.Draw(ground)

    def hill(base, height, phase, color):
        at = lambda x: h - s * (base + height * (.5 + .5 * math.sin(x / w * 4.4 + phase)))
        d.polygon([(0, h * big)] + [(x * big, at(x) * big) for x in range(0, w + 6, 5)] + [(w * big, h * big)], fill=color)
        return at

    def fir(x, foot, size, color, tip):
        for k in range(3):
            top, half = foot - size * (1 - .27 * k), size * (.17 + .085 * k)
            low = top + size * .46
            d.polygon([(x * big, top * big), ((x - half) * big, low * big), ((x + half) * big, low * big)], fill=color)
            d.polygon([(x * big, top * big), ((x - half * .42) * big, (top + size * .19) * big), (x * big, (top + size * .14) * big),
                       ((x + half * .42) * big, (top + size * .19) * big)], fill=tip)
    at = hill(26, 18, .6, (44, 72, 110, 255))
    for x, z in ((.05, 20), (.13, 26), (.2, 18), (.61, 18), (.7, 25), (.78, 18)):
        fir(x * w, at(x * w) + 4 * s, z * s, (31, 56, 89, 255), (64, 95, 136, 255))
    at = hill(10, 14, 2.6, (60, 91, 134, 255))
    for x, z in ((.34, 20), (.43, 27), (.87, 25), (.95, 33)):
        fir(x * w, at(x * w) + 5 * s, z * s, (27, 52, 84, 255), (88, 120, 163, 255))
    hill(1, 7, 4.4, (78, 111, 156, 255))
    return Image.alpha_composite(img, ground.resize((w, h), Image.LANCZOS))


class Snow:
    """Flakes that drift down behind the text. step() moves them; draw() puts them on an image."""

    def __init__(self, x0, y0, w, h, s, count=54, seed=None):
        self.box, self.s = (x0, y0, w, h), s
        r = random.Random(seed)
        self.stamps = [[self._stamp(k * s, a * q) for q in (1, .7, .45, .2)] for k, a in ((1.0, 95), (1.5, 135), (2.1, 170), (2.9, 190))]
        self.quiet = None
        self.f = []
        for _ in range(count):
            z = r.choices((0, 1, 2, 3), (5, 5, 3, 1))[0]
            # x, y, kind, pixels a second, how far and how fast it sways
            self.f.append([r.random() * w, r.random() * h, z, (13 + 9 * z + r.random() * 7) * s, (3 + 5 * r.random()) * s, .5 + r.random(), r.random() * 6.3])
        self.t = 0.0

    @staticmethod
    def _stamp(radius, alpha):
        n = int(math.ceil(radius)) + 2
        yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
        a = np.clip(radius + .6 - np.hypot(xx, yy), 0, 1) * alpha
        return Image.fromarray(np.dstack([np.full(a.shape, v) for v in (255, 255, 255)] + [a]).astype(np.uint8), "RGBA")

    def keep_off(self, boxes):
        """Fade the flakes near these (x0, y0, x1, y1): the text, so it stays easy to read."""
        k, (_, _, w, h) = 4, self.box
        a = Image.new("L", (w // k + 1, h // k + 1), 0)
        d = ImageDraw.Draw(a)
        for x0, y0, x1, y1 in boxes:
            d.rectangle([x0 / k - 1, y0 / k - 1, x1 / k + 1, y1 / k + 1], fill=255)
        self.quiet = (np.asarray(a.filter(ImageFilter.GaussianBlur(1.6))) // 64).tolist()

    def step(self, seconds):
        self.t += seconds
        x0, y0, w, h = self.box
        for f in self.f:
            f[1] += f[3] * seconds
            if f[1] > h:
                f[1] -= h
                f[0] = random.random() * w

    def draw(self, img, corner):
        x0, y0, w, h = self.box
        for x, y, z, _, sway, pace, phase in self.f:
            m = self.stamps[z][0]
            n = m.size[0] // 2
            px = (x + math.sin(self.t * pace + phase) * sway) % w
            if not n < px < w - n or not n < y < h - n:
                continue                                   # never over the edge...
            ex, ey = min(px, w - px), min(y, h - y)
            if ex < corner and ey < corner and math.hypot(corner - ex, corner - ey) > corner - n:
                continue                                   # ...nor outside the round corners
            if self.quiet:
                m = self.stamps[z][self.quiet[int(y) // 4][int(px) // 4]]
            img.alpha_composite(m, (int(x0 + px) - n, int(y0 + y) - n))


BULBS = ((255, 96, 88), (255, 206, 92), (92, 214, 140), (104, 178, 255))


def lights(w, s, on):
    """A string of fairy lights, w wide; `on` (0 or 1) says which half of them is bright."""
    big, hang, span = 3, 9 * s, 62 * s
    h = int(26 * s)
    wire = Image.new("RGBA", (w * big, h * big))
    shine = Image.new("RGBA", (w, h))
    d, ds = ImageDraw.Draw(wire), ImageDraw.Draw(shine)
    n = max(2, round(w / span))
    span = w / n
    at = lambda x: 1.5 * s + hang * 4 * (x / span % 1) * (1 - x / span % 1)
    d.line([(x * big, at(x) * big) for x in np.arange(0, w + 1, 2)], fill=(18, 40, 46, 255), width=int(1.1 * s * big))
    k = 0
    for i in range(n):
        for part in (.2, .5, .8):
            x = (i + part) * span
            y, c, bright = at(x) + 3.4 * s, BULBS[k % 4], k % 2 == on
            if bright:
                ds.ellipse([x - 5.5 * s, y - 5.5 * s, x + 5.5 * s, y + 5.5 * s], fill=c + (120,))
            c = c if bright else tuple(int(v * .62) for v in c)
            d.rectangle([(x - 1.1 * s) * big, (y - 3.8 * s) * big, (x + 1.1 * s) * big, (y - 1.5 * s) * big], fill=(18, 40, 46, 255))
            d.ellipse([(x - 2 * s) * big, (y - 2.4 * s) * big, (x + 2 * s) * big, (y + 3 * s) * big], fill=c + (255,))
            k += 1
    return Image.alpha_composite(shine.filter(ImageFilter.GaussianBlur(2.6 * s)), wire.resize((w, h), Image.LANCZOS))


def snow_cap(img, x0, x1, y, s, seed=5):
    """Snow lying on the top edge of the bar, from x0 to x1."""
    big, r = 4, random.Random(seed)
    w, h = img.size
    layer = Image.new("RGBA", (w * big, int((y + 12 * s) * big)))
    d = ImageDraw.Draw(layer)
    top, x = [], x0
    while x < x1:
        edge = min(1, (x - x0) / (16 * s), (x1 - x) / (16 * s))
        top.append((x, y - s * edge * (2.6 + 1.6 * math.sin(x / (23 * s)) + 1.1 * math.sin(x / (9 * s) + 1))))
        x += 1
    low = [(x, y + s * min(1, (x - x0) / (16 * s), (x1 - x) / (16 * s)) * (2.2 + 1.8 * math.sin(x / (13 * s) + 2) * math.sin(x / (31 * s)))) for x, _ in top]
    pts = [(a * big, b * big) for a, b in top + low[::-1]]
    d.polygon([(a, b + 1.2 * s * big) for a, b in pts], fill=(120, 150, 200, 110))
    d.polygon(pts, fill=(244, 249, 255, 255))
    small = layer.resize((w, layer.size[1] // big), Image.LANCZOS)
    img.alpha_composite(small)
    return img
