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

from PIL import Image, ImageDraw, ImageFilter, ImageTk

import fonts
import theme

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
C = dict(theme.CLASSIC)  # the ones that change with the look (theme.py)
FG = "#eef1f6"
LINK = "#6ea8ff"
BLUE = "#3b82f6"      # idle mic
RED = "#ef4444"       # listening
AMBER = "#f59e0b"     # working
KEY = "#010101"       # see-through colour of the top window
SS = 4                # supersampling for drawn shapes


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


class _MONITOR(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("all", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]


user32.MonitorFromPoint.restype = wt.HMONITOR
user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(_MONITOR)]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]


def work_area(x, y):
    """(left, top, right, bottom) of the screen this point is on, without the taskbar."""
    mi = _MONITOR(ctypes.sizeof(_MONITOR))
    if not user32.GetMonitorInfoW(user32.MonitorFromPoint(wt.POINT(x, y), 2), ctypes.byref(mi)):
        return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    return mi.work.left, mi.work.top, mi.work.right, mi.work.bottom


def set_visible(hwnd, on):
    """Show (without taking the focus) or hide a window, straight away. Tk's own way first shows
    it where it was the last time, which looked like the menu jumping after the bar was moved."""
    user32.ShowWindow(hwnd, 8 if on else 0)          # SW_SHOWNA / SW_HIDE


def make_layered(widget):
    hwnd = _hwnd(widget)
    ex = user32.GetWindowLongPtrW(hwnd, -20)
    user32.SetWindowLongPtrW(hwnd, -20, ex | 0x80000 | 0x80)  # WS_EX_LAYERED | WS_EX_TOOLWINDOW
    return hwnd


class Layer:
    """Shows RGBA Pillow images as a whole window, with per-pixel transparency. It keeps its
    bitmap between pictures, which makes it quick enough for moving ones."""

    def __init__(self, hwnd):
        self.hwnd, self.size, self.mem, self.bmp = hwnd, None, None, None

    def show(self, img, x, y):
        w, h = img.size
        screen = user32.GetDC(None)
        if self.size != (w, h):
            self.free()
            self.mem = gdi32.CreateCompatibleDC(screen)
            bmi = _BMIH(ctypes.sizeof(_BMIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            self.bits = ctypes.c_void_p()
            self.bmp = gdi32.CreateDIBSection(self.mem, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
            self.old = gdi32.SelectObject(self.mem, self.bmp)
            self.size = (w, h)
        r, g, b, a = img.convert("RGBa").split()         # RGBa: colours already multiplied by alpha
        ctypes.memmove(self.bits, Image.merge("RGBA", (b, g, r, a)).tobytes(), w * h * 4)
        for _ in range(2):
            if user32.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(wt.POINT(x, y)), ctypes.byref(wt.SIZE(w, h)),
                                          self.mem, ctypes.byref(wt.POINT(0, 0)), 0,
                                          ctypes.byref(_BLEND(0, 0, 255, 1)), 2):
                break
            # Tk sometimes makes it a window with one transparency for everything, and Windows then
            # refuses pictures with their own: taking the "layered" mark off and on again clears that.
            ex = user32.GetWindowLongPtrW(self.hwnd, -20)
            user32.SetWindowLongPtrW(self.hwnd, -20, ex & ~0x80000)
            user32.SetWindowLongPtrW(self.hwnd, -20, ex | 0x80000)
        user32.ReleaseDC(None, screen)

    def free(self):
        if self.mem:
            gdi32.SelectObject(self.mem, self.old)
            gdi32.DeleteObject(self.bmp)
            gdi32.DeleteDC(self.mem)
        self.mem = self.bmp = self.size = None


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
        r, g, b = _rgb(C["EDGE"])
        col = ctypes.c_int(r | (g << 8) | (b << 16))
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(col), 4)
    except Exception:
        pass


# ---- artwork --------------------------------------------------------------------
def pill_image(w, h, margin, radius=None, fill=None, edge=None):
    """Rounded pill with a soft drop shadow, anti-aliased. Returns an RGBA image
    of size (w + 2*margin, h + 2*margin)."""
    r = radius if radius is not None else h / 2
    full = (w + 2 * margin, h + 2 * margin)
    # the shadow is soft anyway: drawn at normal size, which is ten times as quick
    shadow = Image.new("L", full, 0)
    ImageDraw.Draw(shadow).rounded_rectangle([margin, margin + 3, w + margin, h + margin + 3], radius=r, fill=120)
    img = Image.new("RGBA", full, (0, 0, 0, 0))
    img.putalpha(shadow.filter(ImageFilter.GaussianBlur(margin * 0.45)))
    pill = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(pill)
    d.rounded_rectangle([0, 0, w * SS - 1, h * SS - 1], radius=r * SS, fill=edge or C["EDGE"])
    b = 1.2 * SS
    d.rounded_rectangle([b, b, w * SS - 1 - b, h * SS - 1 - b], radius=r * SS - b, fill=fill or C["PILL"])
    img.alpha_composite(pill.resize((w, h), Image.LANCZOS), (margin, margin))
    return img


def mic_button(size, color):
    S = size * SS
    im = Image.new("RGBA", (S, S), _rgb(C["PILL"]) + (255,))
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
    im = Image.new("RGBA", (S, S), _rgb(C["PILL"]) + (255,))
    d = ImageDraw.Draw(im)
    bg = ring or C["PILL"]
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


def app_icon(size, look="classic"):
    ico = Image.open(theme.icon(look)).convert("RGBA").resize((size, size), Image.LANCZOS)
    bg = Image.new("RGBA", (size, size), _rgb(C["PILL"]) + (255,))
    return ImageTk.PhotoImage(Image.alpha_composite(bg, ico))


# ---- the bar ----------------------------------------------------------------------
class Bar:
    def __init__(self, on_submit, on_mic, on_cancel, on_quit, on_correct=None,
                 placeholder="Ask Claude...", settings=None, look="classic"):
        self.look = look
        C.update(theme.colors(look))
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
        self.screen = Layer(self.back_hwnd)
        self._draw_pill()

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
        self.fill = c.create_rectangle(r, 2, self.W - r, self.H - 2, fill=C["PILL"], outline="")

        pad = int(7 * s)
        icon_px, mic_px = int(28 * s), int(28 * s)
        self.icon = app_icon(icon_px, look)
        self.icon_id = c.create_image(pad + icon_px // 2 + 1, self.H // 2, image=self.icon)

        left = pad + icon_px + int(10 * s)
        self.entry_font = fonts.tk(11, placeholder)
        self.entry = tk.Entry(c, bg=C["PILL"], fg=C["DIM"], insertbackground=FG, relief="flat",
                              font=fonts.tk(11, placeholder), highlightthickness=0, bd=0)
        self.entry_text = tk.StringVar(root)
        self.entry_text.trace_add("write", self._fit_font)
        self.entry.config(textvariable=self.entry_text)
        self.entry_w = self.W - left - mic_px - pad - int(8 * s)
        self.entry_win = c.create_window(left, self.H // 2, anchor="w", window=self.entry,
                                         width=self.entry_w)
        self.entry.insert(0, placeholder)
        self.entry.bind("<FocusIn>", self._focus_in)
        self.entry.bind("<FocusOut>", lambda e: self._show_status())
        self.entry.bind("<Return>", self._submit)
        self.entry.bind("<Escape>", lambda e: self._give_focus_back())

        self.sizes = icon_px, mic_px, int(24 * s)
        self._draw_buttons()
        self.mic = c.create_image(self.W - pad - mic_px // 2 - 1, self.H // 2, image=self.mic_imgs["idle"])
        c.tag_bind(self.mic, "<Button-1>", self._mic_click)
        c.tag_bind(self.mic, "<Enter>", lambda e: self._set_hover(True))
        c.tag_bind(self.mic, "<Leave>", lambda e: self._set_hover(False))

        root.bind("<Enter>", self._mouse_in)
        back.bind("<Enter>", self._mouse_in)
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

        root.after(20, self._pump)
        root.after(450, self._animate)
        if self.panel:
            root.after(300, self._hover_watch)
            root.after(1200, self.panel.prepare)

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
        self.root.after(20, self._pump)

    # ---- the look: everyday or Christmas (theme.py) ------------------------------
    def _draw_pill(self):
        self.pill = pill_image(self.W, self.H, self.M)
        if self.look == "christmas":
            r = self.H // 2
            theme.snow_cap(self.pill, self.M + r * 0.55, self.M + self.W - r * 0.55, self.M + 1.5 * self.s, self.s)
        self._show_pill()

    def _show_pill(self):
        self.screen.show(self.pill, self.x - self.M, self.y - self.M)

    def _draw_buttons(self):
        icon_px, mic_px, gear_px = self.sizes
        self.mic_imgs = {}
        for name, col in (("idle", BLUE), ("listening", RED), ("working", AMBER)):
            self.mic_imgs[name] = mic_button(mic_px, col)
            self.mic_imgs[name + "_hi"] = mic_button(mic_px, _mix(col, "#ffffff", 0.18))
        self.gear_imgs = {"off": gear_button(gear_px, C["DIM"]), "on": gear_button(gear_px, FG, ring=C["RING"])}

    def set_look(self, look):
        """Change everything that's on the screen to another look."""
        if look == self.look:
            return
        waiting = self.entry.cget("fg") == C["DIM"]          # showing a status, not your own typing
        self.look = look
        C.update(theme.colors(look))
        self._draw_pill()
        self._draw_buttons()
        self.icon = app_icon(self.sizes[0], look)
        self.c.itemconfig(self.icon_id, image=self.icon)
        self.c.itemconfig(self.fill, fill=C["PILL"])
        self.entry.config(bg=C["PILL"], fg=C["DIM"] if waiting else FG)
        self._draw_mic()
        if self.taskbar is not None:
            self.taskbar.iconbitmap(str(theme.icon(look, "ico")))
        if self.panel:
            self._draw_gear()
            self.panel.restyle()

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

    def _fit_font(self, *_):
        """Your own font may lack a letter of what's in the box now (see fonts.py)."""
        font = fonts.tk(11, self.entry_text.get())
        if font != self.entry_font:
            self.entry_font = font
            self.entry.config(font=font)

    def _show_status(self):
        if self.root.focus_get() is self.entry and self.entry.cget("fg") == FG:
            return  # you're typing; don't overwrite
        self.entry.config(fg=C["DIM"])
        self.entry.delete(0, "end")
        self.entry.insert(0, self.status)

    # ---- reply bubble (also per-pixel alpha, text drawn by Pillow) ------------
    def show_reply(self, text):
        s = self.s
        size = int(13 * s)
        font = fonts.Face(size)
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
        if len(lines) > 12:
            lines = lines[:12]
            lines[-1] += " ..."
        lh = int(size * 1.45)
        tw = int(max(font.getlength(l) for l in lines)) if lines else 0
        w, h, m = tw + int(28 * s), lh * len(lines) + int(18 * s), int(12 * s)
        img = pill_image(w, h, m, radius=int(12 * s))
        d = ImageDraw.Draw(img)
        for i, l in enumerate(lines):
            font.draw(d, (m + int(14 * s), m + int(9 * s) + i * lh), l, FG)

        if self.panel:
            self.panel.hide()
        if self.toast is None:
            self.toast = tk.Toplevel(self.back)
            self.toast.overrideredirect(True)
            self.toast.attributes("-topmost", True)
            self.toast.geometry("1x1-32000-32000")
            self.toast_hwnd = make_layered(self.toast)
            self.toast_screen = Layer(self.toast_hwnd)
            self.toast.bind("<Button-1>", lambda e: self._hide_toast())
        l, t, r, b = work_area(self.x + self.W // 2, self.y + self.H // 2)
        x = max(l, min(self.x + (self.W - w) // 2, r - w)) - m
        y = self.y + self.H + int(6 * s) + self.M // 2
        if y + h > b:                                 # the bar is at the bottom of the screen
            y = self.y - int(6 * s) - h
        self.toast_screen.show(img, x, y - m)
        set_visible(self.toast_hwnd, True)
        if self.toast_job:
            self.root.after_cancel(self.toast_job)
        self.toast_job = self.root.after(max(8000, 65 * len(text)), self._hide_toast)      # longer answers stay longer

    def _hide_toast(self):
        if self.toast is not None:
            set_visible(self.toast_hwnd, False)

    # ---- "correct what it heard" dialog ---------------------------------------
    def ask_correction(self, heard, done):
        s = self.s
        dlg = tk.Toplevel(self.back)
        dlg.title("Correct what VoiceBar heard")
        try:
            dlg.iconbitmap(str(theme.icon(self.look, "ico")))
        except tk.TclError:
            pass
        dlg.config(bg=C["PILL"])
        dlg.attributes("-topmost", True)
        dlg.resizable(False, False)
        pad = int(14 * s)
        tk.Label(dlg, text="It heard this. Fix any wrong words and it will remember them:",
                 bg=C["PILL"], fg=C["DIM"], font=fonts.tk(10)).pack(anchor="w", padx=pad, pady=(pad, 4))
        e = tk.Entry(dlg, bg="#171b22", fg=FG, insertbackground=FG, relief="flat",
                     font=fonts.tk(11), width=48, highlightthickness=1,
                     highlightbackground=C["EDGE"], highlightcolor=BLUE)
        e.pack(fill="x", padx=pad, ipady=int(5 * s))
        e.insert(0, heard)
        e.focus_set()
        e.select_range(0, "end")
        row = tk.Frame(dlg, bg=C["PILL"])
        row.pack(fill="x", padx=pad, pady=pad)

        def finish(run):
            text = e.get()
            dlg.destroy()
            done(text, run)

        def btn(label, cmd, primary=False):
            return tk.Button(row, text=label, command=cmd, relief="flat", bd=0, cursor="hand2",
                             font=fonts.tk(10),
                             bg=BLUE if primary else C["EDGE"], fg="white",
                             activebackground=_mix(BLUE if primary else C["EDGE"], "#ffffff", 0.15),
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

    def _mouse_in(self, _e=None):
        self._remember_foreground()
        if self.panel and self.state == "idle":       # the cog appears at once
            self._last_inside = time.time()
            self._show_gear(True)

    def _give_focus_back(self):
        if self.prev_hwnd:
            user32.SetForegroundWindow(self.prev_hwnd)

    def _focus_in(self, _e):
        if self.entry.cget("fg") == C["DIM"]:
            self.entry.delete(0, "end")
            self.entry.config(fg=FG)

    def _submit(self, _e):
        text = self.entry.get().strip()
        if self.entry.cget("fg") == C["DIM"] or not text:
            return
        self.entry.delete(0, "end")
        self.entry.config(fg=C["DIM"])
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
        self._show_pill()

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
        self._show_pill()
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
            inside = in_bar or p.bridge(px, py) or p.contains(px, py)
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
                t.iconbitmap(str(theme.icon(self.look, "ico")))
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
