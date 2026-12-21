"""Draws the VoiceBar icon: a blue gradient rounded square with a white sparkle."""
import math
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent


def icon(size=1024):
    S = size
    # vertical blue gradient
    grad = Image.new("RGBA", (S, S))
    top, bot = (96, 165, 250), (37, 99, 235)
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.24), fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    # 4-point sparkle
    d = ImageDraw.Draw(img)
    cx = cy = S / 2
    R, r = S * 0.30, S * 0.075
    pts = []
    for i in range(8):
        ang = math.pi / 2 * (i // 2) + (math.pi / 4 if i % 2 else 0) - math.pi / 2
        rad = R if i % 2 == 0 else r
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    d.polygon(pts, fill="white")
    # small companion sparkle
    cx2, cy2, R2, r2 = S * 0.72, S * 0.28, S * 0.09, S * 0.025
    pts2 = []
    for i in range(8):
        ang = math.pi / 2 * (i // 2) + (math.pi / 4 if i % 2 else 0) - math.pi / 2
        rad = R2 if i % 2 == 0 else r2
        pts2.append((cx2 + rad * math.cos(ang), cy2 + rad * math.sin(ang)))
    d.polygon(pts2, fill=(255, 255, 255, 220))
    return img


if __name__ == "__main__":
    big = icon()
    big.resize((256, 256), Image.LANCZOS).save(
        HERE / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.resize((256, 256), Image.LANCZOS).save(HERE / "icon.png")
    print("icon written")
