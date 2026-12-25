"""Settings panel that opens under the bar (or above it, when there's no room below).

Every row is drawn once with Pillow at 3x size, scaled down and kept, so moving the mouse only
redraws the row it's on. A frame is: background, falling snow (at Christmas), then the rows on top,
shown in a per-pixel-alpha window so every edge is smooth.

The rows come from a function (so values are always current), each a dict:
  {"type": "choice", "title", "hint", "options": [(label, value)], "value", "set"}
  {"type": "pick",   "title", "sub", "options": [(label, value)], "value", "set"}     (all on one line)
  {"type": "toggle", "title", "sub", "value", "set"}
  {"type": "info",   "title", "value", "action" (optional)}
  {"type": "footer", "text", "link", "action"}
  {"type": "account", "on", "letter", "title", "sub", "sub_bad", "buttons": [(label, action, look)], "link": (label, action)}
"""
import time
import tkinter as tk

from PIL import Image, ImageDraw

import bar as B
import fonts
import theme

SS = 3
GREEN = "#34c37a"
BAD = "#f28b82"
LOOKS = {"main": (B.BLUE, "#5595ff", "#ffffff"), "quiet": ("#2c3442", "#3a4456", B.FG), "bad": ("#5a2b30", "#74363c", "#ffd9d6")}
HEIGHTS = {"choice": 64, "pick": 48, "toggle": 48, "info": 38, "footer": 42}
LIGHTS = 12              # room for the fairy lights above the first row
FRAME = 33               # ms between two pictures of falling snow


def _height(r):
    return (90 if r.get("link") else 64) if r["type"] == "account" else HEIGHTS[r["type"]]


def _look(r):
    """Everything about a row that you can see: the same again means the same picture."""
    return (r["type"], r.get("title"), r.get("hint"), r.get("sub"), r.get("value"), r.get("text"), r.get("letter"), r.get("on"),
            r.get("sub_bad"), bool(r.get("action")), tuple(o[0] for o in r.get("options", ())), tuple(o[1] for o in r.get("options", ())),
            tuple((b[0], b[2]) for b in r.get("buttons", ())), r["link"][0] if isinstance(r.get("link"), tuple) else r.get("link"))


class Panel:
    def __init__(self, bar, rows):
        self.bar, self.rows_fn = bar, rows
        self.win = None
        self.open = False
        self.pinned = False          # opened from a menu: stays until you've visited it
        self.rows = []
        self.hits = []               # (x0, y0, x1, y1, key, action, row, new value)
        self.hover = None
        self.rect = (0, 0, 0, 0)     # screen rectangle of the panel body
        self.pictures = {}           # row pictures: {(what it shows, hovered part, first?): (image, hits)}
        self.grounds = {}            # backgrounds: {(height, look): image}
        self.snow = self.job = None
        self.fresh = self.last = 0.0
        s = bar.s
        self.f_title = fonts.Face(int(13 * s), bold=True)
        self.f_sub = fonts.Face(int(11 * s))
        self.f_opt = fonts.Face(int(11.5 * s))

    # ---- window ---------------------------------------------------------------
    def _ensure(self):
        if self.win is not None:
            return
        w = self.win = tk.Toplevel(self.bar.back)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.geometry("1x1-32000-32000")
        self.hwnd = B.make_layered(w)
        self.screen = B.Layer(self.hwnd)
        w.update_idletasks()
        B.set_visible(self.hwnd, False)
        w.bind("<Motion>", self._motion)
        w.bind("<Button-1>", self._click)
        w.bind("<Leave>", lambda e: self._set_hover(None))

    def prepare(self):
        """Draw everything once while nobody is waiting, so the first opening is instant too."""
        self._ensure()
        if not self.open:
            self.rows = self.rows_fn()
            self._content()
            self._ground(self._size(self.rows))

    def show(self, pinned=False):
        self._ensure()
        self.pinned = pinned
        self.open, self.hover = True, None
        self.last = time.time()
        self.render()                        # in its new place first...
        B.set_visible(self.hwnd, True)       # ...and only then on the screen

    def hide(self):
        if self.win is not None and self.open:
            B.set_visible(self.hwnd, False)
        if self.job:
            self.win.after_cancel(self.job)
            self.job = None
        self.open, self.hover, self.pinned = False, None, False

    def restyle(self):
        """The look changed."""
        self.pictures.clear()
        self.grounds.clear()
        self.snow = None
        self.render()

    def contains(self, x, y):
        x0, y0, x1, y1 = self.rect
        return self.open and x0 <= x < x1 and y0 <= y < y1

    def bridge(self, x, y):
        """Is the mouse in the gap between the bar and the panel?"""
        x0, y0, x1, y1 = self.rect
        b = self.bar
        low, high = (b.y + b.H, y0) if y0 > b.y else (y1, b.y)
        return self.open and min(x0, b.x) <= x < max(x1, b.x + b.W) and low <= y < high

    # ---- drawing --------------------------------------------------------------
    def render(self):
        """Fetch the current values and show them."""
        if not self.open:
            return
        self.rows, self.fresh = self.rows_fn(), time.time()
        self._draw()

    def _draw(self):
        self._content()
        self._frame()
        if self.job is None:
            self.job = self.win.after(FRAME, self._tick)      # snow, and fresh values every second

    def _tick(self):
        """The next picture of the snow; also refreshes the values once a second."""
        self.job = None
        if not self.open:
            return
        t = time.time()
        moving = self.bar.look == "christmas" and theme.animations_on()
        if t - self.fresh > 1:
            self.rows, self.fresh = self.rows_fn(), t
            self._content()
        elif not moving:
            self.job = self.win.after(400, self._tick)
            return
        self._frame()
        took = 1000 * (time.time() - t)
        # a slow or busy PC gets fewer pictures, never a slow menu
        self.job = self.win.after(max(8, int(max(FRAME - took, took * 2))) if moving else 400, self._tick)

    def _size(self, rows):
        s = self.bar.s
        top = LIGHTS if self.bar.look == "christmas" else 0
        return int(sum(int(_height(r) * s) for r in rows) + (12 + top) * s)

    def _ground(self, H):
        """The panel without its rows, W x H plus the margin for its shadow."""
        key = (H, self.bar.look)
        if key not in self.grounds:
            W, m, s = self.bar.W, int(14 * self.bar.s), self.bar.s
            img = B.pill_image(W, H, m, radius=int(16 * s))
            if self.bar.look == "christmas":
                inside = Image.new("L", (W * SS, H * SS), 0)
                ImageDraw.Draw(inside).rounded_rectangle([1.2 * SS, 1.2 * SS, (W - 1.2) * SS - 1, (H - 1.2) * SS - 1],
                                                         radius=int(16 * s) * SS, fill=255)
                night = theme.winter(W, H, s)
                night.putalpha(inside.resize((W, H), Image.LANCZOS))
                img.alpha_composite(night, (m, m))
            self.grounds[key] = img
        return self.grounds[key]

    def _content(self):
        """All rows on one see-through picture; only what changed is drawn again."""
        bar, s = self.bar, self.bar.s
        m = int(14 * s)
        H = self._size(self.rows)
        self.content = Image.new("RGBA", (bar.W + 2 * m, H + 2 * m), (0, 0, 0, 0))
        self.hits, self.H, self.words = [], H, []
        y = m + int((6 + (LIGHTS if bar.look == "christmas" else 0)) * s)
        if len(self.pictures) > 400:
            self.pictures.clear()
        for i, r in enumerate(self.rows):
            part = self.hover[1] if self.hover and self.hover[0] == i else ""
            key = (_look(r), part, i == 0)
            if key not in self.pictures:
                self.pictures[key] = self._row(r, part, i == 0)
            img, hits, words = self.pictures[key]
            self.words += [(x0, y - m + y0, x1, y - m + y1) for x0, y0, x1, y1 in words]
            self.content.alpha_composite(img, (m, y))
            for x0, y0, x1, y1, name, value in hits:
                self.hits.append((m + x0, y + y0, m + x1, y + y1, (i, name), self._action(r, name, value), r, value))
            y += img.size[1]

    @staticmethod
    def _action(r, name, value):
        if r["type"] == "account":
            return (r["link"][1] if name == "link" else r["buttons"][name][1], ())
        return (r["set"], (value,)) if "set" in r else (r["action"], ())

    def _row(self, r, hover, first):
        """(picture, hits, words) of one row; hits are (x0, y0, x1, y1, part, new value), words
        where its text is."""
        s, W, pad = self.bar.s, self.bar.W, int(16 * self.bar.s)
        h, C, kind = int(_height(r) * s), B.C, r["type"]
        shapes = Image.new("RGBA", (W * SS, h * SS), (0, 0, 0, 0))
        ds = ImageDraw.Draw(shapes)
        texts, hits = [], []            # texts are drawn after the shapes, at full size

        def box(x0, y0, x1, y1, r, fill):
            ds.rounded_rectangle([x0 * SS, y0 * SS, x1 * SS - 1, y1 * SS - 1], radius=r * SS, fill=fill)

        def text(x, y, t, font, fill, anchor="lm"):
            texts.append((x, y, t, font, fill, anchor))

        def segments(x0, y0, x1, y1):
            """A row of options with the current one filled in."""
            box(x0, y0, x1, y1, int(8 * s), C["TRACK"])
            g, ow = int(3 * s), (x1 - x0 - 2 * int(3 * s)) / len(r["options"])
            for j, (label, value) in enumerate(r["options"]):
                a, b = int(x0 + g + j * ow), int(x0 + g + (j + 1) * ow)
                now = value == r["value"]
                if now or hover == j:
                    box(a, y0 + g, b, y1 - g, int(6 * s), B.BLUE if now else C["OPTION_HI"])
                text((a + b) // 2, (y0 + y1) // 2, label, self.f_opt, "#ffffff" if now else B.FG if hover == j else C["DIM"], "mm")
                hits.append((a, y0, b, y1, j, value))

        x0, x1, right = int(6 * s), W - int(6 * s), W - pad
        if not first:
            ds.line([pad * SS, 0, right * SS, 0], fill=C["LINE"], width=SS)
        if hover is None and kind != "footer":           # the whole row is one button
            box(x0, int(3 * s), x1, h - int(3 * s), int(8 * s), C["ROW_HI"])
        if kind == "account":
            ask = len(r["buttons"]) > 1          # a question: its answers go on their own line
            mid, d = int((24 if ask else 32) * s), 0 if ask else int(34 * s)
            line2 = int((64 if ask else 70) * s)
            if not ask:
                ds.ellipse([pad * SS, (mid - d // 2) * SS, (pad + d) * SS, (mid + d // 2) * SS],
                           fill=B.BLUE if r["on"] else C["TRACK"], outline=None if r["on"] else C["EDGE"], width=SS)
                text(pad + d // 2, mid, r["letter"] if r["on"] else "?", self.f_title, "#ffffff" if r["on"] else C["DIM"], "mm")
                if r["on"]:                          # the green "connected" dot, cut out of the circle
                    k, cx, cy = int(5 * s), pad + d - int(4 * s), mid + d // 2 - int(4 * s)
                    ds.ellipse([(cx - k - 2) * SS, (cy - k - 2) * SS, (cx + k + 2) * SS, (cy + k + 2) * SS], fill=C["PILL"])
                    ds.ellipse([(cx - k) * SS, (cy - k) * SS, (cx + k) * SS, (cy + k) * SS], fill=GREEN)
            bx = right
            for j, (label, act, look) in reversed(list(enumerate(r["buttons"]))):
                bw, bh = int(self.f_opt.getlength(label)) + int(22 * s), int(28 * s)
                plain, hi, col = LOOKS[look] if look != "quiet" else (C["OPTION_HI"], C["EDGE"], B.FG)
                by = line2 if ask else mid
                box(bx - bw, by - bh // 2, bx, by + bh // 2, bh // 2, hi if hover == j else plain)
                text(bx - bw // 2, by, label, self.f_opt, col, "mm")
                hits.append((bx - bw, by - bh // 2, bx, by + bh // 2, j, None))
                bx -= bw + int(6 * s)
            tx = pad + d + int(11 * s)
            room = bx - tx - int(6 * s)
            if ask:
                tx, room = pad, W - 2 * pad
            text(tx, mid - int(9 * s), self._fit(r["title"], self.f_title, room), self.f_title, B.FG)
            text(tx, mid + int(10 * s), self._fit(r["sub"], self.f_sub, room), self.f_sub, BAD if r["sub_bad"] else C["DIM"])
            if r.get("link"):
                label, ly = r["link"][0], line2
                text(tx, ly, label, self.f_sub, "#7fb0ff" if hover == "link" else B.LINK)
                hits.append((tx - int(4 * s), ly - int(11 * s), tx + int(self.f_sub.getlength(label)) + int(6 * s), ly + int(11 * s), "link", None))
        elif kind == "choice":
            text(pad, int(17 * s), r["title"], self.f_title, B.FG)
            if r.get("hint"):
                text(pad + self.f_title.getlength(r["title"]) + int(8 * s), int(17 * s) + 1, r["hint"], self.f_sub, C["DIM"])
            segments(pad, int(30 * s), right, int(56 * s))
        elif kind in ("pick", "toggle"):
            text(pad, int(17 * s), r["title"], self.f_title, B.FG)
            wide = 44 * s
            if kind == "pick":
                wide = sum(max(self.f_opt.getlength(o[0]) for o in r["options"]) + 16 * s for _ in r["options"]) + 6 * s
            text(pad, int(33 * s), self._fit(r["sub"], self.f_sub, right - pad - wide - 6 * s), self.f_sub, C["DIM"])
            if kind == "pick":
                segments(right - int(wide), (h - int(26 * s)) // 2, right, (h + int(26 * s)) // 2)
            else:
                tw, th, on = int(36 * s), int(20 * s), bool(r["value"])
                y0, k = (h - th) // 2, th - int(6 * s)
                box(right - tw, y0, right, y0 + th, th // 2, B.BLUE if on else C["EDGE"])
                kx, ky = right - k - int(3 * s) if on else right - tw + int(3 * s), y0 + int(3 * s)
                ds.ellipse([kx * SS, ky * SS, (kx + k) * SS, (ky + k) * SS], fill="#ffffff")
                hits.append((x0, 0, x1, h, None, not on))
        elif kind == "info":
            text(pad, h // 2, r["title"], self.f_title, B.FG)
            text(right, h // 2, r["value"], self.f_sub, C["DIM"], "rm")
            if r.get("action"):
                hits.append((x0, 0, x1, h, None, None))
        elif kind == "footer":
            text(pad, h // 2, r["text"], self.f_sub, C["DIM"])
            if r.get("link"):
                lw = int(self.f_sub.getlength(r["link"]))
                text(right, h // 2, r["link"], self.f_sub, "#a9ccff" if hover is None else B.LINK, "rm")
                hits.append((right - lw - int(6 * s), int(8 * s), right + int(4 * s), h - int(8 * s), None, None))
        img = shapes.resize((W, h), Image.LANCZOS)
        d = ImageDraw.Draw(img)
        for x, ty, t, font, fill, anchor in texts:
            font.draw(d, (x, ty), t, fill, anchor)
        return img, hits, [font.box(d, (x, ty), t, anchor) for x, ty, t, font, _, anchor in texts]

    def _frame(self):
        """Put background, snow and rows together and show them next to the bar."""
        bar, s, m = self.bar, self.bar.s, int(14 * self.bar.s)
        img = self._ground(self.H).copy()
        if bar.look == "christmas":
            now = time.time()
            if self.snow is None or self.snow.box[3] != self.H:
                self.snow, self.kept = theme.Snow(m, m, bar.W, self.H, s), None
                self.strings = [theme.lights(bar.W - int(28 * s), s, on) for on in (0, 1)]
            if self.last and theme.animations_on():
                self.snow.step(min(now - self.last, .1))
            self.last = now
            if self.words != self.kept:
                self.snow.keep_off(self.words)
                self.kept = self.words
            self.snow.draw(img, int(16 * s))
            img.alpha_composite(self.strings[int(now / .9) % 2], (m + int(14 * s), m + int(2 * s)))
        img.alpha_composite(self.content)
        x, y = self._place(bar.W, self.H)
        self.rect = (x, y, x + bar.W, y + self.H)
        self.screen.show(img, x - m, y - m)

    def _place(self, W, H):
        """Under the bar; above it if it doesn't fit there; always on the bar's own screen."""
        bar, gap = self.bar, int(6 * self.bar.s)
        l, t, r, b = B.work_area(bar.x + bar.W // 2, bar.y + bar.H // 2)
        y = bar.y + bar.H + gap
        if y + H > b:
            y = bar.y - gap - H if bar.y - gap - H >= t else max(t, b - H)
        return max(l, min(bar.x, r - W)), y

    @staticmethod
    def _fit(t, font, room):
        """Shorten a long e-mail address instead of drawing over the button."""
        if font.getlength(t) <= room:
            return t
        while t and font.getlength(t + "\u2026") > room:
            t = t[:-1]
        return t + "\u2026"

    # ---- mouse ----------------------------------------------------------------
    def _hit(self, e):
        for hit in self.hits:
            if hit[0] <= e.x < hit[2] and hit[1] <= e.y < hit[3]:
                return hit
        return None

    def _set_hover(self, key):
        if key != self.hover and self.open:
            self.hover = key
            self.win.config(cursor="hand2" if key is not None else "")
            self._draw()

    def _motion(self, e):
        self.pinned = False
        hit = self._hit(e)
        self._set_hover(hit[4] if hit else None)

    def _click(self, e):
        hit = self._hit(e)
        if not hit:
            return
        (fn, args), row = hit[5], hit[6]
        if "set" in row:                      # show the new value at once, then really set it
            row["value"] = hit[7]
            self._draw()
            self.win.after(1, self._run, fn, args)
        else:
            self._run(fn, args)

    def _run(self, fn, args):
        try:
            fn(*args)
        except Exception as ex:  # a setting failing must not break the bar
            print(f"(setting failed: {ex})")
        self.render()
