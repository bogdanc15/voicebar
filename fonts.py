"""The letters VoiceBar is drawn with: Outfit (outfit folder, SIL Open Font License). To use another
font, put its .ttf or .otf file in the "fonts" folder next to this file and restart VoiceBar.

That folder is yours: it isn't part of the project and updates leave it alone, because many fonts
may be used but not passed on. Fonts that lack Romanian letters (small a with a breve, s and t with
a comma) get those marks drawn onto the plain letter; anything else they lack is shown in Segoe UI.
"""
import ctypes
import hashlib
import re
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

FOLDER = Path(__file__).resolve().parent / "fonts"
OUTFIT = Path(__file__).resolve().parent / "outfit"
PLAIN, BOLD = r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\seguisb.ttf"
TK = "Segoe UI Variable Text"
MARKS = {"ă": ("a", "breve"), "Ă": ("A", "breve"), "ș": ("s", "comma"), "Ș": ("S", "comma"), "ş": ("s", "comma"),
         "Ş": ("S", "comma"), "ț": ("t", "comma"), "Ț": ("T", "comma"), "ţ": ("t", "comma"), "Ţ": ("T", "comma")}


@lru_cache(None)
def own():
    """The font file in the fonts folder, or None. One that can't be read doesn't count."""
    try:
        files = sorted(f for f in FOLDER.iterdir() if f.suffix.lower() in (".ttf", ".otf"))
    except OSError:
        return None
    for f in files:
        try:
            if ImageFont.truetype(str(f), 40).getlength("abc") > 0:
                return str(f)
        except (OSError, ValueError):
            print(f"(can't use the font {f.name})")
    return None


@lru_cache(None)
def face_file(bold=False):
    """The font to draw with: your own, else Outfit, else None (Segoe UI does it all)."""
    if own():
        return own()
    f = OUTFIT / ("SemiBold.ttf" if bold else "Regular.ttf")
    try:
        ImageFont.truetype(str(f), 40)
        return str(f)
    except (OSError, ValueError):
        return None


@lru_cache(None)
def _probe(path):
    return ImageFont.truetype(path, 60)


@lru_cache(4096)
def has(path, c):
    """Can this font write the letter? A box, nothing at all, or a capital for a small letter is a no."""
    def shape(ch):
        m = _probe(path).getmask(ch)
        return m.size, bytes(m)
    if c.isspace():
        return True
    s = shape(c)
    return any(s[1]) and s != shape("\ue123") and not (c in MARKS and c.islower() and s == shape(c.upper()))


@lru_cache(None)
def _scale(path):
    """Fonts with small letters are drawn a bit larger, so they read as easily as Segoe UI."""
    def x(p):
        b = _probe(p).getbbox("x", anchor="ls")
        return max(1, -b[1])
    try:
        return min(1.14, max(1.0, x(PLAIN) / x(path)))
    except OSError:
        return 1.0


def _load(path, size):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


class Face:
    """A font at one size: getlength(), draw() and box()."""

    def __init__(self, size, bold=False):
        self.path, self.bold = face_file(bold), bold and own()
        self.std = _load(BOLD if bold else PLAIN, size)
        self.font = ImageFont.truetype(self.path, round(size * _scale(self.path))) if self.path else self.std
        self.size = size

    def _split(self, text):
        """(font, the text without missing marks, [(position, mark)])"""
        if not self.path:
            return self.std, text, ()
        plain, marks = [], []
        for c in text:
            if c in "ţŢ" and not has(self.path, c):        # the old way to write Romanian ț
                c = "ț" if c == "ţ" else "Ț"
            if not has(self.path, c):
                if c not in MARKS:
                    return self.std, text, ()
                marks.append((len(plain), MARKS[c][1]))
                c = MARKS[c][0]
            plain.append(c)
        return self.font, "".join(plain), marks

    def getlength(self, text):
        f, plain, _ = self._split(text)
        return f.getlength(plain)

    def box(self, d, xy, text, anchor="la"):
        f, plain, _ = self._split(text)
        return d.textbbox(xy, plain, font=f, anchor=anchor)

    def draw(self, d, xy, text, fill, anchor="la"):
        f, plain, marks = self._split(text)
        d.text(xy, plain, font=f, fill=fill, anchor=anchor)
        if self.bold and f is self.font:        # these fonts often have one weight: thicken it
            d.text((xy[0] + max(0.35, f.size * 0.025), xy[1]), plain, font=f, fill=fill, anchor=anchor)
        if not marks:
            return
        x = xy[0] - f.getlength(plain) * {"l": 0, "m": .5, "r": 1}[anchor[0]]
        up, down = f.getmetrics()
        base = xy[1] + {"a": up, "m": (up - down) / 2, "s": 0}[anchor[1]]
        for i, mark in marks:
            b = f.getbbox(plain[i], anchor="ls")
            mid, em = x + f.getlength(plain[:i]) + (b[0] + b[2]) / 2, f.size
            _mark(d, mark, mid, base + b[1], base + max(0, b[3]), em, fill)


def _mark(d, mark, x, top, bottom, em, fill):
    """Drawn four times as large and shrunk, so a mark of a few pixels is still smooth."""
    from PIL import Image, ImageColor, ImageDraw
    k, r = 4, max(3, int(em * .34) + 2)
    x0, y0 = int(x) - r, int(top - em * .24 if mark == "breve" else bottom) - 1
    m = Image.new("L", (2 * r * k, 2 * r * k), 0)
    p, w = ImageDraw.Draw(m), max(k, round(em * .075 * k))
    cx, cy = (x - x0) * k, ((top - em * .2 if mark == "breve" else bottom + em * .07) - y0) * k
    if mark == "breve":
        a, b = em * .15 * k, em * .13 * k
        p.arc([cx - a, cy - b, cx + a, cy + b], 5, 175, fill=255, width=w)
    else:
        p.line([cx + em * .02 * k, cy, cx - em * .04 * k, cy + em * .14 * k], fill=255, width=w)
    m = m.resize((2 * r, 2 * r), Image.LANCZOS)
    color = ImageColor.getrgb(fill)[:3] if isinstance(fill, str) else tuple(fill[:3])
    d._image.paste(Image.new("RGBA", m.size, (*color, 255)), (x0, y0), m) if d._image.mode == "RGB" else \
        d._image.alpha_composite(_tinted(color, m), (max(0, x0), max(0, y0)), (max(0, -x0), max(0, -y0)))


def _tinted(color, mask):
    from PIL import Image
    im = Image.new("RGBA", mask.size, (*color, 0))
    im.putalpha(mask)
    return im


def _copy(path):
    """Windows locks a font file for as long as it's lent, and an update can't replace a locked
    file. So Windows gets a copy in the temp folder and VoiceBar's own file stays free."""
    data = Path(path).read_bytes()
    copy = Path(tempfile.gettempdir()) / f"VoiceBar-{hashlib.sha256(data).hexdigest()[:16]}{Path(path).suffix}"
    if not copy.exists() or copy.read_bytes() != data:
        copy.write_bytes(data)
    return str(copy)


@lru_cache(None)
def _tk_family():
    """Lend the font to this program only (nothing is installed) and return its name."""
    path = face_file()
    try:
        lent = path and ctypes.windll.gdi32.AddFontResourceExW(_copy(path), 0x10, 0)
    except OSError:                         # no room for the copy: the text box is in Segoe UI
        lent = 0
    if lent:
        return _probe(path).getname()[0]
    return None


def tk(size, text=""):
    """The font for Windows' own text boxes. They can't add marks, so such text is in Segoe UI."""
    family = _tk_family()
    if family and all(has(face_file(), c) for c in set(text)):
        return family, round(size * _scale(face_file()))
    return TK, size
