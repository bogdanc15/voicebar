"""Instant commands: simple requests handled on the PC directly, without asking Claude.

Covered (anything else goes to Claude):
  open/launch/start <app or website>      "open Spotify", "can you launch Discord for me"
  close/quit <app>                         "close Notepad"  (same as clicking its X)
  search YouTube/Google for <thing>        "search YouTube for GTA 6 trailer", "google cheap flights"
  media keys                               "pause", "play", "next song", "previous track", "mute",
                                           "volume up/down", "turn it up/down"
  show desktop / minimize everything
Returns a short reply string when it handled the command, or None.
"""
import ctypes
import difflib
import os
import re
import urllib.parse
import webbrowser
from ctypes import wintypes as wt
from pathlib import Path

import keyboard

FILLER_START = re.compile(
    r"^(?:(?:yo|hey|hi|hello|ok|okay|so|um|uh|please|pls|claude|now|just|"
    r"can you|could you|would you|will you|can u|i want you to|i need you to|"
    r"i want to|i wanna|go ahead and|let's|lets)\b[\s,!.]*)+", re.I)
FILLER_END = re.compile(
    r"(?:[\s,]+(?:for me|please|pls|now|real quick|right now|thanks|thank you|thx|"
    r"for me please|again))+$", re.I)

SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com",
    "gmail": "https://mail.google.com", "netflix": "https://www.netflix.com",
    "twitch": "https://www.twitch.tv", "reddit": "https://www.reddit.com",
    "twitter": "https://x.com", "x": "https://x.com", "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com", "tiktok": "https://www.tiktok.com",
    "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    "github": "https://github.com", "amazon": "https://www.amazon.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "whatsapp web": "https://web.whatsapp.com",
}
BUILTIN = {  # Windows apps that have no Start-menu shortcut file
    "notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "task manager": "taskmgr.exe", "settings": "ms-settings:", "cmd": "cmd.exe",
    "command prompt": "cmd.exe", "terminal": "wt.exe", "powershell": "powershell.exe",
    "snipping tool": "ms-screenclip:", "camera": "microsoft.windows.camera:",
}
MEDIA = [
    (r"(?:pause|stop)(?: the)?(?: music| song| video| it)?", "play/pause media", "Paused."),
    (r"(?:play|resume|unpause|continue)(?: the)?(?: music| song| video| it)?", "play/pause media", "Playing."),
    (r"(?:next|skip)(?: the)?(?: song| track| one| video)?|skip(?: this)?(?: song| track)?",
     "next track", "Skipped to the next track."),
    (r"(?:previous|last|go back(?: a)?)(?: song| track| one)", "previous track", "Back to the previous track."),
    (r"(?:mute|unmute)(?: the)?(?: sound| audio| volume| it)?", "volume mute", "Toggled mute."),
]
VOLUME = re.compile(r"(?:turn (?:it|the volume|the sound) (up|down)|volume (up|down)|"
                    r"(?:make it )?(louder|quieter|softer))", re.I)


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def _shortcuts():
    roots = [
        Path(os.environ.get("USERPROFILE", "")) / "Desktop",
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    out = {}
    for root in roots:
        if root.exists():
            for p in list(root.rglob("*.lnk")) + list(root.rglob("*.url")):
                out.setdefault(_norm(p.stem), str(p))
    return out


class Intents:
    def __init__(self):
        self.apps = _shortcuts()

    def refresh(self):
        self.apps = _shortcuts()

    # -- matching -----------------------------------------------------------------
    def find_app(self, name):
        """Best shortcut for a spoken app name, or None if unsure."""
        n = _norm(re.sub(r"\b(?:the|app|application|program)\b", "", name))
        if not n:
            return None
        if n in self.apps:
            return self.apps[n]
        if n in BUILTIN:
            return BUILTIN[n]
        # whole-word prefix match, only if it's unambiguous
        hits = [k for k in self.apps if re.match(rf"{re.escape(n)}\b", k)]
        if len(hits) == 1:
            return self.apps[hits[0]]
        close = difflib.get_close_matches(n, list(self.apps) + list(BUILTIN), n=2, cutoff=0.86)
        if len(close) == 1 or (len(close) == 2 and difflib.SequenceMatcher(None, n, close[0]).ratio()
                               - difflib.SequenceMatcher(None, n, close[1]).ratio() > 0.08):
            return self.apps.get(close[0]) or BUILTIN.get(close[0])
        return None

    # -- main entry -------------------------------------------------------------------
    def handle(self, text):
        t = text.strip().strip(".!?")
        t = FILLER_END.sub("", FILLER_START.sub("", t)).strip(" ,.!?")
        low = t.lower()
        if not low or len(low.split()) > 9 or re.search(r"\b(?:and|then|after|but)\b", low):
            return None  # several steps or too complex: let Claude do it

        for pat, key, reply in MEDIA:
            if re.fullmatch(pat, low):
                keyboard.send(key)
                return reply
        m = VOLUME.fullmatch(low)
        if m:
            up = any(g in ("up", "louder") for g in m.groups() if g)
            for _ in range(5):
                keyboard.send("volume up" if up else "volume down")
            return "Volume up." if up else "Volume down."
        if re.fullmatch(r"(?:show(?: me)? the desktop|show desktop|minimi[sz]e (?:everything|all(?: windows)?))", low):
            keyboard.send("windows+d")
            return "Showing the desktop."

        m = re.fullmatch(r"(?:search|look up|find)(?: on)? (youtube|google)(?: for)? (.+)", low) or \
            re.fullmatch(r"(?:search|look up|find) (.+?) on (youtube|google)", low)
        if m:
            site, q = (m.group(1), m.group(2)) if m.group(1) in ("youtube", "google") else (m.group(2), m.group(1))
            url = ("https://www.youtube.com/results?search_query=" if site == "youtube"
                   else "https://www.google.com/search?q=") + urllib.parse.quote_plus(q)
            webbrowser.open(url)
            return f"Searching {site.capitalize()} for {q}."
        m = re.fullmatch(r"(?:google|search(?: the web)?(?: for)?) (.+)", low)
        if m:
            webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(m.group(1)))
            return f"Searching Google for {m.group(1)}."

        m = re.fullmatch(r"(?:open|launch|start|run|load|fire up|bring up|pull up)(?: up)? (.+)", t, re.I)
        if m:
            name = m.group(1).strip()
            target = self.find_app(name)
            if target:
                os.startfile(target)
                return f"Opening {Path(target).stem if os.sep in target else name}."
            site = SITES.get(_norm(re.sub(r"\b(?:the|website|site)\b", "", name)))
            if site:
                webbrowser.open(site)
                return f"Opening {name}."
            return None

        m = re.fullmatch(r"(?:close|quit|exit|kill)(?: the)? (.+?)(?: app| window)?", low)
        if m and close_windows(m.group(1)):
            return f"Closed {m.group(1)}."

        m = re.fullmatch(r"(?:switch|go|change)(?: back)? to(?: the)? (.+?)(?: app| window)?", low)
        if m and focus_window(m.group(1)):
            return f"Switched to {m.group(1)}."

        # key presses: "press enter", "hit escape", "press control s"
        m = re.fullmatch(r"(?:press|hit|push)(?: the)? (.+?)(?: key| button)?", low)
        if m:
            combo = key_combo(m.group(1))
            if combo:
                keyboard.send(combo)
                return f"Pressed {combo}."

        # buttons by name in the window in front (idea from Opensky/Skywin, MIT)
        m = re.fullmatch(r"(?:click|press|tap|hit|select|choose|pick)(?: on)?(?: the)? (.+?)"
                         r"(?: button| link| tab| option| menu| item)?", t, re.I)
        if m:
            name = click_named(m.group(1).strip())
            if name:
                return f"Clicked {name}."
        return None


# ---- key presses ------------------------------------------------------------------
KEYS = {
    "enter": "enter", "return": "enter", "escape": "esc", "esc": "esc", "tab": "tab",
    "space": "space", "spacebar": "space", "backspace": "backspace", "delete": "delete",
    "up": "up", "down": "down", "left": "left", "right": "right", "home": "home", "end": "end",
    "page up": "page up", "page down": "page down", "print screen": "print screen",
    "control": "ctrl", "ctrl": "ctrl", "alt": "alt", "shift": "shift", "windows": "windows",
    "win": "windows", "command": "ctrl",
}


def key_combo(spoken):
    words = re.split(r"\s*(?:\+|plus|and|then)?\s+", spoken.lower().strip())
    parts, i = [], 0
    while i < len(words):
        two = " ".join(words[i:i + 2])
        if two in KEYS:
            parts.append(KEYS[two]); i += 2
        elif words[i] in KEYS:
            parts.append(KEYS[words[i]]); i += 1
        elif re.fullmatch(r"f(?:[1-9]|1[0-2])", words[i]) or re.fullmatch(r"[a-z0-9]", words[i]):
            parts.append(words[i]); i += 1
        else:
            return None
    if not parts or (len(parts) == 1 and len(parts[0]) == 1):
        return None  # "press a" is more likely a button called "A": leave it
    return "+".join(parts)


# ---- clicking a control by its name, through UI Automation ---------------------------
_CLICKABLE = {50000, 50002, 50003, 50005, 50007, 50011, 50013, 50019, 50020, 50024}
# Button, CheckBox, ComboBox, Hyperlink, ListItem, MenuItem, RadioButton, TabItem,
# Text (some apps put the click handler on a label), TreeItem


def click_named(name, dry=False):
    """Find exactly one visible control called `name` in the window in front and
    press it (unless dry=True). Returns its name, or None if it isn't there or
    it's ambiguous."""
    import uiautomation as auto
    name = name.strip(" .\"'")
    if not name or len(name) > 60:
        return None
    try:
        with auto.UIAutomationInitializerInThread():
            from uiautomation.uiautomation import _AutomationClient
            uia = _AutomationClient.instance().IUIAutomation
            fg = user32.GetForegroundWindow()
            if not fg:
                return None
            root = uia.ElementFromHandle(fg)
            cond = uia.CreatePropertyConditionEx(30005, name, 1)  # Name, ignore case
            found = root.FindAll(4, cond)  # TreeScope_Descendants
            hits = []
            for i in range(found.Length):
                el = found.GetElement(i)
                if el.CurrentIsOffscreen or not el.CurrentIsEnabled:
                    continue
                if el.CurrentControlType in _CLICKABLE:
                    hits.append(el)
            buttons = [e for e in hits if e.CurrentControlType != 50020]
            hits = buttons or hits
            if len(hits) != 1:
                return None
            ctrl = auto.Control.CreateControlFromElement(hits[0])
            if dry:
                return f"{ctrl.Name} [{ctrl.ControlTypeName}]"
            try:
                ctrl.GetInvokePattern().Invoke()
            except Exception:
                try:
                    ctrl.GetSelectionItemPattern().Select()
                except Exception:
                    ctrl.Click(simulateMove=False)
            return ctrl.Name
    except Exception as e:
        print(f"(click by name failed: {e})")
        return None


# ---- bringing a window to the front -------------------------------------------------
def _windows_matching(name):
    n = _norm(name)
    found = []
    if len(n) < 3:
        return found

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            ln = user32.GetWindowTextLengthW(hwnd)
            if ln:
                buf = ctypes.create_unicode_buffer(ln + 1)
                user32.GetWindowTextW(hwnd, buf, ln + 1)
                title = _norm(buf.value)
                if re.search(rf"\b{re.escape(n)}\b", title) and "voicebar" not in title:
                    found.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return found


def focus_window(name):
    wins = _windows_matching(name)
    if not wins:
        return False
    h = wins[0]
    if user32.IsIconic(h):
        user32.ShowWindow(h, 9)  # SW_RESTORE
    # Windows only lets the foreground app hand over focus; a harmless Alt tap allows it.
    keyboard.send("alt")
    user32.SetForegroundWindow(h)
    return True


# ---- closing windows politely (like clicking their X) -----------------------------
user32 = ctypes.windll.user32
EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def close_windows(name):
    found = _windows_matching(name)
    if not found or len(found) > 3:  # nothing, or too broad a match: let Claude decide
        return False
    for h in found:
        user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
    return True
