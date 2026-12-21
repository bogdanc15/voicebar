"""Settings panel that opens under the bar when you hover over it.

Drawn like the bar: shapes with Pillow at 3x size and scaled down, text drawn at
full size on top, shown in a per-pixel-alpha window so every edge is smooth.

The rows come from a function (so values are always current), each a dict:
  {"type": "choice", "title", "hint", "options": [(label, value)], "value", "set"}
  {"type": "toggle", "title", "sub", "value", "set"}
  {"type": "info",   "title", "value", "action" (optional)}
  {"type": "footer", "text", "link", "action"}
"""
import tkinter as tk

from PIL import Image, ImageDraw, ImageFont

import bar as B

SS = 3
ROW_HI = "#2a3140"
TRACK = "#171b22"
OPTION_HI = "#2c3442"
LINE = "#2c323e"
HEIGHTS = {"choice": 66, "toggle": 50, "info": 42, "footer": 44}


def _font(size, bold=False):
    for f in ([r"C:\Windows\Fonts\seguisb.ttf"] if bold else []) + [B.FONT_FILE]:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


class Panel:
    def __init__(self, bar, rows):
        self.bar, self.rows_fn = bar, rows
        self.win = None
        self.open = False
        self.pinned = False          # opened from a menu: stays until you've visited it
        self.hits = []               # (x0, y0, x1, y1, key, action)
        self.hover = None
        self.rect = (0, 0, 0, 0)     # screen rectangle of the panel body
        s = bar.s
        self.f_title = _font(int(13 * s), bold=True)
        self.f_sub = _font(int(11 * s))
        self.f_opt = _font(int(11.5 * s))

    # ---- window ---------------------------------------------------------------
    def _ensure(self):
        if self.win is not None:
            return
        w = self.win = tk.Toplevel(self.bar.back)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        self.hwnd = B.make_layered(w)
        w.bind("<Motion>", self._motion)
        w.bind("<Button-1>", self._click)
        w.bind("<Leave>", lambda e: self._set_hover(None))

    def show(self, pinned=False):
        self._ensure()
        self.pinned = pinned
        self.win.deiconify()
        self.open = True
        self.render()

    def hide(self):
        if self.win is not None and self.open:
            self.win.withdraw()
        self.open, self.hover, self.pinned = False, None, False

    def contains(self, x, y):
        x0, y0, x1, y1 = self.rect
        return self.open and x0 <= x < x1 and y0 <= y < y1

    # ---- drawing --------------------------------------------------------------
    def render(self):
        if not self.open:
            return
        bar, s = self.bar, self.bar.s
        rows = self.rows_fn()
        W, m, pad = bar.W, int(14 * s), int(16 * s)
        H = int(sum(HEIGHTS[r["type"]] for r in rows) * s + 12 * s)
        img = B.pill_image(W, H, m, radius=int(16 * s))
        shapes = Image.new("RGBA", (img.size[0] * SS, img.size[1] * SS), (0, 0, 0, 0))
        ds = ImageDraw.Draw(shapes)
        texts = []                      # drawn after the shapes, at full size
        hits = []

        def box(x0, y0, x1, y1, r, fill):
            ds.rounded_rectangle([x0 * SS, y0 * SS, x1 * SS - 1, y1 * SS - 1], radius=r * SS, fill=fill)

        def text(x, y, t, font, fill, anchor="lm"):
            texts.append((x, y, t, font, fill, anchor))

        y = m + int(6 * s)
        for i, r in enumerate(rows):
            h = int(HEIGHTS[r["type"]] * s)
            x0, x1 = m + int(6 * s), m + W - int(6 * s)
            if i and r["type"] != "footer":
                ds.line([(m + pad) * SS, y * SS, (m + W - pad) * SS, y * SS], fill=LINE, width=SS)
            kind = r["type"]
            if kind == "choice":
                text(m + pad, y + int(17 * s), r["title"], self.f_title, B.FG)
                if r.get("hint"):
                    tw = self.f_title.getlength(r["title"])
                    text(m + pad + tw + int(8 * s), y + int(17 * s) + 1, r["hint"], self.f_sub, B.DIM)
                tx0, ty0 = m + pad, y + int(31 * s)
                tx1, ty1 = m + W - pad, ty0 + int(26 * s)
                box(tx0, ty0, tx1, ty1, int(8 * s), TRACK)
                n = len(r["options"])
                ow = (tx1 - tx0 - int(6 * s)) / n
                for j, (label, value) in enumerate(r["options"]):
                    ox0 = int(tx0 + int(3 * s) + j * ow)
                    ox1 = int(tx0 + int(3 * s) + (j + 1) * ow)
                    oy0, oy1 = ty0 + int(3 * s), ty1 - int(3 * s)
                    key = (i, j)
                    if value == r["value"]:
                        box(ox0, oy0, ox1, oy1, int(6 * s), B.BLUE)
                        col = "#ffffff"
                    else:
                        if self.hover == key:
                            box(ox0, oy0, ox1, oy1, int(6 * s), OPTION_HI)
                        col = B.FG if self.hover == key else B.DIM
                    text((ox0 + ox1) // 2, (oy0 + oy1) // 2, label, self.f_opt, col, "mm")
                    hits.append((ox0, oy0, ox1, oy1, key, (r["set"], (value,))))
            elif kind == "toggle":
                key = (i, None)
                if self.hover == key:
                    box(x0, y + int(3 * s), x1, y + h - int(3 * s), int(8 * s), ROW_HI)
                text(m + pad, y + int(18 * s), r["title"], self.f_title, B.FG)
                if r.get("sub"):
                    text(m + pad, y + int(35 * s), r["sub"], self.f_sub, B.DIM)
                tw, th = int(36 * s), int(20 * s)
                sx1, sy0 = m + W - pad, y + (h - th) // 2
                on = bool(r["value"])
                box(sx1 - tw, sy0, sx1, sy0 + th, th // 2, B.BLUE if on else B.EDGE)
                k = th - int(6 * s)
                kx = sx1 - k - int(3 * s) if on else sx1 - tw + int(3 * s)
                ds.ellipse([kx * SS, (sy0 + int(3 * s)) * SS, (kx + k) * SS, (sy0 + int(3 * s) + k) * SS], fill="#ffffff")
                hits.append((x0, y, x1, y + h, key, (r["set"], (not on,))))
            elif kind == "info":
                key = (i, None)
                if r.get("action") and self.hover == key:
                    box(x0, y + int(3 * s), x1, y + h - int(3 * s), int(8 * s), ROW_HI)
                text(m + pad, y + h // 2, r["title"], self.f_title, B.FG)
                text(m + W - pad, y + h // 2, r["value"], self.f_sub, B.DIM, "rm")
                if r.get("action"):
                    hits.append((x0, y, x1, y + h, key, (r["action"], ())))
            elif kind == "footer":
                ds.line([(m + pad) * SS, y * SS, (m + W - pad) * SS, y * SS], fill=LINE, width=SS)
                text(m + pad, y + h // 2, r["text"], self.f_sub, B.DIM)
                if r.get("link"):
                    key = (i, None)
                    lw = int(self.f_sub.getlength(r["link"]))
                    lx1 = m + W - pad
                    col = "#7fb0ff" if self.hover == key else B.BLUE
                    text(lx1, y + h // 2, r["link"], self.f_sub, col, "rm")
                    hits.append((lx1 - lw - int(6 * s), y + int(8 * s), lx1 + int(4 * s), y + h - int(8 * s),
                                 key, (r["action"], ())))
            y += h

        img = Image.alpha_composite(img, shapes.resize(img.size, Image.LANCZOS))
        d = ImageDraw.Draw(img)
        for x, ty, t, font, fill, anchor in texts:
            d.text((x, ty), t, font=font, fill=fill, anchor=anchor)

        px, py = bar.x, bar.y + bar.H + int(6 * s)
        self.rect = (px, py, px + W, py + H)
        self.origin = (px - m, py - m)
        self.hits = hits
        B.show_image(self.hwnd, img, px - m, py - m)

    # ---- mouse ----------------------------------------------------------------
    def _hit(self, e):
        for x0, y0, x1, y1, key, act in self.hits:
            if x0 <= e.x < x1 and y0 <= e.y < y1:
                return key, act
        return None, None

    def _set_hover(self, key):
        if key != self.hover:
            self.hover = key
            self.win.config(cursor="hand2" if key is not None else "")
            self.render()

    def _motion(self, e):
        self.pinned = False
        self._set_hover(self._hit(e)[0])

    def _click(self, e):
        key, act = self._hit(e)
        if act:
            fn, args = act
            try:
                fn(*args)
            except Exception as ex:  # a setting failing must not break the bar
                print(f"(setting failed: {ex})")
            self.render()
