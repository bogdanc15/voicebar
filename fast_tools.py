"""VoiceBar's own quick tools for Claude, as a tiny MCP server (stdio, JSON-RPC).

They do things the way VoiceBar's instant commands do, in well under a second, and wait until the app's window is really in front, so the next
click or keystroke lands in the right place.

Tools: open_app, switch_to, close_app, type_text, press, web_search, read_window, media,
play_music, play_video, look, click, fill, window, volume, open_file, screenshot, click_at, scroll, and `do` for several steps in one call.
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import sys
import time
import urllib.parse
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
_out = sys.stdout
if __name__ == "__main__":
    sys.stdout = sys.stderr  # anything printed by helpers must not corrupt the protocol

import desktop  # noqa: E402
import intents  # noqa: E402

user32 = ctypes.windll.user32
_it = None
_URI = re.compile(r"^(?:https?://|www\.|ms-settings:|[a-z][a-z0-9+.-]*:(?!\\))", re.I)

SEARCH = {
    "google": "https://www.google.com/search?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
    "images": "https://www.google.com/search?tbm=isch&q=",
    "maps": "https://www.google.com/maps/search/",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "translate": "https://translate.google.com/?sl=auto&tl=en&text=",
    "spotify": "https://open.spotify.com/search/",
    "amazon": "https://www.amazon.com/s?k=",
    "emag": "https://www.emag.ro/search/",
    "olx": "https://www.olx.ro/oferte/q-",
}

TOOLS = [
    {"name": "open_app",
     "description": "Open an app, website, URL or Settings page and wait until its window is in front "
                    "(instant; much faster than windows-mcp App). name: an app ('Calculator', 'Notepad', "
                    "'Paint', 'Spotify', 'File Explorer'), a site ('YouTube', 'Gmail'), a URL, or a "
                    "Settings page URI such as 'ms-settings:bluetooth'. If the app is already open it's "
                    "brought to the front. new_document=true then presses Ctrl+N for a new blank "
                    "document/tab (use it before writing new text in Notepad, Word, etc., so the "
                    "user's open documents aren't changed).",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"},
                                                      "new_document": {"type": "boolean"}},
                     "required": ["name"]}},
    {"name": "switch_to",
     "description": "Bring an already open window to the front, matched by a word in its title.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "close_app",
     "description": "Close an app's windows politely (like clicking X), matched by a word in the title.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "type_text",
     "description": "Type text into the window in front, like the keyboard would (any language, "
                    "accents included; \\n = Enter). Use right after open_app/switch_to. window: optional "
                    "word from the target window's title; it's brought to the front first and nothing is "
                    "typed if it can't be. enter=true presses Enter afterwards. E.g. Calculator: '23*47='.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"},
                                                      "window": {"type": "string"},
                                                      "enter": {"type": "boolean"}}, "required": ["text"]}},
    {"name": "press",
     "description": "Press a key or key combo in the window in front, e.g. 'ctrl+t', 'ctrl+w', "
                    "'alt+f4', 'f5', 'win+d', 'ctrl+shift+esc', 'enter', 'esc'. times repeats it. window: a word "
                    "from the target's title or its app; it's brought to the front first and nothing is "
                    "pressed if it can't be. Always give it for keys that close, send or delete.",
     "inputSchema": {"type": "object", "properties": {"keys": {"type": "string"}, "window": {"type": "string"},
                                                      "times": {"type": "integer"}}, "required": ["keys"]}},
    {"name": "web_search",
     "description": "Search the web in the user's default browser (new tab), instantly. site: google "
                    "(default), youtube, images, maps, wikipedia, translate, spotify, amazon, emag, olx. "
                    "Keep the query in the words the user said.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"},
                                                      "site": {"type": "string"}}, "required": ["query"]}},
    {"name": "read_window",
     "description": "Read the visible text of the window in front (or of the open window whose title "
                    "has `name`): e.g. Calculator's display, Notepad's text, a dialog or error message. "
                    "Much cheaper than a screenshot when you only need to read.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}}},
    {"name": "media",
     "description": "Media keys, work in any player: play_pause, next, previous, mute.",
     "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": [
         "play_pause", "next", "previous", "mute"]}}, "required": ["action"]}},
    {"name": "play_music",
     "description": "Play a song, artist, album, playlist, genre or mood on Spotify (opens it if needed), "
                    "and check that it really plays: the answer says what's playing now. query: just the "
                    "name ('Kanye West', 'Blinding Lights The Weeknd', 'christmas music'); empty = carry on "
                    "with whatever was playing.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}}},
    {"name": "play_video",
     "description": "Search YouTube and start the video that fits best, in the default browser. Only to "
                    "search without starting one, use web_search with site=youtube.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "look",
     "description": "List the buttons, links, fields and tabs of the window in front (or of `window`), "
                    "numbered, in about 0.2 s. Use it when you don't know a button's name, instead of "
                    "Snapshot or Screenshot. text=true adds the plain text on screen.",
     "inputSchema": {"type": "object", "properties": {"window": {"type": "string"}, "text": {"type": "boolean"}}}},
    {"name": "click",
     "description": "Press a button, link, tab, menu or list item by its name (or its number from look), "
                    "no mouse needed; waits up to 2 s for it to appear. Names are in the app's own "
                    "language. Says what appeared afterwards.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "window": {"type": "string"}},
                     "required": ["name"]}},
    {"name": "fill",
     "description": "Put text in a field by its label, replacing what's there; enter=true submits it.",
     "inputSchema": {"type": "object", "properties": {"field": {"type": "string"}, "text": {"type": "string"},
                                                      "window": {"type": "string"}, "enter": {"type": "boolean"}},
                     "required": ["field", "text"]}},
    {"name": "window",
     "description": "Arrange a window: minimize, maximize, restore, left, right, top, bottom (half the "
                    "screen) or other_monitor. name: a word in its title or its app; empty = the one in front.",
     "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": [
         "minimize", "maximize", "restore", "left", "right", "top", "bottom", "other_monitor"]},
         "name": {"type": "string"}}, "required": ["action"]}},
    {"name": "volume",
     "description": "The PC's volume: level sets it exactly (0-100), change moves it (e.g. -20).",
     "inputSchema": {"type": "object", "properties": {"level": {"type": "integer"}, "change": {"type": "integer"}}}},
    {"name": "open_file",
     "description": "Find a file or folder on this PC by words in its name and open the newest match. "
                    "only_find=true just lists the matches.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "only_find": {"type": "boolean"}},
                     "required": ["name"]}},
    {"name": "screenshot",
     "description": "A picture of the window in front (or of `window`). Slow: only when look finds nothing "
                    "useful (games, drawings) or the user asks what something looks like. Coordinates in "
                    "it work with click_at.",
     "inputSchema": {"type": "object", "properties": {"window": {"type": "string"}}}},
    {"name": "click_at",
     "description": "Click a point of the last screenshot. button: left (default), right or double.",
     "inputSchema": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"},
                                                      "button": {"type": "string"}}, "required": ["x", "y"]}},
    {"name": "scroll",
     "description": "Scroll the window in front: direction up or down, amount in wheel steps (default 5).",
     "inputSchema": {"type": "object", "properties": {"direction": {"type": "string"}, "amount": {"type": "integer"}},
                     "required": ["direction"]}},
    {"name": "do",
     "description": "Do several steps in ONE call: much faster than separate calls, so use it whenever you "
                    "already know the steps. Each step is one of the tools above with its arguments, e.g. "
                    '[{"tool":"open_app","name":"Discord"},{"tool":"press","keys":"ctrl+k"},'
                    '{"tool":"type_text","text":"Alex"},{"tool":"press","keys":"enter"}]. '
                    "It stops at the first step that fails, says which, and lists what's on screen.",
     "inputSchema": {"type": "object", "properties": {"steps": {"type": "array", "items": {
         "type": "object", "properties": {"tool": {"type": "string"}}, "required": ["tool"],
         "additionalProperties": True}}}, "required": ["steps"]}},
]


def _title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _wait_front(name, before, timeout=6.0):
    """Wait for the app's window: one whose title has the name, or a new window in front."""
    end = time.time() + timeout
    while time.time() < end:
        wins = intents._windows_matching(name)
        if wins:
            intents.focus_window(name)
            time.sleep(0.15)
            return _title(user32.GetForegroundWindow())
        fg = user32.GetForegroundWindow()
        if fg and fg != before and _title(fg) and "voicebar" not in _title(fg).lower():
            time.sleep(0.3)  # let it finish drawing
            return _title(user32.GetForegroundWindow())
        time.sleep(0.1)
    return None


# ---- typing: one SendInput batch of Unicode key events, so no character gets lost --------
class _KI(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MI(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _IN(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KI), ("mi", _MI)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def _send_keys(text):
    """Type text as Unicode key presses, one key per SendInput with a short gap: batching
    keys, or going faster than ~12 ms a key, makes Notepad lose or repeat letters
    ("comprar eeee nnn"); so did the keyboard module's write()."""
    events = []
    for ch in text.replace("\r\n", "\n"):
        if ch in "\n\t":
            vk = 0x0D if ch == "\n" else 0x09
            events.append([(vk, 0, 0), (vk, 0, 2)])                   # KEYEVENTF_KEYUP = 2
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            u = int.from_bytes(units[i:i + 2], "little")
            events.append([(0, u, 4), (0, u, 4 | 2)])                 # KEYEVENTF_UNICODE = 4
    for key in events:
        arr = (_IN * 2)()
        for j, (vk, scan, flags) in enumerate(key):
            arr[j].type = 1                                           # INPUT_KEYBOARD
            arr[j].ki = _KI(vk, scan, flags, 0, 0)
        user32.SendInput(2, arr, ctypes.sizeof(_IN))
        time.sleep(0.012)


def _paste(text):
    """Paste text in one go, then put the user's clipboard text back. Returns False (and
    pastes nothing) if the clipboard holds something other than text, e.g. an image."""
    import win32clipboard as cb
    try:
        cb.OpenClipboard()
    except Exception:
        return False
    try:
        fmts, f = [], cb.EnumClipboardFormats(0)
        while f:
            fmts.append(f)
            f = cb.EnumClipboardFormats(f)
        text_fmts = {cb.CF_TEXT, cb.CF_UNICODETEXT, cb.CF_OEMTEXT, cb.CF_LOCALE}
        if any(f not in text_fmts and f < 0xC000 for f in fmts):
            return False                                  # an image/file list: don't lose it
        old = cb.GetClipboardData(cb.CF_UNICODETEXT) if cb.CF_UNICODETEXT in fmts else None
        cb.EmptyClipboard()
        cb.SetClipboardData(cb.CF_UNICODETEXT, text)
        try:  # keep the pasted text out of the Win+V clipboard history
            cb.SetClipboardData(cb.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing"),
                                b"\0\0\0\0")
        except Exception:
            pass
    finally:
        cb.CloseClipboard()
    intents.keyboard.send("ctrl+v")
    time.sleep(0.25)                                      # let the app read it before restoring
    try:
        cb.OpenClipboard()
        cb.EmptyClipboard()
        if old is not None:
            cb.SetClipboardData(cb.CF_UNICODETEXT, old)
        cb.CloseClipboard()
    except Exception:
        pass
    return True


def _type(text):
    """Short plain text (e.g. '23*47=' for Calculator) as key presses; the rest is pasted,
    which is instant and exact in any language."""
    if len(text) <= 16 and text.isascii() or not _paste(text.replace("\n", "\r\n")):
        _send_keys(text)


def _bring(win):
    """Make sure `win` is the window in front. Returns what's wrong, or None."""
    win = (win or "").strip()
    if not win:
        return None
    wins = intents._windows_matching(win)
    if not wins:
        return f"no open window matching {win!r}"
    for _ in range(2):
        if user32.GetForegroundWindow() in wins:
            return None
        intents.focus_window(win)
        time.sleep(0.2)
    return None if user32.GetForegroundWindow() in wins else f"couldn't bring {win!r} to the front"


def _ready(hwnd, timeout=2.0):
    """A window that just opened may show before it listens: wait for its controls, or its
    first keystrokes get lost (seen with Calculator)."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            if len(desktop.controls(hwnd)) >= 5:
                break
        except Exception:
            break
        time.sleep(0.1)
    time.sleep(0.25)


def _combo(keys):
    k = keys.strip().lower().replace(" ", "")
    k = re.sub(r"\bwin\b", "windows", k)
    return k.replace("control", "ctrl").replace("escape", "esc").replace("return", "enter")


def _read(hwnd, limit=2500, budget=2.5):
    import uiautomation as auto
    root = auto.ControlFromHandle(hwnd)
    out, seen, end = [], set(), time.time() + budget
    for c, _ in auto.WalkControl(root, maxDepth=14):
        if time.time() > end or sum(map(len, out)) > limit:
            break
        kind = c.ControlTypeName
        if kind not in ("TextControl", "DocumentControl", "EditControl"):
            continue
        v = ""
        if kind != "TextControl":
            try:
                v = c.GetValuePattern().Value
            except Exception:
                v = ""
        v = re.sub(r"[\ue000-\uf8ff]", "", v or c.Name or "").strip()   # icon-font glyphs
        if len(v) > 1 and v not in seen:
            seen.add(v)
            out.append(v)
    text = "\n".join(out)
    return text[:limit] + (" ..." if len(text) > limit else "")


def call(name, args):
    global _it
    _it = _it or intents.Intents()
    if name == "do":
        return _do(args.get("steps") or [])
    target = (args.get("name") or "").strip()
    if name == "open_app":
        before = user32.GetForegroundWindow()
        if _URI.match(target):
            uri = "https://" + target if target.lower().startswith("www.") else target
            os.startfile(uri)
            if uri.lower().startswith("ms-settings:"):
                title = _wait_front("Settings", before)
                return f"Opened {uri}; in front: {title!r}." if title else f"Opened {uri}."
            time.sleep(0.5)
            return f"Opened {uri} in the default browser/handler."
        if intents.focus_window(target):
            time.sleep(0.15)
            msg = f"{target} was already open; it's now in front: {_title(user32.GetForegroundWindow())!r}."
        else:
            shown = _it._open(target)
            if not shown:
                return f"ERROR: no app or website called {target!r} on this PC. Try open_file, or a web_search."
            title = _wait_front(target, before)
            if not title:
                return f"Started {shown}, but its window didn't come to the front within 6 s."
            _ready(user32.GetForegroundWindow())
            msg = f"Opened {shown}; the window in front is now {title!r}."
        if args.get("new_document"):
            time.sleep(0.3)
            intents.keyboard.send("ctrl+n")
            time.sleep(0.5)
            msg += f" Pressed Ctrl+N for a new document; in front: {_title(user32.GetForegroundWindow())!r}."
        return msg
    if name == "switch_to":
        if intents.focus_window(target):
            time.sleep(0.15)
            return f"In front now: {_title(user32.GetForegroundWindow())!r}."
        return f"ERROR: no open window matching {target!r}."
    if name == "close_app":
        return f"Closed {target}." if intents.close_windows(target) else f"ERROR: no (or too many) windows match {target!r}."
    if name == "type_text":
        text = args.get("text") or ""
        problem = _bring(args.get("window"))
        if problem:
            return f"ERROR: {problem}; nothing typed."
        fg = user32.GetForegroundWindow()
        if not fg or "voicebar" in _title(fg).lower():
            return "ERROR: no app window in front to type into; open_app/switch_to first."
        if desktop.focused_is_password():
            return "ERROR: that's a password field; the user has to type it."
        _type(text)
        if args.get("enter"):
            time.sleep(0.05)
            intents.keyboard.send("enter")
        return f"Typed {len(text)} characters into {_title(user32.GetForegroundWindow())!r}."
    if name == "press":
        keys = _combo(args.get("keys") or "")
        problem = _bring(args.get("window"))
        if problem:
            return f"ERROR: {problem}; nothing pressed."
        try:
            for _ in range(max(1, min(int(args.get("times") or 1), 50))):
                intents.keyboard.send(keys)
                time.sleep(0.03)
        except ValueError as e:
            return f"ERROR: unknown key in {keys!r} ({e})."
        time.sleep(0.15)
        return f"Pressed {keys}; in front: {_title(user32.GetForegroundWindow())!r}."
    if name == "web_search":
        q = (args.get("query") or "").strip()
        site = (args.get("site") or "google").strip().lower()
        base = SEARCH.get(site, SEARCH["google"])
        if site not in SEARCH:                    # unknown site: search Google for it
            q = f"{q} {site}"
        webbrowser.open(base + urllib.parse.quote_plus(q))
        time.sleep(0.3)
        return f"Opened a {site if site in SEARCH else 'google'} search for {q!r} in the default browser."
    if name == "read_window":
        if target:
            wins = intents._windows_matching(target)
            if not wins:
                return f"ERROR: no open window matching {target!r}."
            hwnd = wins[0]
        else:
            hwnd = user32.GetForegroundWindow()
        text = _read(hwnd)
        return f"{_title(hwnd)!r} shows:\n{text}" if text else f"No readable text in {_title(hwnd)!r}."
    if name == "play_music":
        ok, text = desktop.play_spotify(args.get("query") or "")
        return text if ok else "ERROR: " + text
    if name == "play_video":
        ok, text = desktop.play_youtube((args.get("query") or "").strip())
        return text if ok else "ERROR: " + text
    if name in ("click_at", "scroll"):
        return (desktop.click_at(int(args["x"]), int(args["y"]), args.get("button") or "left") if name == "click_at"
                else desktop.scroll(args.get("direction") or "down", int(args.get("amount") or 5)))
    if name in ("look", "click", "fill", "window"):
        win = (args.get("window") if name != "window" else args.get("name")) or ""
        hwnd = user32.GetForegroundWindow()
        if win.strip():
            wins = intents._windows_matching(win)
            if not wins:
                return f"ERROR: no open window matching {win!r}."
            if hwnd not in wins:
                hwnd = wins[0]
                if name != "window":
                    intents.focus_window(win)
                    time.sleep(0.15)
        if not hwnd or "voicebar" in _title(hwnd).lower():
            return "ERROR: no app window in front; open_app/switch_to first."
        return _on_window(name, hwnd, args)
    if name == "volume":
        if args.get("level") is None and not args.get("change"):
            return f"The volume is {desktop.volume()}%."
        return f"The volume is now {desktop.volume(args.get('level'), args.get('change') or 0)}%."
    if name == "open_file":
        hits = desktop.find_files(target)
        if not hits:
            return f"ERROR: no file or folder with {target!r} in its name."
        shown = "; ".join(hits[:6])
        if args.get("only_find"):
            return f"Found: {shown}"
        if hits[0].lower().endswith(desktop.NO_RUN):
            return f"ERROR: the newest match is a program or script, so it wasn't started. Found: {shown}"
        os.startfile(hits[0])
        return f"Opened {hits[0]}." + (f" Other matches: {'; '.join(hits[1:5])}" if hits[1:] else "")
    if name == "media":
        keys = {"play_pause": "play/pause media", "next": "next track", "previous": "previous track",
                "mute": "volume mute"}
        action = args.get("action")
        if action not in keys:
            return f"ERROR: unknown action {action!r}."
        intents.keyboard.send(keys[action])
        if action == "mute" or not desktop.spotify_window():
            return f"Done: {action}."
        time.sleep(0.5)
        playing = desktop.now_playing()
        return f"Done: {action}. Spotify: " + (f"playing {playing!r}." if playing else "paused.")
    return f"ERROR: unknown tool {name!r}."


def _on_window(name, hwnd, args):
    if name == "window":
        how = args.get("action") or ""
        done = desktop.arrange(hwnd, how)
        if done is None:
            return f"ERROR: unknown window action {how!r}."
        return f"{how}: {_title(hwnd)!r}." if done else "ERROR: there's only one monitor."
    if name == "look":
        items = desktop.look(hwnd, bool(args.get("text")))
        return (f"{_title(hwnd)!r} has:\n{desktop.listing(items)}" if items else
                f"{_title(hwnd)!r} doesn't say what's on it; use the keyboard, or screenshot and click_at.")
    if name == "fill":
        c, others = desktop.fill(hwnd, args.get("field") or "", args.get("text") or "")
        if not c:
            return f"ERROR: no field {args.get('field')!r}. Fields: " + ", ".join(map(str, others[:15]))
        intents.keyboard.send("ctrl+a")
        _type(args.get("text") or "")
        if args.get("enter"):
            time.sleep(0.05)
            intents.keyboard.send("enter")
        return f"Filled {c}."
    c, new = desktop.click(hwnd, args.get("name") or "")
    if not c:
        return (f"ERROR: nothing called {args.get('name')!r} in {_title(hwnd)!r}. It has:\n"
                + desktop.listing(new, 60))
    seen = "; ".join(str(i) for i in new[:12])
    return f"Pressed {c}; in front: {_title(user32.GetForegroundWindow())!r}." + (f" New: {seen}" if seen else "")


def _do(steps):
    """Several steps in one call; stops at the first that fails."""
    if not isinstance(steps, list) or not steps:
        return "ERROR: steps must be a list of steps."
    done = []
    for n, step in enumerate(steps[:20], 1):
        step = dict(step) if isinstance(step, dict) else {}
        tool = step.pop("tool", "")
        if tool == "wait":
            time.sleep(min(float(step.get("seconds") or 0.5), 5))
            continue
        if tool == "do" or tool not in {t["name"] for t in TOOLS}:
            text = f"ERROR: unknown tool {tool!r}."
        else:
            try:
                text = call(tool, step)
            except Exception as e:
                text = f"ERROR: {e}"
        done.append(f"{n}. {text}")
        if text.startswith("ERROR"):
            if "It has:" not in text:
                try:
                    fg = user32.GetForegroundWindow()
                    done.append(f"In front: {_title(fg)!r}\n" + desktop.listing(desktop.look(fg), 40))
                except Exception:
                    pass
            return f"ERROR at step {n} of {len(steps)}; the ones before it are done.\n" + "\n".join(done)
        if n < len(steps) and tool in ("press", "type_text", "fill"):
            time.sleep(0.12)                       # let the app react before the next step
    return "All done.\n" + "\n".join(done)


def send(msg):
    _out.write(json.dumps(msg) + "\n")
    _out.flush()


def _requests():
    """Requests as they come in, each with the turn it belongs to (see gate.py). They're read by a
    thread of their own, so a call that's cancelled while it waits is noticed."""
    import queue
    import threading
    import gate
    door, box = gate.from_env(), queue.Queue()

    def read():
        for line in sys.stdin:
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                continue
            if req.get("method") == "notifications/cancelled":
                CANCELLED.add((req.get("params") or {}).get("requestId"))
            box.put((req, door.read()[0] if door else 0))
        box.put(None)
    threading.Thread(target=read, daemon=True).start()
    while (item := box.get()) is not None:
        yield (*item, door)


CANCELLED = set()


def main():
    for req, turn, door in _requests():
        rid, method = req.get("id"), req.get("method")
        if rid is None:          # notifications need no answer
            continue
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": req.get("params", {}).get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "voicebar", "version": "1.1"}}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            p = req.get("params", {})
            image = None
            try:
                if rid in CANCELLED or door and not door.wait(turn, lambda: rid in CANCELLED):
                    raise RuntimeError("not done: the user went on talking")
                if p.get("name") == "screenshot":
                    win = (p.get("arguments") or {}).get("window")
                    problem = _bring(win)
                    if problem:
                        raise RuntimeError(problem)
                    image, text = desktop.screenshot(user32.GetForegroundWindow())
                else:
                    text = call(p.get("name"), p.get("arguments") or {})
            except Exception as e:
                text = f"ERROR: {e}"
            if image:
                send({"jsonrpc": "2.0", "id": rid, "result": {"content": [
                    {"type": "image", "data": image, "mimeType": "image/jpeg"}, {"type": "text", "text": text}]}})
                continue
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": text}], "isError": text.startswith("ERROR")}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": rid, "result": {}})
        else:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"no method {method}"}})


if __name__ == "__main__":
    main()
