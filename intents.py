"""Instant commands: simple requests handled on the PC directly, without asking Claude,
in English, Spanish and Romanian (accents optional).

Covered (anything else goes to Claude):
  open / close / switch to an app or website   "open Spotify", "abre Discord", "închide Chrome"
  search YouTube or Google                      "search YouTube for lo-fi", "busca gatos en YouTube",
                                                "caută Fortnite pe YouTube"
  media keys                                    pause / play / next / previous / mute / volume
  show the desktop, press keys, click a button by its name
Returns a short reply in the language you spoke, or None.
"""
import ctypes
import difflib
import os
import re
import unicodedata
import urllib.parse
import webbrowser
from ctypes import wintypes as wt
from pathlib import Path

import keyboard


def fold(s):
    """Lower-case and remove accents, one character in -> one character out, so a
    match's position in the folded text is the same in the original."""
    out = []
    for ch in s:
        base = unicodedata.normalize("NFKD", ch)
        base = "".join(c for c in base if not unicodedata.combining(c)) or ch
        out.append(base[0].lower() if len(base[0].lower()) == 1 else ch)
    return "".join(out)


# ---- phrasings, per language (written without accents; input is folded) -------------
MUSIC_EN = r"(?: the)?(?: music| song| track| video| it| this(?: song| track)?)?"
APP_SUFFIX = r"(?: (?:on|in|pe|en|din) (?:spotify|youtube(?: music)?|the music app))?"

L = {
    "en": dict(
        filler_start=r"yo|hey|hi|hello|ok|okay|so|um|uh|uhm|yeah|please|pls|claude|now|just|"
                     r"can you|could you|would you|will you|can u|i want you to|i need you to|"
                     r"i want to|i wanna|go ahead and|let's|lets",
        filler_end=r"for me|please|pls|now|real quick|right now|thanks|thank you|thx|"
                   r"for me please|again|as well|too|also",
        multi=r"\b(?:and|then|after|but)\b",
        browser=r"(?:open|go to|launch)(?: up)?(?: (?:my|the))? (?:browser|chrome|google chrome|opera(?: gx)?|"
                r"edge|firefox|brave)(?: and| then|,)? ",
        pause=r"(?:pause|stop)" + MUSIC_EN,
        play=r"(?:play|resume|unpause|continue)" + MUSIC_EN,
        next=r"(?:(?:play |go to )?(?:the )?next(?: one| song| track| video)?|"
             r"skip(?: (?:this|the|that))?(?: one| song| track| video| ad)?)",
        prev=r"(?:(?:play |go back to )?(?:the )?(?:previous|last)(?: one| song| track| video)|go back a (?:song|track))",
        mute=r"(?:mute|unmute)(?: the)?(?: sound| audio| volume| it| music)?",
        vol_up=r"(?:turn (?:it|the volume|the sound|the music) up|turn up the (?:volume|sound|music)|"
               r"volume up|(?:make it )?louder)",
        vol_down=r"(?:turn (?:it|the volume|the sound|the music) down|turn down the (?:volume|sound|music)|"
                 r"volume down|(?:make it )?(?:quieter|softer))",
        desktop=r"(?:show(?: me)? the desktop|show desktop|go to the desktop|minimi[sz]e (?:everything|all(?: windows)?))",
        search_site=[r"(?:search|look up|find)(?: on| in)? (?P<site>youtube|google)(?: for)? (?P<q>.+)",
                     r"(?:search(?: for)?|look up|find) (?P<q>.+?) (?:on|in) (?P<site>youtube|google)",
                     r"(?:play|put on) (?P<q>.+?) on (?P<site>youtube)",
                     r"(?P<site>youtube|google) (?P<q>.+)"],
        search_web=r"(?:search(?: the web)?(?: for)?|look up) (?P<q>.+)",
        open=r"(?:open|launch|start|run|load|fire up|bring up|pull up)(?: up)?(?: the)? (?P<name>.+?)(?: app)?",
        close=r"(?:close|quit|exit|kill)(?: the)? (?P<name>.+?)(?: app| window)?",
        switch=r"(?:switch|go|change)(?: back)? to(?: the)? (?P<name>.+?)(?: app| window)?",
        press=r"(?:press|hit|push|type)(?: the)? (?P<k>.+?)(?: key| button)?",
        click=r"(?:click|press|tap|hit|select|choose|pick)(?: on)?(?: the)? (?P<name>.+?)"
              r"(?: button| link| tab| option| menu| item)?",
    ),
    "es": dict(
        filler_start=r"oye|oiga|hey|hola|eh|em|este|bueno|vale|venga|ok|okay|claude|ahora|ya|"
                     r"por favor|porfa|puedes|podrias|me puedes|me podrias|quiero que|necesito que|"
                     r"quiero|necesito|ayudame a|vamos a",
        filler_end=r"por favor|porfa|ahora|ahora mismo|gracias|para mi|ya|tambien|otra vez|de nuevo",
        multi=r"\b(?:y|luego|despues|pero|entonces)\b",
        browser=r"(?:abre|abrir|abreme|ve a|entra a|entra en)(?: el| mi)? (?:navegador|chrome|google chrome|"
                r"opera(?: gx)?|edge|firefox|brave)(?: y|,)? ",
        pause=r"(?:pausa|pausar|pon pausa|para|parar|deten|detener|stop)(?: la| el)?(?: musica| cancion| video)?",
        play=r"(?:reproduce|reproducir|reanuda|continua|sigue|dale play|play|pon(?: la)? musica)(?: la| el)?(?: musica| cancion| video)?",
        next=r"(?:(?:pon |poner |pasa a |pasar a |ve a )?(?:la )?siguiente(?: cancion| pista| video)?|pasa(?:r)?(?: la| esta)?(?: cancion)?|"
             r"salta(?:r)?(?: la| esta)?(?: cancion)?|cambia(?: de| la)? cancion|otra cancion|skip)",
        prev=r"(?:(?:pon |vuelve a )?(?:la )?(?:cancion |pista )?anterior(?: cancion| pista)?)",
        mute=r"(?:silencia(?:lo|r)?|silencio|mute|quita el sonido|activa el sonido|pon el sonido)",
        vol_up=r"(?:(?:sube|subir)(?:le)?(?: el)?(?: volumen| sonido| musica)?|subelo|mas alto|mas volumen)",
        vol_down=r"(?:(?:baja|bajar)(?:le)?(?: el)?(?: volumen| sonido| musica)?|bajalo|mas bajo|menos volumen)",
        desktop=r"(?:(?:muestra(?:me)?|ensena(?:me)?|ve a|ir a)(?: el)? escritorio|minimiza todo(?: las ventanas)?)",
        search_site=[r"busca(?:r|me)? (?P<q>.+?) en (?P<site>youtube|google)",
                     r"busca(?:r|me)? en (?P<site>youtube|google)(?: a)? (?P<q>.+)",
                     r"pon (?P<q>.+?) en (?P<site>youtube)"],
        search_web=r"(?:busca(?:r|me)?|googlea) (?P<q>.+)",
        open=r"(?:abre(?:me)?|abrir|inicia|iniciar|lanza|ejecuta|arranca|pon|entra a|entra en)(?: el| la)?(?: aplicacion| app)? (?P<name>.+)",
        close=r"(?:cierra(?:me)?|cerrar|sal de|quita)(?: el| la)?(?: aplicacion| app| ventana(?: de)?)? (?P<name>.+)",
        switch=r"(?:cambia|cambiar|ve|ir|vuelve|volver|pasa|pasar)(?: a| al)(?: la| el)?(?: ventana de)? (?P<name>.+)",
        press=r"(?:presiona|pulsa|aprieta|dale a|teclea)(?: la tecla| el boton)? (?P<k>.+)",
        click=r"(?:haz (?:clic|click) en|(?:clic|click) en|dale (?:clic|click) a|pulsa(?: en)?|selecciona|elige)"
              r"(?: el| la)?(?: boton| enlace| pestana| opcion)? (?P<name>.+)",
    ),
    "ro": dict(
        filler_start=r"hei|hey|salut|buna|deci|bine|hai|ia|auzi|ba|bai|ok|okay|claude|acum|"
                     r"te rog(?: frumos)?|poti sa|poti|ai putea sa|vreau sa|as vrea sa|as vrea|vreau|"
                     r"ma ajuti sa|fii bun si",
        filler_end=r"te rog(?: frumos)?|acum|mersi|multumesc|pentru mine|si asta|si pe asta|din nou|iar|imediat",
        multi=r"\b(?:si|apoi|dupa aceea|dupa|dar|pe urma)\b",
        browser=r"(?:deschide(?:-mi|mi)?|intra pe|intra in|du-te pe)(?: un| in)? (?:browser(?:ul)?|chrome|google chrome|"
                r"opera(?: gx)?|edge|firefox|brave)(?: si|,)? ",
        pause=r"(?:pauza|(?:pune|pui|da|de|dai) pauza|opreste|opresti|stop)(?: muzica| melodia| cantecul| piesa| videoul)?",
        play=r"(?:porneste|pornesti|reia|continua|play|(?:da|de|dai) play|reda|pune|pui)(?: muzica| melodia| piesa| videoul)?",
        next=r"(?:(?:da |de |dai |treci la |treci |pune |pui )?(?:la )?urmatoarea(?: melodie| piesa)?|(?:da |de |dai )?skip(?: la (?:melodia|piesa)(?: asta)?)?|(?:da |de |dai )?next|"
             r"sari peste(?: melodie| piesa| asta)?|schimba (?:melodia|piesa)|alta (?:melodie|piesa)|da mai departe)",
        prev=r"(?:(?:da |treci la |pune )?(?:melodia |piesa )?(?:anterioara|precedenta|de dinainte)|da inapoi(?: la melodie)?)",
        mute=r"(?:mut|(?:da|de|dai) mute|mute|opreste sunetul|porneste sunetul|da sunetul)",
        vol_up=r"(?:(?:(?:da(?:-l|l)?|de|dai) )?mai tare|(?:da|de|dai) volumul mai tare|creste volumul|cresti volumul|volumul mai tare|da volumul sus)",
        vol_down=r"(?:(?:(?:da(?:-l|l)?|de|dai) )?mai incet|(?:da|de|dai) volumul mai incet|scade volumul|scazi volumul|volumul mai incet|da volumul jos)",
        desktop=r"(?:(?:arata(?:-mi)?|du-te la|mergi la) desktop(?:ul)?|minimizeaza tot(?:ul)?|minimizeaza toate ferestrele)",
        search_site=[r"(?:cauta|cauti)(?:-mi)? (?P<q>.+?) pe (?P<site>youtube|google)",
                     r"(?:cauta|cauti)(?:-mi)? pe (?P<site>youtube|google) (?P<q>.+)",
                     r"(?:pune|pui) (?P<q>.+?) pe (?P<site>youtube)"],
        search_web=r"(?:cauta|cauti)(?:-mi)?(?: pe net| pe internet)? (?P<q>.+)",
        open=r"(?:deschide(?:-mi|mi)?|deschizi|porneste(?:-mi)?|pornesti|lanseaza|lansezi|intra pe|intra in|da drumul la)(?: aplicatia| site-ul)? (?P<name>.+)",
        close=r"(?:inchide(?:-mi|mi)?|inchizi|iesi din)(?: aplicatia| fereastra)? (?P<name>.+)",
        switch=r"(?:treci|du-te|mergi|comuta|comuti|schimba|schimbi)(?: inapoi)? (?:la|pe|in)(?: aplicatia| fereastra)? (?P<name>.+)",
        press=r"apasa(?: pe)?(?: tasta)? (?P<k>.+)",
        click=r"(?:(?:da|de|dai) (?:click|clic) pe|(?:click|clic) pe|apasa(?: pe)? butonul|selecteaza|alege)(?: butonul)? (?P<name>.+)",
    ),
}

REPLIES = {
    "pause":   {"en": "Paused.", "es": "En pausa.", "ro": "Am pus pauză."},
    "play":    {"en": "Playing.", "es": "Reproduciendo.", "ro": "Am pornit redarea."},
    "next":    {"en": "Skipped to the next track.", "es": "Siguiente canción.", "ro": "Am trecut la următoarea melodie."},
    "prev":    {"en": "Back to the previous track.", "es": "Canción anterior.", "ro": "Am revenit la melodia anterioară."},
    "mute":    {"en": "Toggled mute.", "es": "Sonido silenciado o activado.", "ro": "Am comutat sunetul."},
    "vol_up":  {"en": "Volume up.", "es": "Volumen subido.", "ro": "Am dat mai tare."},
    "vol_down": {"en": "Volume down.", "es": "Volumen bajado.", "ro": "Am dat mai încet."},
    "desktop": {"en": "Showing the desktop.", "es": "Mostrando el escritorio.", "ro": "Îți arăt desktopul."},
    "search":  {"en": "Searching {site} for {q}.", "es": "Buscando {q} en {site}.", "ro": "Caut {q} pe {site}."},
    "open":    {"en": "Opening {name}.", "es": "Abriendo {name}.", "ro": "Deschid {name}."},
    "close":   {"en": "Closed {name}.", "es": "Cerré {name}.", "ro": "Am închis {name}."},
    "switch":  {"en": "Switched to {name}.", "es": "Cambié a {name}.", "ro": "Am trecut la {name}."},
    "press":   {"en": "Pressed {k}.", "es": "Pulsé {k}.", "ro": "Am apăsat {k}."},
    "click":   {"en": "Clicked {name}.", "es": "Hice clic en {name}.", "ro": "Am dat click pe {name}."},
}
MEDIA_KEYS = {"pause": "play/pause media", "play": "play/pause media", "next": "next track",
              "prev": "previous track", "mute": "volume mute"}

SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com",
    "gmail": "https://mail.google.com", "netflix": "https://www.netflix.com",
    "twitch": "https://www.twitch.tv", "reddit": "https://www.reddit.com",
    "twitter": "https://x.com", "x": "https://x.com", "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com", "tiktok": "https://www.tiktok.com",
    "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    "github": "https://github.com", "amazon": "https://www.amazon.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "whatsapp web": "https://web.whatsapp.com", "emag": "https://www.emag.ro",
    "olx": "https://www.olx.ro",
}
BUILTIN = {  # Windows apps that have no Start-menu shortcut file
    "notepad": "notepad.exe", "bloc de notas": "notepad.exe", "calculator": "calc.exe",
    "calculadora": "calc.exe", "calculatorul": "calc.exe", "paint": "mspaint.exe",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "explorador de archivos": "explorer.exe", "task manager": "taskmgr.exe",
    "administrador de tareas": "taskmgr.exe", "settings": "ms-settings:", "configuracion": "ms-settings:",
    "ajustes": "ms-settings:", "setari": "ms-settings:", "setarile": "ms-settings:",
    "cmd": "cmd.exe", "command prompt": "cmd.exe", "terminal": "wt.exe", "terminalul": "wt.exe",
    "powershell": "powershell.exe", "snipping tool": "ms-screenclip:", "camera": "microsoft.windows.camera:",
}
ARTICLES = r"\b(?:the|app|application|program|el|la|los|las|aplicacion|programa|aplicatia|programul)\b"


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", fold(s)).strip()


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


def _strip(text, lang):
    """Drop greetings and politeness at the start and end ("yo can you ... for me")."""
    spec = L[lang]
    text = re.sub(r"[¿¡]", "", text).strip().strip(".!?, ")
    start = re.compile(rf"^(?:(?:{spec['filler_start']})\b[\s,!.]*)+")
    end = re.compile(rf"(?:[\s,]+(?:{spec['filler_end']}))+$")
    low = fold(text)
    m = start.match(low)
    i = m.end() if m else 0
    m = end.search(low, i)
    j = m.start() if m else len(low)
    return text[i:j].strip(" ,.!?¿¡")


class Intents:
    def __init__(self):
        self.apps = _shortcuts()

    def refresh(self):
        self.apps = _shortcuts()

    # -- matching -----------------------------------------------------------------
    def find_app(self, name):
        """Best shortcut for a spoken app name, or None if unsure."""
        n = _norm(re.sub(ARTICLES, "", fold(name)))
        n = re.sub(r"\s+", " ", n).strip()
        if not n:
            return None
        if n in self.apps:
            return self.apps[n]
        if n in BUILTIN:
            return BUILTIN[n]
        hits = [k for k in self.apps if re.match(rf"{re.escape(n)}\b", k)]
        if len(hits) == 1:
            return self.apps[hits[0]]
        close = difflib.get_close_matches(n, list(self.apps) + list(BUILTIN), n=2, cutoff=0.86)
        if len(close) == 1 or (len(close) == 2 and difflib.SequenceMatcher(None, n, close[0]).ratio()
                               - difflib.SequenceMatcher(None, n, close[1]).ratio() > 0.08):
            return self.apps.get(close[0]) or BUILTIN.get(close[0])
        return None

    def _open(self, name):
        """Open an app or website by its spoken name. Returns the name shown, or None."""
        target = self.find_app(name)
        if target:
            os.startfile(target)
            return Path(target).stem if os.sep in target else name
        site = SITES.get(_norm(re.sub(r"\b(?:website|site|site-ul|sitio|pagina)\b", "", fold(name))))
        if site:
            webbrowser.open(site)
            return name
        return None

    # -- main entry -------------------------------------------------------------------
    def handle(self, text, lang="en"):
        """Try the spoken language's phrasings first, then the others (people mix:
        "dă skip", "pon play"). The reply is in the spoken language."""
        lang = lang if lang in L else "en"
        for try_lang in [lang] + [x for x in L if x != lang]:
            reply = self._handle(text, try_lang, lang)
            if reply:
                return reply
        return None

    def _handle(self, text, ln, reply_lang):
        say = lambda key, **kw: REPLIES[key][reply_lang].format(**kw)
        spec = L[ln]
        t = _strip(text, ln)
        low = fold(t)
        # "open my browser and search YouTube for X" is just a search
        m = re.match(spec["browser"], low)
        if m and m.end() < len(low):
            t, low = t[m.end():].strip(), low[m.end():].strip()
            t = _strip(t, ln)
            low = fold(t)
        if not low or len(low.split()) > 9 or re.search(spec["multi"], low):
            return None  # several steps or too complex: let Claude do it
        site_first = None
        m = re.match(r"(spotify|youtube(?: music)?)[,.!:]? ", low)   # "Spotify, pause"
        if m:
            site_first = m.group(1)
            t, low = t[m.end():].strip(), low[m.end():].strip()

        bare = re.sub(APP_SUFFIX + "$", "", low)  # "skip the song on Spotify"
        for key in ("pause", "play", "next", "prev", "mute"):
            if re.fullmatch(spec[key], bare):
                keyboard.send(MEDIA_KEYS[key])
                return say(key)
        for key in ("vol_up", "vol_down"):
            if re.fullmatch(spec[key], bare):
                for _ in range(5):
                    keyboard.send("volume up" if key == "vol_up" else "volume down")
                return say(key)
        if re.fullmatch(spec["desktop"], low):
            keyboard.send("windows+d")
            return say("desktop")

        for pat in spec["search_site"]:
            m = re.fullmatch(pat, low)
            if m:
                site = m.group("site")
                q = t[m.start("q"):m.end("q")].strip(" .,\"'")
                url = ("https://www.youtube.com/results?search_query=" if site == "youtube"
                       else "https://www.google.com/search?q=") + urllib.parse.quote_plus(q)
                webbrowser.open(url)
                return say("search", site="YouTube" if site == "youtube" else "Google", q=q)

        m = re.fullmatch(spec["close"], low)
        if m:
            name = t[m.start("name"):m.end("name")]
            if close_windows(name):
                return say("close", name=name)
            return None
        m = re.fullmatch(spec["switch"], low)
        if m:
            name = t[m.start("name"):m.end("name")]
            if focus_window(name):
                return say("switch", name=name)
            shown = self._open(name)        # not open yet: open it
            return say("open", name=shown) if shown else None
        m = re.fullmatch(spec["open"], low)
        if m:
            name = t[m.start("name"):m.end("name")].strip(" .")
            shown = self._open(name)
            if shown:
                return say("open", name=shown)
            if focus_window(name):
                return say("switch", name=name)
            return None
        m = re.fullmatch(spec["search_web"], low)
        if m:
            q = t[m.start("q"):m.end("q")].strip(" .,\"'")
            if site_first == "youtube":        # "YouTube, search X"
                webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q))
                return say("search", site="YouTube", q=q)
            webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(q))
            return say("search", site="Google", q=q)

        m = re.fullmatch(spec["press"], low)
        if m:
            combo = key_combo(m.group("k"))
            if combo:
                keyboard.send(combo)
                return say("press", k=combo)
        # buttons by name in the window in front (idea from Opensky/Skywin, MIT)
        m = re.fullmatch(spec["click"], low)
        if m:
            name = click_named(t[m.start("name"):m.end("name")].strip())
            if name:
                return say("click", name=name)
        return None


# ---- what's on screen (sent to Claude so it can skip a Snapshot) ---------------------
def screen_context(limit=12):
    """'[Screen: in front: "..."; also open: "...", ...]' for the visible app windows."""
    fg = user32.GetForegroundWindow()
    titles, front = [], None

    def cb(hwnd, _):
        nonlocal front
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # skip owned popups
            return True
        if user32.GetWindowLongW(hwnd, -20) & 0x80:                         # WS_EX_TOOLWINDOW
            return True
        cloaked = ctypes.c_int(0)                    # hidden system windows (e.g. "Windows Input Experience")
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if cloaked.value:
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if not n:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.strip()
        if not title or title in ("Program Manager", "VoiceBar") or "voicebar" in title.lower():
            return True
        title = title if len(title) <= 70 else title[:67] + "..."
        if hwnd == fg:
            front = title
        elif title not in titles:
            titles.append(title)
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    parts = [f'in front: "{front}"' if front else "nothing in front (desktop)"]
    if titles:
        parts.append("also open: " + ", ".join(f'"{x}"' for x in titles[:limit]))
    return "[Screen: " + "; ".join(parts) + "]"


# ---- key presses ------------------------------------------------------------------
KEYS = {
    "enter": "enter", "return": "enter", "intro": "enter", "escape": "esc", "esc": "esc",
    "tab": "tab", "tabulador": "tab", "space": "space", "spacebar": "space", "espacio": "space",
    "spatiu": "space", "backspace": "backspace", "borrar": "backspace", "sterge": "backspace",
    "delete": "delete", "suprimir": "delete", "up": "up", "arriba": "up", "sus": "up",
    "down": "down", "abajo": "down", "jos": "down", "left": "left", "izquierda": "left",
    "stanga": "left", "right": "right", "derecha": "right", "dreapta": "right",
    "home": "home", "end": "end", "page up": "page up", "page down": "page down",
    "print screen": "print screen", "control": "ctrl", "ctrl": "ctrl", "alt": "alt",
    "shift": "shift", "mayusculas": "shift", "windows": "windows", "win": "windows",
    "command": "ctrl",
}


def key_combo(spoken):
    words = re.split(r"\s*(?:\+|plus|and|then|mas|y|si)?\s+", fold(spoken).strip())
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
