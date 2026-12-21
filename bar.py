"""The floating "Ask Claude" bar at the top of the screen.

How it stays smooth: the pill shape and its soft shadow are drawn with Pillow at
4x size, scaled down, and shown in a per-pixel-alpha ("layered") window, so every
edge is anti-aliased. The text box and buttons sit in a second window on top of it.
The process is DPI-aware, so it's crisp on scaled displays too.
"""
import ctypes
import queue
import textwrap
import time
import tkinter as tk
from ctypes import wintypes as wt
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

HERE = Path(__file__).resolve().parent
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor DPI aware
except Exception:
    pass
try:  # its own taskbar button and icon, not grouped under "pythonw"
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("bogdanc15.VoiceBar")
except Exception:
    pass

# ---- colours -----------------------------------------------------------------
PILL = "#20252f"
EDGE = "#353c4a"
FG = "#eef1f6"
DIM = "#98a0ad"
BLUE = "#3b82f6"      # idle mic
RED = "#ef4444"       # listening
AMBER = "#f59e0b"     # working
KEY = "#010101"       # see-through colour of the top window
SS = 4                # supersampling for drawn shapes
FONT_FILE = r"C:\Windows\Fonts\segoeui.ttf"


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(h, other, t):
    a, b = _rgb(h), _rgb(other)
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(a, b))


# ---- Win32: per-pixel-alpha windows -------------------------------------------
user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
user32.GetDC.restype = wt.HDC
user32.GetDC.argtypes = [wt.HWND]
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.GetParent.restype = wt.HWND
user32.GetParent.argtypes = [wt.HWND]
user32.GetForegroundWindow.restype = wt.HWND
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]


class _BLEND(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class _BMIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(_BMIH), wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT),
                                       ctypes.POINTER(wt.SIZE), wt.HDC, ctypes.POINTER(wt.POINT),
                                       wt.COLORREF, ctypes.POINTER(_BLEND), wt.DWORD]


def _hwnd(widget):
    widget.update_idletasks()
    return user32.GetParent(widget.winfo_id())


def make_layered(widget):
    hwnd = _hwnd(widget)
    ex = user32.GetWindowLongPtrW(hwnd, -20)
    user32.SetWindowLongPtrW(hwnd, -20, ex | 0x80000 | 0x80)  # WS_EX_LAYERED | WS_EX_TOOLWINDOW
    return hwnd


def show_image(hwnd, img, x, y):
    """Show an RGBA Pillow image as the whole window, with per-pixel transparency."""
    w, h = img.size
    a = np.asarray(img.convert("RGBA"), dtype=np.uint16)
    alpha = a[..., 3:4]
    bgra = np.concatenate([a[..., 2::-1] * alpha // 255, alpha], axis=2).astype(np.uint8)
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bmi = _BMIH(ctypes.sizeof(_BMIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    bmp = gdi32.CreateDIBSection(mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    ctypes.memmove(bits, bgra.tobytes(), w * h * 4)
    old = gdi32.SelectObject(mem, bmp)
    user32.UpdateLayeredWindow(hwnd, screen, ctypes.byref(wt.POINT(x, y)), ctypes.byref(wt.SIZE(w, h)),
                               mem, ctypes.byref(wt.POINT(0, 0)), 0,
                               ctypes.byref(_BLEND(0, 0, 255, 1)), 2)
    gdi32.SelectObject(mem, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(None, screen)


def set_owner(child, owner_hwnd):
    """Keep `child` always above `owner` (GWLP_HWNDPARENT)."""
    user32.SetWindowLongPtrW(_hwnd(child), -8, owner_hwnd)


def round_corners(widget):
    """Windows 11 rounded corners + dark border for ordinary windows (dialogs)."""
    try:
        hwnd = _hwnd(widget)
        dwm = ctypes.windll.dwmapi
        for attr, val in ((33, 2), (20, 1)):
            v = ctypes.c_int(val)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4)
        r, g, b = _rgb(EDGE)
        col = ctypes.c_int(r | (g << 8) | (b << 16))
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(col), 4)
    except Exception:
        pass


# ---- artwork --------------------------------------------------------------------
def pill_image(w, h, margin, radius=None, fill=PILL, edge=EDGE):
    """Rounded pill with a soft drop shadow, anti-aliased. Returns an RGBA image
    of size (w + 2*margin, h + 2*margin)."""
    W, H, M = (w + 2 * margin) * SS, (h + 2 * margin) * SS, margin * SS
    R = (radius if radius is not None else h / 2) * SS
    shadow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shadow).rounded_rectangle([M, M + 3 * SS, W - M, H - M + 3 * SS], radius=R, fill=120)
    shadow = shadow.filter(ImageFilter.GaussianBlur(margin * SS * 0.45))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.putalpha(shadow)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([M, M, W - M - 1, H - M - 1], radius=R, fill=edge)
    b = 1.2 * SS
    d.rounded_rectangle([M + b, M + b, W - M - 1 - b, H - M - 1 - b], radius=R - b, fill=fill)
    return img.resize((W // SS, H // SS), Image.LANCZOS)


def mic_button(size, color):
    S = size * SS
    im = Image.new("RGBA", (S, S), _rgb(PILL) + (255,))
    d = ImageDraw.Draw(im)
    d.ellipse([0, 0, S - 1, S - 1], fill=color)
    w = max(2, int(S * 0.07))
    cx = S / 2
    d.rounded_rectangle([cx - S * 0.10, S * 0.23, cx + S * 0.10, S * 0.55], radius=S * 0.10, fill="white")
    d.arc([cx - S * 0.19, S * 0.33, cx + S * 0.19, S * 0.64], start=0, end=180, fill="white", width=w)
    d.line([cx, S * 0.64, cx, S * 0.76], fill="white", width=w)
    return ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS))


def gear_button(size, color, ring=None):
    """A settings cog on the pill's colour; `ring` adds a round hover background."""
    import math
    S = size * SS
    im = Image.new("RGBA", (S, S), _rgb(PILL) + (255,))
    d = ImageDraw.Draw(im)
    bg = ring or PILL
    if ring:
        d.ellipse([0, 0, S - 1, S - 1], fill=ring)
    c, r_in, r_out, tw = S / 2, S * 0.25, S * 0.335, S * 0.075
    for i in range(8):
        a = i * math.pi / 4
        ca, sa = math.cos(a), math.sin(a)
        pts = [(c + ca * r - sa * w, c + sa * r + ca * w)
               for r, w in ((r_in * 0.9, -tw), (r_out, -tw * 0.8), (r_out, tw * 0.8), (r_in * 0.9, tw))]
        d.polygon(pts, fill=color)
    d.ellipse([c - r_in, c - r_in, c + r_in, c + r_in], fill=color)
    h = S * 0.105
    d.ellipse([c - h, c - h, c + h, c + h], fill=bg)
    return ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS))


def app_icon(size):
    ico = Image.open(HERE / "icon.png").convert("RGBA").resize((size, size), Image.LANCZOS)
    bg = Image.new("RGBA", (size, size), _rgb(PILL) + (255,))
    return ImageTk.PhotoImage(Image.alpha_composite(bg, ico))


# ---- the bar ----------------------------------------------------------------------
class Bar:
    def __init__(self, on_submit, on_mic, on_cancel, on_quit, on_correct=None,
                 placeholder="Ask Claude...", settings=None):
        self.on_submit, self.on_mic = on_submit, on_mic
        self.placeholder = placeholder
        self.status = placeholder
        self.state = "idle"
        self.hover = False
        self.pulse = False
        self.prev_hwnd = None
        self.calls = queue.Queue()
        self.toast = None
        self.toast_job = None

        # back window: the pill and its shadow (per-pixel alpha)
        back = self.back = tk.Tk()
        back.title("VoiceBar")
        s = self.s = back.winfo_fpixels("1i") / 96.0
        self.W, self.H, self.M = int(380 * s), int(42 * s), int(14 * s)
        back.overrideredirect(True)
        back.attributes("-topmost", True)
        self.back_hwnd = make_layered(back)
        self.x = (back.winfo_screenwidth() - self.W) // 2
        self.y = int(10 * s)
        self.pill = pill_image(self.W, self.H, self.M)
        show_image(self.back_hwnd, self.pill, self.x - self.M, self.y - self.M)

        # front window: icon, text box and mic button
        root = self.root = tk.Toplevel(back)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.config(bg=KEY)
        root.attributes("-transparentcolor", KEY)
        root.geometry(f"{self.W}x{self.H}+{self.x}+{self.y}")
        set_owner(root, self.back_hwnd)

        c = self.c = tk.Canvas(root, width=self.W, height=self.H, bg=KEY, highlightthickness=0, bd=0)
        c.place(x=0, y=0)
        # solid fill inside the pill's straight middle part, so nothing see-through shows
        r = self.H // 2
        c.create_rectangle(r, 2, self.W - r, self.H - 2, fill=PILL, outline="")

        pad = int(7 * s)
        icon_px, mic_px = int(28 * s), int(28 * s)
        self.icon = app_icon(icon_px)
        self.icon_id = c.create_image(pad + icon_px // 2 + 1, self.H // 2, image=self.icon)

        left = pad + icon_px + int(10 * s)
        self.entry = tk.Entry(c, bg=PILL, fg=DIM, insertbackground=FG, relief="flat",
                              font=("Segoe UI Variable Text", 11), highlightthickness=0, bd=0)
        self.entry_w = self.W - left - mic_px - pad - int(8 * s)
        self.entry_win = c.create_window(left, self.H // 2, anchor="w", window=self.entry,
                                         width=self.entry_w)
        self.entry.insert(0, placeholder)
        self.entry.bind("<FocusIn>", self._focus_in)
        self.entry.bind("<FocusOut>", lambda e: self._show_status())
        self.entry.bind("<Return>", self._submit)
        self.entry.bind("<Escape>", lambda e: self._give_focus_back())

        self.mic_imgs = {}
        for name, col in (("idle", BLUE), ("listening", RED), ("working", AMBER)):
            self.mic_imgs[name] = mic_button(mic_px, col)
            self.mic_imgs[name + "_hi"] = mic_button(mic_px, _mix(col, "#ffffff", 0.18))
        self.mic = c.create_image(self.W - pad - mic_px // 2 - 1, self.H // 2, image=self.mic_imgs["idle"])
        c.tag_bind(self.mic, "<Button-1>", self._mic_click)
        c.tag_bind(self.mic, "<Enter>", lambda e: self._set_hover(True))
        c.tag_bind(self.mic, "<Leave>", lambda e: self._set_hover(False))

        root.bind("<Enter>", self._remember_foreground)
        c.tag_bind(self.icon_id, "<ButtonPress-1>", self._drag_start)
        c.tag_bind(self.icon_id, "<B1-Motion>", self._drag)

        # settings: hovering over the bar shows a cog next to the mic; clicking it opens
        # the settings panel under the bar (see panel.py)
        self.panel = None
        self.taskbar = None
        self._last_inside, self._gear_on = 0.0, False
        if settings:
            from panel import Panel
            self.panel = Panel(self, settings)
            gear_px = int(24 * s)
            gx = self.W - pad - mic_px - int(6 * s) - gear_px // 2
            self.gear_imgs = {"off": gear_button(gear_px, DIM),
                              "on": gear_button(gear_px, FG, ring="#2f3644")}
            self.gear = c.create_image(gx, self.H // 2, image=self.gear_imgs["off"], state="hidden")
            self.entry_w_gear = gx - gear_px // 2 - int(4 * s) - left
            c.tag_bind(self.gear, "<Button-1>", lambda e: self.toggle_settings())
            c.tag_bind(self.gear, "<Enter>", lambda e: self._gear_hover(True))
            c.tag_bind(self.gear, "<Leave>", lambda e: self._gear_hover(False))
            self._gear_hi = False

        menu = tk.Menu(root, tearoff=0)
        if settings:
            menu.add_command(label="Settings", command=self.open_settings)
        if on_correct:
            menu.add_command(label="Correct what it heard...", command=on_correct)
        menu.add_command(label="Stop current task", command=on_cancel)
        menu.add_separator()
        menu.add_command(label="Quit VoiceBar", command=on_quit)
        for w in (c, back):
            w.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

        root.after(50, self._pump)
        root.after(450, self._animate)
        if self.panel:
            root.after(300, self._hover_watch)

    # ---- thread-safe entry point ----------------------------------------
    def call(self, fn, *args):
        self.calls.put((fn, args))

    def _pump(self):
        try:
            while True:
                fn, args = self.calls.get_nowait()
                fn(*args)
        except queue.Empty:
            pass
        self.root.after(50, self._pump)

    # ---- state ---------------------------------------------------------------
    def _set_hover(self, on):
        self.hover = on
        self.c.config(cursor="hand2" if on else "")
        self._draw_mic()

    def _draw_mic(self):
        hi = self.hover or (self.state != "idle" and self.pulse)
        self.c.itemconfig(self.mic, image=self.mic_imgs[self.state + ("_hi" if hi else "")])

    def _animate(self):  # gentle pulse while listening or working
        self.pulse = not self.pulse
        if self.state != "idle":
            self._draw_mic()
        self.root.after(450, self._animate)

    def set_state(self, state, text=None):
        self.state = state if state in ("listening", "working") else "idle"
        if self.state != "idle" and self.panel:
            self.panel.hide()
        self._draw_mic()
        self.status = text or self.placeholder
        self._show_status()

    def _show_status(self):
        if self.root.focus_get() is self.entry and self.entry.cget("fg") == FG:
            return  # you're typing; don't overwrite
        self.entry.config(fg=DIM)
        self.entry.delete(0, "end")
        self.entry.insert(0, self.status)

    # ---- reply bubble (also per-pixel alpha, text drawn by Pillow) ------------
    def show_reply(self, text):
        s = self.s
        size = int(13 * s)
        try:
            font = ImageFont.truetype(FONT_FILE, size)
        except OSError:
            font = ImageFont.load_default()
        max_w = self.W - int(36 * s)
        lines = []
        for para in text.splitlines() or [""]:
            line = ""
            for word in para.split():
                trial = (line + " " + word).strip()
                if font.getlength(trial) <= max_w or not line:
                    line = trial
                else:
                    lines.append(line)
                    line = word
            lines.append(line)
        lines = lines[:8]
        lh = int(size * 1.45)
        tw = int(max(font.getlength(l) for l in lines)) if lines else 0
        w, h, m = tw + int(28 * s), lh * len(lines) + int(18 * s), int(12 * s)
        img = pill_image(w, h, m, radius=int(12 * s))
        d = ImageDraw.Draw(img)
        for i, l in enumerate(lines):
            d.text((m + int(14 * s), m + int(9 * s) + i * lh), l, font=font, fill=FG)

        if self.panel:
            self.panel.hide()
        if self.toast is None:
            self.toast = tk.Toplevel(self.back)
            self.toast.overrideredirect(True)
            self.toast.attributes("-topmost", True)
            self.toast_hwnd = make_layered(self.toast)
            self.toast.bind("<Button-1>", lambda e: self._hide_toast())
        x = self.x + (self.W - w) // 2 - m
        y = self.y + self.H + int(6 * s) - m + self.M // 2
        self.toast.deiconify()
        show_image(self.toast_hwnd, img, x, y)
        if self.toast_job:
            self.root.after_cancel(self.toast_job)
        self.toast_job = self.root.after(8000, self._hide_toast)

    def _hide_toast(self):
        if self.toast is not None:
            self.toast.withdraw()

    # ---- "correct what it heard" dialog ---------------------------------------
    def ask_correction(self, heard, done):
        s = self.s
        dlg = tk.Toplevel(self.back)
        dlg.title("Correct what VoiceBar heard")
        try:
            dlg.iconbitmap(str(HERE / "icon.ico"))
        except tk.TclError:
            pass
        dlg.config(bg=PILL)
        dlg.attributes("-topmost", True)
        dlg.resizable(False, False)
        pad = int(14 * s)
        tk.Label(dlg, text="It heard this. Fix any wrong words and it will remember them:",
                 bg=PILL, fg=DIM, font=("Segoe UI Variable Text", 10)).pack(anchor="w", padx=pad, pady=(pad, 4))
        e = tk.Entry(dlg, bg="#171b22", fg=FG, insertbackground=FG, relief="flat",
                     font=("Segoe UI Variable Text", 11), width=48, highlightthickness=1,
                     highlightbackground=EDGE, highlightcolor=BLUE)
        e.pack(fill="x", padx=pad, ipady=int(5 * s))
        e.insert(0, heard)
        e.focus_set()
        e.select_range(0, "end")
        row = tk.Frame(dlg, bg=PILL)
        row.pack(fill="x", padx=pad, pady=pad)

        def finish(run):
            text = e.get()
            dlg.destroy()
            done(text, run)

        def btn(label, cmd, primary=False):
            return tk.Button(row, text=label, command=cmd, relief="flat", bd=0, cursor="hand2",
                             font=("Segoe UI Variable Text", 10),
                             bg=BLUE if primary else EDGE, fg="white",
                             activebackground=_mix(BLUE if primary else EDGE, "#ffffff", 0.15),
                             activeforeground="white", padx=int(12 * s), pady=int(4 * s))

        btn("Learn & run it", lambda: finish(True), primary=True).pack(side="right")
        btn("Just learn", lambda: finish(False)).pack(side="right", padx=(0, 8))
        btn("Cancel", dlg.destroy).pack(side="left")
        e.bind("<Return>", lambda ev: finish(True))
        e.bind("<Escape>", lambda ev: dlg.destroy())
        dlg.update_idletasks()
        dlg.geometry(f"+{self.x + (self.W - dlg.winfo_width()) // 2}+{self.y + self.H + int(20 * s)}")
        round_corners(dlg)
        dlg.focus_force()

    # ---- events -----------------------------------------------------------------
    def _remember_foreground(self, _e=None):
        hwnd = user32.GetForegroundWindow()
        if hwnd and hwnd not in (_hwnd(self.root), self.back_hwnd):
            self.prev_hwnd = hwnd

    def _give_focus_back(self):
        if self.prev_hwnd:
            user32.SetForegroundWindow(self.prev_hwnd)

    def _focus_in(self, _e):
        if self.entry.cget("fg") == DIM:
            self.entry.delete(0, "end")
            self.entry.config(fg=FG)

    def _submit(self, _e):
        text = self.entry.get().strip()
        if self.entry.cget("fg") == DIM or not text:
            return
        self.entry.delete(0, "end")
        self.entry.config(fg=DIM)
        self._give_focus_back()   # so Claude acts on your app, not on this bar
        self.on_submit(text)

    def _mic_click(self, _e):
        self._give_focus_back()
        self.on_mic()

    def _drag_start(self, e):
        if self.panel:
            self.panel.hide()
        self._dx, self._dy = e.x_root - self.x, e.y_root - self.y

    def _drag(self, e):
        self.x, self.y = e.x_root - self._dx, e.y_root - self._dy
        self.root.geometry(f"+{self.x}+{self.y}")
        show_image(self.back_hwnd, self.pill, self.x - self.M, self.y - self.M)

    # ---- show / hide (tray menu, Ctrl+Alt+B) ---------------------------------------
    @property
    def visible(self):
        return self.root.state() != "withdrawn"

    def toggle(self):
        self.hide() if self.visible else self.show()

    def hide(self):
        self._hide_toast()
        if self.panel:
            self.panel.hide()
        self.root.withdraw()
        self.back.withdraw()

    def show(self):
        self.back.deiconify()
        self.root.deiconify()
        show_image(self.back_hwnd, self.pill, self.x - self.M, self.y - self.M)
        self.root.lift()

    # ---- settings panel ------------------------------------------------------------
    def open_settings(self):
        """From a menu: open the panel and keep it until you've been in it."""
        if self.panel:
            if not self.visible:
                self.show()
            self._hide_toast()
            self._forget_clicks()
            self.panel.show(pinned=True)
            self._last_inside = time.time()

    def toggle_settings(self):
        if self.panel.open:
            self.panel.hide()
        else:
            self._hide_toast()
            self._forget_clicks()
            self.panel.show()
        self._draw_gear()

    @staticmethod
    def _forget_clicks():
        """Clear Windows' "clicked since you last asked" flags, so the click that opened
        the panel doesn't count as a click outside it."""
        user32.GetAsyncKeyState(0x01)
        user32.GetAsyncKeyState(0x02)

    def _gear_hover(self, on):
        self._gear_hi = on
        self.c.config(cursor="hand2" if on else "")
        self._draw_gear()

    def _draw_gear(self):
        hi = self._gear_hi or self.panel.open
        self.c.itemconfig(self.gear, image=self.gear_imgs["on" if hi else "off"])

    def _show_gear(self, on):
        if on != self._gear_on:
            self._gear_on = on
            self.c.itemconfig(self.gear, state="normal" if on else "hidden")
            self.c.itemconfig(self.entry_win, width=self.entry_w_gear if on else self.entry_w)
            if not on:
                self._gear_hi = False
                self.c.config(cursor="")

    def _hover_watch(self):
        """Shows the cog while the mouse is over the bar. An open panel closes when you
        click somewhere else, move away from it for a while, or start talking."""
        try:
            px, py = self.root.winfo_pointerxy()
            now = time.time()
            p = self.panel
            in_bar = self.visible and self.x <= px < self.x + self.W and self.y <= py < self.y + self.H
            in_gap = p.open and self.x <= px < self.x + self.W and self.y + self.H <= py < p.rect[1]
            inside = in_bar or in_gap or p.contains(px, py)
            if inside:
                self._last_inside = now
            if p.open:
                clicked = (user32.GetAsyncKeyState(0x01) | user32.GetAsyncKeyState(0x02)) & 0x8001
                if (self.state != "idle" or (clicked and not inside)
                        or (not p.pinned and now - self._last_inside > 1.5)):
                    p.hide()
                    self._draw_gear()
            self._show_gear(self.visible and self.state == "idle"
                            and (p.open or now - self._last_inside < 0.3))
        except Exception as e:
            print(f"(settings hover: {e})")
        self.root.after(30 if self.panel.open else 80, self._hover_watch)

    # ---- taskbar button (optional; see "Show VoiceBar in") ------------------------
    def set_taskbar(self, on):
        """A taskbar button: an invisible, always-minimised window. Clicking it shows or
        hides the bar, like the tray icon."""
        if on and self.taskbar is None:
            t = self.taskbar = tk.Toplevel(self.back)
            t.title("VoiceBar")
            try:
                t.iconbitmap(str(HERE / "icon.ico"))
            except tk.TclError:
                pass
            t.geometry("1x1-32000-32000")
            t.attributes("-alpha", 0.0)
            t.withdraw()
            hwnd = _hwnd(t)
            ex = user32.GetWindowLongPtrW(hwnd, -20)
            user32.SetWindowLongPtrW(hwnd, -20, (ex | 0x40000) & ~0x80)  # APPWINDOW, not TOOLWINDOW
            user32.SetWindowLongPtrW(hwnd, -8, 0)                         # no owner
            t.iconify()
            t.bind("<Map>", self._taskbar_click)
        elif not on and self.taskbar is not None:
            self.taskbar.destroy()
            self.taskbar = None

    def _taskbar_click(self, _e=None):
        t = self.taskbar
        if t is not None and t.state() == "normal":
            t.after_idle(t.iconify)
            self.toggle()

    def run(self):
        self.back.mainloop()
