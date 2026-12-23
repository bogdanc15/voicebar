"""More instant commands: window layouts, YouTube videos, folders and files by name, and
sentences with several commands ("open Discord and play some Drake").

A sentence with several parts is only done here when EVERY part is a command VoiceBar knows
by heart; it's checked first (dry) and nothing happens until all of it is clear. Otherwise the
whole sentence goes to Claude.
"""
import os
import re
import threading
import time

import desktop
import intents as I

# ---- phrasings (accents folded, hyphens as spaces: see intents.py) ------------------------------
_N = r"(?P<name>.+?)"
WINDOW = {
    "en": [(rf"(?:put|move|snap|place|dock|send|throw|get|drag|set)(?: the| my)? {_N}(?: window)?(?: over)?(?: (?:on|to|at|in))?"
            r"(?: the| my)? (?P<how>left|right|top|bottom)(?: hand)?(?: side| half| corner)?(?: of (?:the|my) (?:screen|monitor))?", None),
           (rf"(?:put|move|send|throw|get|drag)(?: the| my)? {_N}(?: window)?(?: over)? (?:on|to)(?: the| my)? (?:other|second|2nd|next) (?:monitor|screen|display)", "other_monitor"),
           (rf"(?:maximi[sz]e)(?: the| my)? {_N}(?: window)?", "maximize"),
           (rf"(?:make|put)(?: the| my)? {_N}(?: window)? (?:in |on )?(?:full ?screen|full size|maximi[sz]ed)", "maximize"),
           (rf"(?:minimi[sz]e)(?: the| my)? {_N}(?: window)?", "minimize")],
    "es": [(rf"(?:pon(?:me)?|pone(?:me)?|mueve(?:me)?|coloca|manda|lleva|pasa|deja)(?: el| la| mi)? {_N} (?:(?:a|en|hacia) la (?:parte )?(?:de )?)?"
            r"(?:la )?(?P<how>izquierda|derecha|arriba|abajo)(?: de la pantalla)?", None),
           (rf"(?:pon(?:me)?|pone|mueve|manda|lleva|pasa)(?: el| la| mi)? {_N} (?:a|en)l? (?:la )?(?:otro|otra|segundo|segunda) (?:monitor|pantalla)", "other_monitor"),
           (rf"(?:maximiza(?:me|r)?)(?: el| la| mi)? {_N}", "maximize"),
           (rf"(?:pon(?:me)?|pone)(?: el| la| mi)? {_N} en (?:pantalla completa|grande)", "maximize"),
           (rf"(?:minimiza(?:me|r)?)(?: el| la| mi)? {_N}", "minimize")],
    "ro": [(rf"(?:pune|pui|muta|trimite|du|baga|lasa)(?: ?(?:mi|l|o))? {_N} (?:(?:in|la|pe|din|spre) (?:partea (?:din |de )?)?)?"
            r"(?P<how>stanga|dreapta|sus|jos)(?: (?:pe |a )?ecran(?:ul|ului)?)?", None),
           (rf"(?:pune|pui|muta|trimite|du|baga)(?: ?(?:mi|l|o))? {_N} pe (?:celalalt|al doilea|alt) (?:monitor|ecran)", "other_monitor"),
           (rf"(?:maximizeaza|maximizezi|mareste)(?: ?mi)? {_N}", "maximize"),
           (rf"(?:pune|pui|fa)(?: ?(?:mi|l|o))? {_N} (?:pe (?:tot ecranul|ecran complet|full ?screen)|full ?screen|mare)", "maximize"),
           (rf"(?:minimizeaza|minimizezi|micsoreaza)(?: ?mi)? {_N}", "minimize")],
    "fr": [(rf"(?:mets|met|mettre|place|deplace|bouge|envoie|passe)(?: moi)?(?: le| la)? {_N} (?:(?:a|sur|vers)(?: la)? |en )(?P<how>gauche|droite|haut|bas)"
            r"(?: de l'ecran)?", None),
           (rf"(?:mets|met|mettre|deplace|envoie|passe)(?: moi)?(?: le| la)? {_N} sur (?:l'autre|le deuxieme|le second) (?:ecran|moniteur)", "other_monitor"),
           (rf"(?:maximise|agrandis|agrandir)(?: moi)?(?: le| la)? {_N}", "maximize"),
           (rf"(?:mets|met|mettre)(?: moi)?(?: le| la)? {_N} en (?:plein ecran|grand)", "maximize"),
           (rf"(?:minimise|minimiser|reduis|reduire)(?: moi)?(?: le| la)? {_N}", "minimize")],
}
WINDOW = {ln: [(re.compile(p), how) for p, how in v] for ln, v in WINDOW.items()}
SIDES = {"left": "left", "right": "right", "top": "top", "bottom": "bottom", "izquierda": "left", "derecha": "right",
         "arriba": "top", "abajo": "bottom", "stanga": "left", "dreapta": "right", "sus": "top", "jos": "bottom",
         "gauche": "left", "droite": "right", "haut": "top", "bas": "bottom"}
SIDE_BY_SIDE = {
    "en": r"(?:put |show |place |open |snap )?(?:me )?(?P<a>.+?) (?:and|with) (?P<b>.+?) (?:side by side|next to each other|in split ?screen)",
    "es": r"(?:pon(?:me)? |pone |abre |coloca )?(?P<a>.+?) (?:y|con) (?P<b>.+?) (?:lado a lado|uno al lado del otro|en pantalla dividida)",
    "ro": r"(?:pune(?: ?mi)? |deschide(?: ?mi)? )?(?P<a>.+?) (?:si|cu) (?P<b>.+?) (?:una langa alta|unul langa altul|alaturi|pe jumatate de ecran)",
    "fr": r"(?:mets(?: moi)? |ouvre(?: moi)? |place )?(?P<a>.+?) (?:et|avec) (?P<b>.+?) (?:cote a cote|l'un a cote de l'autre|en ecran partage)",
}
SIDE_BY_SIDE = {ln: re.compile(p) for ln, p in SIDE_BY_SIDE.items()}
THIS = {"it", "this", "that", "this one", "window", "this window", "the window", "that window", "current window", "the current window",
        "esto", "esta", "esta ventana", "ventana", "la ventana", "lo", "la",
        "asta", "aceasta", "fereastra", "fereastra asta", "o", "l", "ca", "cela", "cette fenetre", "fenetre", "la fenetre"}
WHERE = {
    "en": dict(left="on the left", right="on the right", top="at the top", bottom="at the bottom", maximize="maximized",
               minimize="minimized", other_monitor="on the other screen", this="This window"),
    "es": dict(left="a la izquierda", right="a la derecha", top="arriba", bottom="abajo", maximize="en grande",
               minimize="minimizado", other_monitor="en la otra pantalla", this="Esta ventana"),
    "ro": dict(left="în stânga", right="în dreapta", top="sus", bottom="jos", maximize="pe tot ecranul",
               minimize="minimizat", other_monitor="pe celălalt monitor", this="Fereastra asta"),
    "fr": dict(left="à gauche", right="à droite", top="en haut", bottom="en bas", maximize="en grand",
               minimize="réduit", other_monitor="sur l'autre écran", this="Cette fenêtre"),
}

VIDEO = {   # first the ones with the word "video", then "... on YouTube"
    "en": (r"(?:play|put on|show|watch|start)(?: me)?(?: an?| some| the)?(?: good| funny)?(?: youtube)? (?:videos?|clips?) (?:of|about|with|from|by) (?P<q>.+)",
           r"(?:play|put on|watch|start)(?: me)? (?P<q>.+?) (?:on|from|in) youtube"),
    "es": (r"(?:pon(?:me)?|pone(?:me)?|reproduce|muestra(?:me)?|ver)(?: un| unos| el| los)? videos? (?:de|sobre|con) (?P<q>.+)",
           r"(?:pon(?:me)?|pone(?:me)?|reproduce|ver) (?P<q>.+?) en youtube"),
    "ro": (r"(?:pune|pui|baga|arata|reda)(?: ?(?:mi|ne))?(?: un| niste)? (?:videoclip(?:uri)?|video(?:uri)?|clip(?:uri)?|filmulet(?:e)?) (?:cu|despre|de la|de) (?P<q>.+)",
           r"(?:pune|pui|baga|reda)(?: ?(?:mi|ne))? (?P<q>.+?) pe youtube(?: ?ul)?"),
    "fr": (r"(?:mets|met|mettre|lance|joue|montre|regarder)(?: moi)?(?: une| des| la| les)? videos? (?:de|du|des|sur|avec) (?P<q>.+)",
           r"(?:mets|met|mettre|lance|joue|regarder)(?: moi)? (?P<q>.+?) sur youtube"),
}
VIDEO = {ln: [re.compile(p) for p in v] for ln, v in VIDEO.items()}
_NOT_VIDEO = re.compile(r"\b(?:it|this|that|next|previous|last|liked|watch later|playlist|subscriptions?|history|esto|eso|siguiente|anterior|ultimo|gustan"
                        r"|asta|aia|urmatorul|anteriorul|ultimul|apreciate|ca|cela|suivante?|precedente?|derniere?|aimees)\b"
                        r"|^(?:the |a |el |un |la |une )?(?:video|clip|videoclip(?:ul)?|videoul|clipul)$")

_OPEN = {"en": r"(?:open|open up|show|pull up|bring up)(?: me)?", "es": r"(?:abre(?:me)?|abri(?:me)?|abrir|muestra(?:me)?)",
         "ro": r"(?:deschide(?: ?mi)?|deschizi|arata(?: ?mi)?)", "fr": r"(?:ouvre(?: moi)?|ouvrir|montre(?: moi)?)"}
_MY = r"(?: (?:the|my|el|la|los|las|mi|mis|le|les|mon|ma|mes))?"
FOLDERS = {"downloads?|descargas|descarcari(?:le)?|telechargements": "{374DE290-123F-4565-9164-39C4925E467B}",
           "documents|documentos|documente(?:le)?|mes documents": "Personal",
           "pictures|photos|images|imagenes|fotos|poze(?:le)?|imagini(?:le)?": "My Pictures",
           "videos|videoclipuri(?:le)?|videouri(?:le)?": "My Video", "music|musica|muzica|musique": "My Music",
           "desktop|escritorio|bureau": "Desktop"}
_FOLDER = r"(?:folder(?: ?ul)?|directory|carpeta|dosar(?:ul)?|dossier)"
_BARE_FOLDERS = ("{374DE290-123F-4565-9164-39C4925E467B}", "Personal")      # "open my downloads": no app has that name
_KIND = {"folder": _FOLDER, "pdf": r"pdf(?: ?ul)?", "photo": r"(?:photo|picture|image|foto|imagen|poza|imaginea)",
         "document": r"(?:document(?: ?ul)?|doc|documento|spreadsheet|presentation|hoja|presentacion|presentation)",
         "file": r"(?:file|archivo|fichero|fisier(?: ?ul)?|fichier)"}
_CALLED = r"(?: (?:called|named|with the name|llamad[oa]|que se llama|de nombre|numit|cu numele|care se numeste|nomme|appele|qui s'appelle|meu|mea))?"
_FILE = {ln: [(kind, re.compile(rf"{v}{_MY} {w}{_CALLED} (?P<q>.+)")) for kind, w in _KIND.items()]
             + ([(kind, re.compile(rf"{v}{_MY} (?P<q>.+?) {w}")) for kind, w in _KIND.items()] if ln == "en" else [])
         for ln, v in _OPEN.items()}
_FOLDER_RX = {ln: [(re.compile(rf"{v}{_MY} (?:{names})(?P<f> {_FOLDER})?|{v}{_MY} {_FOLDER}(?: (?:de|cu|des|mis|mes))? (?:{names})"), key)
                   for names, key in FOLDERS.items()] for ln, v in _OPEN.items()}
_NO_FILE = re.compile(r"\b(?:last|latest|newest|new|recent|first|old|this|that|it|i|you|from|ultim\w*|nuev\w*|nou\w*|recient\w*|este|esta|ese|asta|aia|primul"
                      r"|dernier\w*|nouveau|nouvelle|premier\w*|ce|cette|an?|un|una|une|o)\b")
_TYPES = {"pdf": (".pdf",), "photo": (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic"),
          "document": (".pdf", ".docx", ".doc", ".txt", ".odt", ".rtf", ".md", ".xlsx", ".xls", ".csv", ".pptx", ".ppt")}


# ---- file names, read in the background so that looking one up takes no time ---------------------
class FileNames:
    """Names of the user's files and folders. Only used for clear, single matches; anything
    else (or a file newer than this list) is left to Claude, which searches properly."""
    MAX_AGE = 300

    def __init__(self):
        self.items, self.at, self.busy = [], 0.0, threading.Lock()

    def refresh(self, wait=False):
        def work():
            if not self.busy.acquire(blocking=False):
                return
            try:
                items, home = [], os.path.expanduser("~")
                roots = [os.path.join(b, f) for b in dict.fromkeys((home, os.environ.get("OneDrive") or home))
                         for f in ("Desktop", "Downloads", "Documents", "Pictures", "Videos", "Music")]
                for root in roots:
                    for folder, dirs, files in os.walk(root):
                        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "site-packages", "AppData")]
                        items += [(set(re.findall(r"[a-z0-9]+", I.fold(n))), os.path.join(folder, n), is_dir)
                                  for names, is_dir in ((files, False), (dirs, True)) for n in names]
                        if len(items) > 100000:
                            break
                        time.sleep(0)
                self.items, self.at = items, time.time()
            finally:
                self.busy.release()
        if wait:
            work()
        elif time.time() - self.at > self.MAX_AGE:
            threading.Thread(target=work, daemon=True).start()

    def one(self, query, kind):
        """The only file that fits, or None."""
        words = set(re.findall(r"[a-z0-9]+", I.fold(query)))
        if not words or (len(words) == 1 and len(next(iter(words))) < 2):
            return None
        hits = [(w, p) for w, p, is_dir in self.items if words <= w and is_dir == (kind == "folder")
                and (kind not in _TYPES or p.lower().endswith(_TYPES[kind]))]
        exact = [p for w, p in hits if I._norm(os.path.splitext(os.path.basename(p))[0]).replace(" ", "") == I._norm(query).replace(" ", "")]
        best = exact if len(exact) == 1 else [p for _, p in hits]
        self.refresh()
        return best[0] if len(best) == 1 and not best[0].lower().endswith(desktop.NO_RUN) and os.path.exists(best[0]) else None


files = FileNames()


def known_folder(key):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            p = os.path.expandvars(winreg.QueryValueEx(k, key)[0])
        return p if os.path.isdir(p) else None
    except OSError:
        return None


# ---- one command ------------------------------------------------------------------------------------
def _window(it, name, how, last):
    """(name shown, window handle or None, name to open) if this window can be moved, else None."""
    if how == "other_monitor" and len(desktop._monitors()) < 2:
        return None                                   # let Claude explain
    n = I._norm(name)
    if n in THIS:
        if last:
            name = last
        else:
            h = I.user32.GetForegroundWindow()
            if not h or I.process_name(h) in ("explorer", "") and not I.window_title(h) or "voicebar" in I.window_title(h).lower():
                return None
            return None, h, None
    if I._vague(name):
        return None
    for v in I._variants(name):
        wins = I._windows_matching(v)
        if wins:
            return v, wins[0], None
    if how == "minimize":
        return None
    for v in I._variants(name):
        if it.find_app(v):
            return v, None, v
    return None


def _arrange(it, found, how):
    name, h, to_open = found
    if to_open:
        os_target = it.find_app(to_open)
        I.os.startfile(os_target)
        h = desktop._until(lambda: next(iter(I._windows_matching(to_open)), None), 10, 0.15)
        if not h:
            return False
        time.sleep(0.4)                        # many apps set their own size right after they appear
    elif name and how != "minimize":
        I.focus_window(name)                   # it may be behind other windows
    return bool(desktop.arrange(h, how))


def single(it, t, low, bare, ln, dry=False, last=None):
    """A window, video, folder or file command: (key, what) when dry, else the values for its
    reply. None if it's something else, or not clear enough."""
    for rx, how in WINDOW[ln]:
        m = rx.fullmatch(low)
        if m:
            side = how or SIDES[m["how"]]
            found = _window(it, t[m.start("name"):m.end("name")], side, last)
            if found:
                if not dry and not _arrange(it, found, side):
                    return None
                return ("window", found[0] or last or "") if dry else ("window", {"name": found[0], "how": side})
    for k, rx in enumerate(VIDEO[ln]):
        s = bare if k == 0 else low
        m = rx.fullmatch(s)
        if m:
            q = t[m.start("q"):m.end("q")].strip(" .,\"'")
            if I.NO_QUERY.fullmatch(m["q"]) or I.PERSONAL.search(m["q"]) or _NOT_VIDEO.search(m["q"]):
                return None
            if dry:
                return "video", q
            return ("video" if I.play_video(q) else "search"), {"q": q, "site": "YouTube"}
    for rx, key in _FOLDER_RX[ln]:
        m = rx.fullmatch(low)
        if m and (m["f"] or I.re.search(_FOLDER, low) or key in _BARE_FOLDERS):
            path = known_folder(key)
            if path:
                if not dry:
                    I.os.startfile(path)
                return ("folder", path) if dry else ("open", {"name": os.path.basename(path)})
    for kind, rx in _FILE[ln]:
        m = rx.fullmatch(low)
        if m and not _NO_FILE.search(m["q"]) and not it.find_app(m["q"]):
            path = files.one(m["q"], kind)
            if path:
                if not dry:
                    I.os.startfile(path)
                return ("file", path) if dry else ("open", {"name": os.path.basename(path)})
    return None


# ---- several commands in one sentence -----------------------------------------------------------
_AND = {"en": "and then|and also|and|then", "es": "y luego|y despues|y tambien|y|e|luego|despues",
        "ro": "si apoi|si dupa aceea|si dupa aia|si|apoi|dupa aceea|dupa aia", "fr": "et puis|et ensuite|et apres|et|puis|ensuite"}
_AND = {ln: re.compile(rf"\s*(?:[,;]|\.(?=\s|$))+\s*(?:(?:{v})\s+)?|\s+(?:{v})\s+") for ln, v in _AND.items()}
_ON = {"en": " on ", "es": " en ", "ro": " pe ", "fr": " sur "}
FREE = ("music", "search", "video")            # end in words that could be anything


def several(it, text, ln):
    """The steps of a sentence with 2-4 commands, [(key, what, how to do it)], or None."""
    raw = text.replace("’", "'")
    c, low_all = I._C[ln], I.fold(I._strip(raw, ln))
    m = SIDE_BY_SIDE[ln].fullmatch(low_all)
    if m:
        out, src = [], I._strip(raw, ln)
        for g, side in (("a", "left"), ("b", "right")):
            found = _window(it, src[m.start(g):m.end(g)], side, None)
            if not found or not found[0]:
                return None
            out.append(("window", found[0], lambda f=found, s=side: _arrange(it, f, s) and ("window", {"name": f[0], "how": s})))
        return out
    if c["browser"].match(low_all):
        return None                                   # "open my browser and search ...": one command
    pieces, i, low = [], 0, I.fold(raw)
    for m in _AND[ln].finditer(low):
        pieces.append(raw[i:m.start()])
        i = m.end()
    pieces = [p for p in (I._strip(x, ln) for x in pieces + [raw[i:]]) if p]
    if not 2 <= len(pieces) <= 4:
        return None
    steps, last, verb = [], None, None         # verb: the words before the name, "open " / "put "
    for p in pieces:
        tries = [p]
        if steps and steps[-1][0] in FREE and (steps[-1][0] == "search" or len(p.split()) < 2):
            return None                               # "search for cats and dogs", "play Salt and Pepa"
        site = I._norm(last or "") if steps and steps[-1][0] in ("open", "switch") else ""
        if site in ("spotify", "youtube"):            # "open YouTube and play lofi beats"
            tries.insert(0, p + _ON[ln] + site)
        if verb and not c["open"].fullmatch(I.fold(p)):
            tries.append(verb + p)                     # "open Discord and Spotify", "... and Steam on the right"
        for k, s in enumerate(tries):
            what = it._handle(s, ln, ln, dry=True, last=last)
            merged = site and k == 0 and s != p
            if what and merged and what[0] not in FREE + ("play",):
                what = None
            if what and k and s == verb + p and what[0] not in ("open", "close", "switch", "window"):
                what = None
            if what:
                break
        else:
            return None
        if not what:
            return None
        key, name = what
        if key in ("next", "prev", "pause") and site in ("spotify", "youtube"):
            return None                                # that app is still starting
        if key == "press" and steps:
            return None                                # the window may not be ready for keys yet
        if merged:
            steps.pop()                                # playing or searching there opens it anyway
            if key == "play":
                key, name = "music", ""
        if key == "window" and steps and steps[-1][0] == "open" and I._norm(steps[-1][1]) == I._norm(name):
            steps.pop()                                # moving it opens it too
        if key in ("open", "close", "switch", "window"):
            low_s = I.fold(s)
            at = low_s.find(I.fold(name))
            verb = s[:at] if at > 0 else verb
            last = name
        else:
            verb = None
        if steps and steps[-1][:2] == (key, name):
            continue                                   # "skip, skip this song": said twice, meant once
        if key == "music" and not name:
            steps.append((key, name, lambda: (lambda q: q and ("music", {"q": q}))(I.play_music(""))))
        else:
            steps.append((key, name, lambda s=s, la=last: it._handle(s, ln, None, last=la)))
    return steps
