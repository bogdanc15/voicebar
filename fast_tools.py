"""VoiceBar's own quick tools for Claude, as a tiny MCP server (stdio, JSON-RPC).

Windows-MCP's App tool can take 10+ seconds to launch an app (seen: 13 s for
Calculator). These do the same jobs the way VoiceBar's instant commands do, in well
under a second, and wait until the app's window is really in front, so the next
click or keystroke lands in the right place.

Tools: open_app, switch_to, close_app, type_text, press, web_search, read_window, media.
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
sys.stdout = sys.stderr  # anything printed by helpers must not corrupt the protocol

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
                    "'alt+f4', 'f5', 'win+d', 'ctrl+shift+esc', 'enter', 'esc'. times repeats it.",
     "inputSchema": {"type": "object", "properties": {"keys": {"type": "string"},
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
                    "Much cheaper than Snapshot when you only need to read.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}}},
    {"name": "media",
     "description": "Media keys, work in any player (Spotify, YouTube, ...): play_pause, next, previous, "
                    "mute, volume_up, volume_down.",
     "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": [
         "play_pause", "next", "previous", "mute", "volume_up", "volume_down"]}}, "required": ["action"]}},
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
                return f"ERROR: no app or website called {target!r} on this PC. Try windows-mcp App instead."
            title = _wait_front(target, before)
            if not title:
                return f"Started {shown}, but its window didn't come to the front within 6 s."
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
        win = (args.get("window") or "").strip()
        if win:
            fg_title = _title(user32.GetForegroundWindow()).lower()
            if win.lower() not in fg_title:
                if not intents.focus_window(win):
                    return f"ERROR: no open window matching {win!r}; nothing typed."
                time.sleep(0.2)
                if win.lower() not in _title(user32.GetForegroundWindow()).lower():
                    return f"ERROR: couldn't bring {win!r} to the front; nothing typed."
        fg = user32.GetForegroundWindow()
        if not fg or "voicebar" in _title(fg).lower():
            return "ERROR: no app window in front to type into; open_app/switch_to first."
        _type(text)
        if args.get("enter"):
            time.sleep(0.05)
            intents.keyboard.send("enter")
        return f"Typed {len(text)} characters into {_title(user32.GetForegroundWindow())!r}."
    if name == "press":
        keys = _combo(args.get("keys") or "")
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
    if name == "media":
        keys = {"play_pause": "play/pause media", "next": "next track", "previous": "previous track",
                "mute": "volume mute", "volume_up": "volume up", "volume_down": "volume down"}
        action = args.get("action")
        if action not in keys:
            return f"ERROR: unknown action {action!r}."
        for _ in range(5 if action in ("volume_up", "volume_down") else 1):
            intents.keyboard.send(keys[action])
        return f"Done: {action}."
    return f"ERROR: unknown tool {name!r}."


def send(msg):
    _out.write(json.dumps(msg) + "\n")
    _out.flush()


def main():
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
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
            try:
                text = call(p.get("name"), p.get("arguments") or {})
            except Exception as e:
                text = f"ERROR: {e}"
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": text}], "isError": text.startswith("ERROR")}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": rid, "result": {}})
        else:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"no method {method}"}})


if __name__ == "__main__":
    main()
