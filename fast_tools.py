"""VoiceBar's own quick tools for Claude, as a tiny MCP server (stdio, JSON-RPC).

Windows-MCP's App tool can take 10+ seconds to launch an app (seen: 13 s for
Calculator). These do the same jobs the way VoiceBar's instant commands do, in well
under a second, and wait until the app's window is really in front, so the next
click or keystroke lands in the right place.

Tools: open_app, switch_to, close_app, media, type_text.
"""
import ctypes
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
_out = sys.stdout
sys.stdout = sys.stderr  # anything printed by helpers must not corrupt the protocol

import intents  # noqa: E402

user32 = ctypes.windll.user32
_it = None

TOOLS = [
    {"name": "open_app",
     "description": "Open an app or website by name (e.g. 'Calculator', 'Spotify', 'Discord', 'YouTube') "
                    "and wait until its window is in front. Much faster than windows-mcp App. If the app "
                    "is already open it is brought to the front.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "switch_to",
     "description": "Bring an already open window to the front, matched by a word in its title.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "close_app",
     "description": "Close an app's windows politely (like clicking X), matched by a word in the title.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "type_text",
     "description": "Type text into the window in front, like the keyboard would (any language, "
                    "accents included). Set enter=true to press Enter afterwards. Use this right after "
                    "open_app/switch_to; e.g. in Calculator type '12*12='.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"},
                                                      "enter": {"type": "boolean"}}, "required": ["text"]}},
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
        if fg and fg != before and _title(fg):
            time.sleep(0.3)  # let it finish drawing
            return _title(user32.GetForegroundWindow())
        time.sleep(0.1)
    return None


def call(name, args):
    global _it
    _it = _it or intents.Intents()
    target = (args.get("name") or "").strip()
    if name == "open_app":
        if intents.focus_window(target):
            time.sleep(0.15)
            return f"{target} was already open; it's now in front: {_title(user32.GetForegroundWindow())!r}."
        before = user32.GetForegroundWindow()
        shown = _it._open(target)
        if not shown:
            return f"ERROR: no app or website called {target!r} on this PC. Try windows-mcp App instead."
        title = _wait_front(target, before)
        if title:
            return f"Opened {shown}; the window in front is now {title!r}."
        return f"Started {shown}, but its window didn't come to the front within 6 s."
    if name == "switch_to":
        if intents.focus_window(target):
            time.sleep(0.15)
            return f"In front now: {_title(user32.GetForegroundWindow())!r}."
        return f"ERROR: no open window matching {target!r}."
    if name == "close_app":
        return f"Closed {target}." if intents.close_windows(target) else f"ERROR: no (or too many) windows match {target!r}."
    if name == "type_text":
        text = args.get("text") or ""
        if not user32.GetForegroundWindow():
            return "ERROR: no window in front to type into."
        intents.keyboard.write(text, delay=0.005)
        if args.get("enter"):
            time.sleep(0.05)
            intents.keyboard.send("enter")
        return f"Typed {len(text)} characters into {_title(user32.GetForegroundWindow())!r}."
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
                "serverInfo": {"name": "voicebar", "version": "1.0"}}})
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
