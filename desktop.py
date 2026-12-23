"""Fast, checked desktop actions for fast_tools.py: reading and pressing a window's controls
by name (Windows UI Automation, no screenshots or mouse), exact volume, window layout,
finding files, and playing music with proof that it really plays.

Ideas borrowed from open-source projects (all MIT): several steps in one call and checking
the result (hegdeadithyak/winsight-mcp, microsoft/UFO), controls before screenshots
(sbroenne/mcp-windows).
"""
import ctypes
import ctypes.wintypes as wt
import difflib
import os
import re
import threading
import time
import urllib.parse

import intents

user32 = ctypes.windll.user32
NAME, TYPE, RECT, OFFSCREEN, ENABLED, PASSWORD = 30005, 30003, 30001, 30022, 30010, 30019
KINDS = {50000: "button", 50002: "checkbox", 50003: "list", 50004: "field", 50005: "link", 50007: "item",
         50011: "menu", 50013: "option", 50019: "tab", 50024: "item", 50029: "item", 50031: "button",
         50015: "slider", 50020: "text", 50030: "page"}
PRESSABLE = {k for k, v in KINDS.items() if v not in ("text", "page", "slider")}
# Buttons that spend money: the user presses those, always.
MONEY = re.compile(r"\b(?:buy|purchase|pay|place (?:your |the )?order|checkout|check out|subscribe|donate"
                   r"|comprar|pagar|realizar pedido|suscribir\w*|donar"
                   r"|cumpara|plateste|plata|trimite comanda|finalizeaza comanda|aboneaza\w* cu plata|doneaza"
                   r"|acheter|payer|commander|passer (?:la )?commande|s'abonner|faire un don)\b")
_local = threading.local()      # COM objects belong to the thread that made them
_last = []          # controls listed by the last look(), so "click 12" works


def _client():
    if getattr(_local, "uia", None) is None:
        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitialize()
        except OSError:
            pass
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        _local.uia = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}",
                                                  interface=U.IUIAutomation)
        try:                                     # a frozen app must not freeze VoiceBar
            u2 = _local.uia.QueryInterface(U.IUIAutomation2)
            u2.ConnectionTimeout, u2.TransactionTimeout = 2000, 3000
        except Exception:
            pass
    return _local.uia


def title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


class Control:
    def __init__(self, el):
        self.el, self.name = el, re.sub(r"[\ue000-\uf8ff\s]+", " ", el.CachedName or "").strip()
        self.type = el.CachedControlType
        self.kind = KINDS.get(self.type, "")
        self.password = bool(el.GetCachedPropertyValue(PASSWORD))
        self.enabled = bool(el.CachedIsEnabled)
        r = el.CachedBoundingRectangle
        self.box = (r.left, r.top, r.right, r.bottom)

    def __str__(self):
        return f'{self.kind} "{self.name[:70]}"' + ("" if self.enabled else " (off)")


def controls(hwnd, texts=False):
    """The named, visible controls of a window, in reading order of the app itself."""
    a = _client()
    req = a.CreateCacheRequest()
    for p in (NAME, TYPE, RECT, ENABLED, PASSWORD):
        req.AddProperty(p)
    cond = a.CreateAndCondition(a.CreatePropertyCondition(OFFSCREEN, False), a.ControlViewCondition)
    out = []
    try:
        found = a.ElementFromHandle(hwnd).FindAllBuildCache(4, cond, req)
        count = min(found.Length, 3000)
    except Exception:                 # the window is closing or busy
        return out
    for i in range(count):
        try:
            c = Control(found.GetElement(i))
        except Exception:             # it vanished while the page was changing
            continue
        if c.name and c.kind and (texts or c.kind not in ("text", "page")):
            if not out or (out[-1].name, out[-1].kind) != (c.name, c.kind):
                out.append(c)
    return out


def listing(items, limit=90):
    lines = [f"{i} {c}" for i, c in enumerate(items[:limit], 1)]
    return "\n".join(lines) + (f"\n... {len(items) - limit} more" if len(items) > limit else "")


def find(items, name):
    """The control meant by `name`: a number from the last look, or its label."""
    if re.fullmatch(r"#?\d+", name.strip()):
        i = int(name.strip("# ")) - 1
        return _last[i] if 0 <= i < len(_last) else None
    want = intents.fold(name).strip(" .\"'")
    m = re.match(r"(button|link|field|tab|item|option|checkbox|menu|list) (.+)", want)
    rank = ("button", "link", "checkbox", "tab", "option", "field", "menu", "item", "list", "slider")
    folded = sorted(((intents.fold(c.name), c) for c in items if c.kind in rank), key=lambda x: rank.index(x[1].kind))
    for kind, w in ([(m[1], m[2].strip(" \"'"))] if m else []) + [(None, want)]:
        pool = [(n, c) for n, c in folded if kind in (None, c.kind) and c.enabled]
        for test in (lambda n: n == w, lambda n: n.startswith(w + " "),
                     lambda n: len(w) > 2 and re.search(rf"\b{re.escape(w)}\b", n)):
            hit = [c for n, c in pool if test(n)]
            if hit:
                return hit[0]
        close = difflib.get_close_matches(w, [n for n, _ in pool], 1, 0.84)
        if close:
            return next(c for n, c in pool if n == close[0])
    return None


def press(c):
    """Press a control without the mouse if the app allows it, else click its middle."""
    if MONEY.search(intents.fold(c.name)):
        raise PermissionError(f"{c.name!r} spends money, so the user has to press it")
    from comtypes.gen import UIAutomationClient as U
    for pid, iface, act in ((10000, U.IUIAutomationInvokePattern, "Invoke"),
                            (10010, U.IUIAutomationSelectionItemPattern, "Select"),
                            (10015, U.IUIAutomationTogglePattern, "Toggle"),
                            (10005, U.IUIAutomationExpandCollapsePattern, "Expand")):
        try:
            p = c.el.GetCurrentPattern(pid)
            if p:
                getattr(p.QueryInterface(iface), act)()
                return
        except Exception:
            continue
    x, y = (c.box[0] + c.box[2]) // 2, (c.box[1] + c.box[3]) // 2
    if c.box[2] <= c.box[0]:
        raise RuntimeError(f"{c.name!r} can't be pressed")
    old = wt.POINT()
    user32.GetCursorPos(ctypes.byref(old))
    user32.SetCursorPos(x, y)
    user32.mouse_event(2, 0, 0, 0, 0)
    user32.mouse_event(4, 0, 0, 0, 0)
    time.sleep(0.05)
    user32.SetCursorPos(old.x, old.y)


def focused_is_password():
    try:
        return bool(_client().GetFocusedElement().CurrentIsPassword)
    except Exception:
        return False


def look(hwnd, texts=False):
    global _last
    _last = controls(hwnd, texts)
    if len(_last) < 8:          # Chromium apps (Discord, Steam...) build their list on first use
        time.sleep(0.4)
        _last = controls(hwnd, texts)
    return _last


def click(hwnd, name, wait=2.0):
    """Press `name` as soon as it appears; returns (control, names that are new on screen)."""
    end = time.time() + wait
    while True:
        items = controls(hwnd)
        c = find(items, name)
        if c or time.time() > end:
            break
        time.sleep(0.15)
    if not c:
        return None, items
    before = {i.name for i in items}
    press(c)
    time.sleep(0.2)
    try:
        new = [i for i in controls(user32.GetForegroundWindow()) if i.name not in before]
    except Exception:
        new = []
    return c, new


def fill(hwnd, field, text):
    """Put text in a field by its label. Refuses password fields."""
    fields = [c for c in controls(hwnd) if c.type in (50004, 50003) and c.enabled]
    c = find(fields, field) or (fields[0] if len(fields) == 1 else None)
    if not c:
        return None, fields
    if c.password:
        raise PermissionError("that's a password field, so the user has to type it")
    c.el.SetFocus()
    time.sleep(0.05)
    return c, None


# ---- pictures and the mouse, for windows that don't say what's on them -----------------------
_shot = None        # (left, top, scale) of the last screenshot


def screenshot(hwnd, longest=1280):
    """(JPEG in base64, text) of one window."""
    global _shot
    import base64
    import io
    from PIL import ImageGrab
    if not hwnd:
        raise RuntimeError("no window in front")
    r = wt.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)):   # real edges
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    img = ImageGrab.grab((r.left, r.top, r.right, r.bottom), all_screens=True).convert("RGB")
    scale = max(1.0, max(img.size) / longest)
    if scale > 1:
        img = img.resize((round(img.width / scale), round(img.height / scale)))
    _shot = (r.left, r.top, scale)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return base64.b64encode(buf.getvalue()).decode(), f"{title(hwnd)!r}, {img.width}x{img.height}."


def click_at(x, y, button="left"):
    if not _shot:
        return "ERROR: take a screenshot first."
    px, py = round(_shot[0] + x * _shot[2]), round(_shot[1] + y * _shot[2])
    try:                                          # what's there? never press "Buy now" for the user
        el = _client().ElementFromPoint(wt.POINT(px, py))
        if MONEY.search(intents.fold(el.CurrentName or "")):
            return f"ERROR: {el.CurrentName!r} spends money, so the user has to press it."
    except Exception:
        pass
    user32.SetCursorPos(px, py)
    down, up = (8, 16) if button == "right" else (2, 4)
    for _ in range(2 if button == "double" else 1):
        user32.mouse_event(down, 0, 0, 0, 0)
        user32.mouse_event(up, 0, 0, 0, 0)
    time.sleep(0.2)
    return f"Clicked at {x},{y}; in front: {title(user32.GetForegroundWindow())!r}."


def scroll(direction, amount=5):
    hwnd = user32.GetForegroundWindow()
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    old = wt.POINT()
    user32.GetCursorPos(ctypes.byref(old))
    user32.SetCursorPos((r.left + r.right) // 2, (r.top + r.bottom) // 2)     # the wheel acts under the mouse
    for _ in range(max(1, min(amount, 40))):
        user32.mouse_event(0x0800, 0, 0, ctypes.c_uint32(120 if direction.startswith("up") else -120).value, 0)
        time.sleep(0.01)
    time.sleep(0.1)
    user32.SetCursorPos(old.x, old.y)
    return f"Scrolled {direction} in {title(hwnd)!r}."


# ---- exact volume ---------------------------------------------------------------------
def volume(level=None, change=0):
    """Set the PC's volume (0-100), or change it; returns the new level."""
    import comtypes
    from comtypes import GUID, COMMETHOD, HRESULT, POINTER, IUnknown
    from ctypes import c_float, c_int, c_uint, c_void_p

    class IVol(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [COMMETHOD([], HRESULT, n) for n in ("a", "b", "c", "d")] + [
            COMMETHOD([], HRESULT, "SetLevel", (["in"], c_float), (["in"], c_void_p)),
            COMMETHOD([], HRESULT, "e"),
            COMMETHOD([], HRESULT, "GetLevel", (["out"], POINTER(c_float)))]

    class IDev(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], c_uint),
                               (["in"], c_void_p), (["out"], POINTER(POINTER(IUnknown))))]

    class IEnum(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "a"),
                     COMMETHOD([], HRESULT, "Default", (["in"], c_int), (["in"], c_int),
                               (["out"], POINTER(POINTER(IDev))))]
    _client()                                    # makes sure COM is running in this thread
    enum = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IEnum, 23)
    v = enum.Default(0, 1).Activate(IVol._iid_, 23, None).QueryInterface(IVol)
    if level is not None or change:
        now = v.GetLevel() * 100
        v.SetLevel(max(0.0, min(100.0, level if level is not None else now + change)) / 100, None)
    return round(v.GetLevel() * 100)


# ---- window layout ----------------------------------------------------------------------
class _MONITOR(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


def _monitors():
    out = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(h, *_):
        m = _MONITOR(cbSize=ctypes.sizeof(_MONITOR))
        user32.GetMonitorInfoW(h, ctypes.byref(m))
        out.append((h, m.rcWork))
        return True
    user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return sorted(out, key=lambda x: x[1].left)


def arrange(hwnd, how):
    """minimize, maximize, restore, left, right, top, bottom, other_monitor"""
    if how in ("minimize", "maximize", "restore"):
        user32.ShowWindowAsync(hwnd, {"minimize": 6, "maximize": 3, "restore": 9}[how])
        return True
    mons = _monitors()
    user32.MonitorFromWindow.restype = wt.HMONITOR
    here = user32.MonitorFromWindow(hwnd, 2)
    i = next((k for k, (h, _) in enumerate(mons) if h == here), 0)
    was_max = bool(user32.IsZoomed(hwnd))
    if how == "other_monitor":
        if len(mons) < 2:
            return False
        r = mons[(i + 1) % len(mons)][1]
        w, h = r.right - r.left, r.bottom - r.top
        box = (r.left + w // 10, r.top + h // 10, w * 8 // 10, h * 8 // 10)
    elif how in ("left", "right", "top", "bottom"):
        r = mons[i][1]
        w, h = r.right - r.left, r.bottom - r.top
        box = {"left": (r.left, r.top, w // 2, h), "right": (r.left + w // 2, r.top, w - w // 2, h),
               "top": (r.left, r.top, w, h // 2), "bottom": (r.left, r.top + h // 2, w, h - h // 2)}[how]
    else:
        return None
    for _ in range(2):                    # minimized and maximized before that: two steps back
        if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
            user32.ShowWindowAsync(hwnd, 9)
            _until(lambda: not (user32.IsIconic(hwnd) or user32.IsZoomed(hwnd)), 0.6, 0.02)
    user32.SetWindowPos(hwnd, 0, *box, 0x0014)       # no activate, no z-order change
    if was_max and how == "other_monitor":
        user32.ShowWindow(hwnd, 3)
    return True


# ---- files --------------------------------------------------------------------------------
NO_RUN = (".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".scr", ".com", ".reg", ".lnk", ".hta", ".jar", ".wsf")


def find_files(query, limit=8):
    """Files and folders whose name has all the words, newest first: from Windows' search
    index when it's on, else by looking through the user's own folders (2 s at most)."""
    words = [w for w in (re.sub(r"[^\w.-]", "", w) for w in query.split()) if w][:6]
    if not words:
        return []
    try:
        import win32com.client
        con = win32com.client.Dispatch("ADODB.Connection")
        con.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        like = " AND ".join(f"System.FileName LIKE '%{w}%'" for w in words)
        rs = win32com.client.Dispatch("ADODB.Recordset")
        rs.Open(f"SELECT TOP {limit} System.ItemPathDisplay FROM SYSTEMINDEX WHERE scope='file:' AND {like} "
                "ORDER BY System.DateModified DESC", con)
        out = []
        while not rs.EOF:
            out.append(str(rs.Fields.Item(0).Value))
            rs.MoveNext()
        con.Close()
        if out:
            return out
    except Exception:
        pass
    want, home, hits, end = [intents.fold(w) for w in words], os.path.expanduser("~"), [], time.time() + 2
    roots = [os.path.join(b, f) for b in (home, os.environ.get("OneDrive") or home)
             for f in ("Desktop", "Downloads", "Documents", "Pictures", "Videos", "Music")]
    for root in dict.fromkeys(roots):
        for folder, dirs, files in os.walk(root):
            if time.time() > end:
                break
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "AppData")]
            for f in files + dirs:
                if all(w in intents.fold(f) for w in want):
                    hits.append(os.path.join(folder, f))

    def age(p):
        try:
            return -os.path.getmtime(p)
        except OSError:
            return 0
    return sorted(hits, key=age)[:limit]


# ---- music, with proof -------------------------------------------------------------------
_IDLE_TITLE = re.compile(r"spotify(?: (?:premium|free))?", re.I)


def spotify_window():
    wins = intents._windows_matching("spotify")
    return next((h for h in wins if intents.process_name(h) == "spotify"), None)


def now_playing(hwnd=None):
    """'Artist - Song' while Spotify plays, else ''. Its window title says so."""
    hwnd = hwnd or spotify_window()
    t = title(hwnd) if hwnd else ""
    return "" if not t or _IDLE_TITLE.fullmatch(t.strip()) else t


def _until(test, seconds, step=0.1):
    end = time.time() + seconds
    while time.time() < end:
        r = test()
        if r:
            return r
        time.sleep(step)
    return test()


_PLAY = re.compile(r"(?:play|reda|reproducir|lire|lecture|ecouter|asculta)\b")


def play_spotify(query=""):
    """Play something on Spotify and say what's really playing. (ok, text)"""
    hwnd = spotify_window()
    if not hwnd:
        os.startfile("spotify:")
        hwnd = _until(spotify_window, 12)
        if not hwnd:
            return False, "Spotify didn't open."
        time.sleep(1.5)
    was = now_playing(hwnd)
    if not query.strip():
        if was:
            return True, f"Spotify is already playing {was!r}."
        intents.keyboard.send("play/pause media")
        got = _until(lambda: now_playing(hwnd), 3)
        return (True, f"Now playing {got!r}.") if got else (False, "Spotify is open but nothing started playing.")
    os.startfile("spotify:search:" + urllib.parse.quote(query))
    words, asked = set(intents.fold(query).split()), time.time()

    def top_play():
        """The Play button of the best result. The "top result" card's button is only called
        "Play", so it's judged by the links just before it (title, artists)."""
        r = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        bar = r.bottom - 110 * user32.GetDpiForWindow(hwnd) // 96      # below: the player's own Play
        waited = time.time() - asked
        best, score, links, card = None, 0, [], None
        for c in controls(hwnd):
            n = intents.fold(c.name)
            if c.type == 50005:
                links.append(n)
            if c.type != 50000 or not c.enabled or not _PLAY.match(n) or c.box[1] > bar:
                continue
            top = len(n.split()) == 1
            if top:
                card = card or c
            label = set(re.findall(r"\w+", " ".join(links[-3:]) if top else n.split(" ", 1)[1]))
            match = len(words & label) / len(words)
            s = match + (0.1 if top else -0.02 * len(label - words))
            if match and s > score and (match == 1 or waited > 1.5):   # a weak match may be the old page
                best, score = c, s
        return best or (card if waited > 2.5 else None)                # Spotify's own best guess
    c = _until(top_play, 6, 0.2)
    if not c:
        return False, f"Spotify shows results for {query!r}, but no Play button for it was found."
    press(c)
    got = _until(lambda: (now_playing(hwnd) != was and now_playing(hwnd)), 4)
    if got:
        return True, f"Pressed {c.name!r}; now playing {got!r}."
    if now_playing(hwnd):
        return True, f"Pressed {c.name!r}; {now_playing(hwnd)!r} is playing."
    return False, f"Pressed {c.name!r}, but nothing started playing."


_AD = re.compile(r"\b(?:ad|ads|sponsored|anuncio|patrocinado|publicitate|sponsorizat|sponsorise|annonce)\b")


def page_address(hwnd):
    """The web address of the page a browser window shows, or ""."""
    try:
        a = _client()
        found = a.ElementFromHandle(hwnd).FindAll(4, a.CreatePropertyCondition(30003, 50030))      # documents
        for i in range(min(found.Length, 5)):
            url = found.GetElement(i).GetCurrentPropertyValue(30045)
            if isinstance(url, str) and url.startswith("http"):
                return url
    except Exception:                     # the page is changing
        pass
    return ""


def play_youtube(query):
    """Search YouTube and start the video that fits best. (ok, text)"""
    import webbrowser
    webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query))
    words, asked = set(re.findall(r"\w+", intents.fold(query))), time.time()

    def results():
        h = user32.GetForegroundWindow()
        if "youtube" not in intents.fold(title(h)):                     # any browser, e.g. Ecosia
            return None
        url = page_address(h)
        return h if "search_query=" in url or (not url and time.time() - asked > 3) else None
    hwnd = _until(results, 8)
    if not hwnd:
        return False, "the YouTube results didn't open in front."
    was = title(hwnd)

    def video():
        best, score = None, 0
        for c in controls(hwnd):
            n = intents.fold(c.name)
            if c.type != 50005 or len(n) < 8 or _AD.search(n) or c.box[2] - c.box[0] < 60:
                continue
            s = len(words & set(re.findall(r"\w+", n))) / max(1, len(words))
            if s > score:                              # the first of equally good ones: YouTube's order
                best, score = c, s
        return best if best and (score >= 0.5 or time.time() - asked > 4) else None
    c = _until(video, 8, 0.25)
    if not c:
        return False, f"the results for {query!r} are open, but no video could be picked."
    press(c)

    def playing():
        url = page_address(hwnd)                        # the title alone may still be the search page's
        now = title(hwnd)
        return now if ("/watch" in url or "/shorts/" in url or not url) and now != was else None
    got = _until(playing, 6)
    return (True, f"Playing {c.name[:90]!r}; in front: {got!r}.") if got else (False, f"pressed {c.name[:90]!r}, but it didn't open.")
