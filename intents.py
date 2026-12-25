"""Instant commands: simple requests handled on the PC directly, without asking Claude,
in English, Spanish, Romanian and French (accents, hyphens and Whisper's punctuation optional).

Covered (anything else goes to Claude):
  open / close / switch to an app or website   "open Spotify", "ábreme Discord", "deschide-mi Discordul"
  search YouTube or Google                      "search YouTube for lo-fi", "busca gatos en YouTube",
                                                "caută Fortnite pe YouTube"
  media keys                                    pause / play / next / previous / mute / volume
                                                ("dă-i skip", "pásala", "turn it up a bit")
  show the desktop, press keys, click a button by its name
  windows, videos, folders, files (combos.py)   "put Discord on the left", "play lofi beats on YouTube"
  several of these in one sentence              "open Discord and play some Drake"
Returns a short reply in the language you spoke, or None.

A wrong instant action is worse than a slower answer from Claude, so the phrasings are
matched whole (fullmatch) and anything with a question, a pronoun ("close this") or a step
that isn't in this list falls through to Claude.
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


# ---- phrasings, per language -------------------------------------------------------
# Written without accents and with spaces instead of hyphens: the input is folded and
# "deschide-mi" / "dă-i" / "Steam-ul" arrive as "deschide mi" / "da i" / "Steam ul".
APPS_MEDIA = r"(?:spotify|youtube(?: music)?|the music app|music app)(?: ?ul)?"
APP_SUFFIX = rf"(?: (?:on|in|from|pe|de pe|din|la|en|de|del|sur|dans) {APPS_MEDIA})?"   # "skip the song on Spotify"
APP_OBJ = rf"(?: {APPS_MEDIA})?"                                             # "pause Spotify"

# English
OBJ_EN = r"(?: (?:the|my|this|that))?(?: (?:music|song|track|video|tune|tunes|playback|audio|it))?"
N_EN = r"(?: (?:one|song|track|video|tune))?"
VOL_EN = r"(?:volume|sound|music|audio)"
BIT_EN = r"(?: (?:a )?(?:bit|little|little bit|tad|notch|touch|lot)| some| more| a bit more| a little more)?"
# Spanish
OBJ_ES = r"(?: (?:la|el|esta|este|esa|ese|a la|al))?(?: (?:musica|cancion|video|rola|tema|pista|reproduccion))?"
N_ES = r"(?:cancion|pista|tema|rola|video|track)"
VOL_ES = r"(?:volumen|sonido|musica|audio)"
BIT_ES = r"(?: (?:un poco|un poquito|un poquitin|tantito|un tantito|mas|bastante|a tope|al maximo))?"
SV_ES = r"(?:busca(?:me|le|r)?|buscas|busque(?:me)?|buscar(?:me)?|googlea)"
# Romanian
DA = r"(?:da|de)(?: ?(?:i|l|o))?"          # dă, dă-i, dă-l, dă-o (Whisper often writes "dă" as "de")
OBJ_RO = (r"(?: (?:la )?(?:muzica|muzicii|melodia|melodie|melodiei|piesa|piesei|cantecul|videoul|"
          r"videoclipul|redarea))?(?: (?:asta|aia))?")
N_RO = r"(?:melodia|melodie|piesa|cantecul|cantec|videoul)"
VOL_RO = r"(?:volumul|sunetul|muzica|boxele)"
LA_RO = r"(?: la (?:muzica|melodie|volum|boxe))?"
BIT_RO = r"(?: (?:putin|un pic|nitel|mult|de tot))?"
SV_RO = r"(?:cauta|cauti|gaseste|gasesti|(?:da|de)(?: ?i)? (?:un )?search)(?: ?mi)?"
SITE_RO = r"(?P<site>youtube|google)(?: ?ul)?"
# French
OBJ_FR = r"(?: (?:la|le|cette|ce|ma))?(?: (?:musique|chanson|morceau|video|piste|titre|lecture))?"
N_FR = r"(?:chanson|musique|morceau|piste|titre|video|son|track)"
VOL_FR = r"(?:(?:le|la|du) (?:volume|son|musique))"
BIT_FR = r"(?: (?:un (?:petit |tout petit )?peu|encore(?: un peu)?|beaucoup|a fond|au max(?:imum)?))?"
SV_FR = r"(?:(?:cherche|recherche|trouve)(?:r|s)?(?: moi)?)"

L = {
    "en": dict(
        filler_start=["yep", "voice bar", "voicebar", "yo", "hey", "hi", "hello", "ok", "okay", "so", "um", "uh", "uhm", "umm", "erm", "yeah",
                      "alright", "all right", "please", "pls", "claude", "now", "just", "bro", "dude",
                      "can you", "could you", "would you", "will you", "can u", "could u", "can you please",
                      "could you please", "i want you to", "i need you to", "i want to", "i wanna", "i'd like you to",
                      "go ahead and", "let's", "lets", "quickly", "real quick", "hey claude", "you can"],
        filler_end=["for me", "please", "pls", "plz", "now", "real quick", "quick", "quickly", "right now",
                    "thanks", "thank you", "thx", "for me please", "again", "as well", "too", "also", "bro",
                    "dude", "man", "mate", "buddy", "if you can", "will you", "would you", "ok", "okay",
                    "a bit", "a little", "a little bit", "a tad", "some"],
        anywhere=r"\b(?:please|pls|plz)\b",
        multi=r"\b(?:and|then|after|afterwards|but)\b",
        browser=r"(?:open|go to|launch|start|pull up|bring up)(?: up)?(?: (?:my|the|a))? (?:browser|web browser|chrome|"
                r"google chrome|opera(?: gx)?|edge|firefox|brave)(?: and(?: then)?| then)? ",
        pause=r"(?:pause|stop|freeze)" + OBJ_EN,
        play=r"(?:play|resume|unpause|continue|keep playing|start (?:the )?(?:music|song|playback))(?: playing)?" + OBJ_EN,
        next=(r"(?:(?:play |go to |skip to |jump to |go |move to |switch to )?(?:the )?next" + N_EN +
              r"|skip(?: (?:this|the|that|current|it))?" + N_EN + r"(?: (?:to )?(?:the )?next" + N_EN + r")?"
              r"|(?:play |put on )?(?:another|a different) (?:song|track|one)|change (?:the |this )?(?:song|track))"),
        prev=(r"(?:(?:play |go back to |go to |back to |skip back to )?(?:the )?(?:previous|last|prior) (?:one|song|track|video|tune)"
              r"|previous(?: song| track)?|go back (?:a|one) (?:song|track)|(?:play |replay )?the (?:song|track) before)"),
        mute=(r"(?:(?:mute|unmute|silence)(?: (?:the|my))?(?: (?:sound|audio|volume|it|music|computer|pc|speakers))?"
              r"|turn (?:off|on) the (?:sound|audio)|turn the (?:sound|audio) (?:off|on))"),
        vol_up=(rf"(?:(?:turn|crank|pump|bring|put)(?: (?:it|this|that|the {VOL_EN}))? up(?: the {VOL_EN})?"
                rf"|(?:raise|increase|boost|up)(?: the)? {VOL_EN}|{VOL_EN} up"
                rf"|(?:make it |make the {VOL_EN} |a (?:bit|little) |even |way )?louder)" + BIT_EN),
        vol_down=(rf"(?:(?:turn|bring|put)(?: (?:it|this|that|the {VOL_EN}))? down(?: the {VOL_EN})?"
                  rf"|(?:lower|decrease|reduce|drop)(?: the)? {VOL_EN}|{VOL_EN} down"
                  rf"|(?:make it |make the {VOL_EN} |a (?:bit|little) |even )?(?:quieter|softer))" + BIT_EN),
        desktop=r"(?:show(?: me)? the desktop|show desktop|go to the desktop|go to desktop|minimi[sz]e (?:everything|all(?: windows)?))",
        search_site=[r"(?:search|look up|look|find)(?: on| in)? (?P<site>youtube|google)(?: for)? (?P<q>.+)",
                     r"(?:search(?: for)?|look up|look for|find) (?P<q>.+?) (?:on|in) (?P<site>youtube|google)",
                     r"(?:play|put on|pull up|show me) (?P<q>.+?) on (?P<site>youtube)",
                     r"(?P<site>youtube|google) (?:search )?(?:for )?(?P<q>.+)"],
        search_web=r"(?:search(?: the web| the internet| online)?(?: for)?|look up|google) (?P<q>.+)",
        open=(r"(?:open|launch|start|run|load|fire up|boot up|bring up|pull up|start up|open up)(?: up)?(?: the)?"
              r" (?P<name>.+?)(?: app)?"),
        close=r"(?:close|quit|exit|kill)(?: (?:the|my))? (?P<name>.+?)(?: app| window| program)?",
        switch=r"(?:switch|go|change|jump|flip|swap)(?: back)? (?:over )?to(?: the| my)? (?P<name>.+?)(?: app| window)?",
        press=r"(?:press|hit|push|type)(?: the)? (?P<k>.+?)(?: key| button)?",
        click=r"(?:click|press|tap|hit|select|choose|pick)(?: on)?(?: the)? (?P<name>.+?)"
              r"(?: button| link| tab| option| menu| item)?",
    ),
    "es": dict(
        filler_start=["voice bar", "voicebar", "oye", "oiga", "oigan", "hey", "hola", "eh", "em", "este", "bueno", "vale", "venga", "ok",
                      "okay", "claude", "ahora", "ya", "a ver", "mira", "che", "wey", "guey", "bro", "tio",
                      "hermano", "mano", "parce", "amigo", "amiga", "por favor", "porfa", "porfavor", "porfis",
                      "puedes", "podes", "puede", "podrias", "podria", "pudieras", "me puedes", "me podes",
                      "me puede", "me podrias", "me podria", "me haces el favor de", "hazme el favor de",
                      "haz el favor de", "quiero que", "necesito que", "quiero", "necesito", "ayudame a",
                      "vamos a", "me", "andale", "orale", "tu", "vos", "usted", "se puede", "oye claude"],
        filler_end=["por favor", "porfa", "porfavor", "porfis", "por fa", "plis", "please", "ahora",
                    "ahora mismo", "ya", "gracias", "muchas gracias", "para mi", "tambien", "otra vez", "de nuevo",
                    "rapido", "rapidito", "tio", "wey", "guey", "bro", "hermano", "mano", "amigo", "parce",
                    "si puedes", "si no es molestia", "cuando puedas", "un poco", "un poquito", "un poquitin",
                    "tantito", "un tantito"],
        anywhere=r"\b(?:por favor|porfa(?:vor)?|porfis|por fa|plis)\b",
        multi=r"\b(?:y|luego|despues|pero|entonces)\b",
        browser=r"(?:abre|abri|abra|abreme|abrime|abrir|abres|ve a|entra a|entra en|vete a)(?: el| mi| un)? "
                r"(?:navegador|chrome|google chrome|opera(?: gx)?|edge|firefox|brave)(?: y(?: luego)?)? ",
        pause=(r"(?:(?:pon|ponle|ponla|ponlo|pone|ponele|ponga|pongale|pones|dale)(?: (?:la|el|a la|al))?"
               r"(?: (?:musica|cancion|video|rola|tema))? (?:en )?pausa|pausa(?:r|la|lo|le)?|pause(?:la|lo)?"
               r"|pausea(?:la|lo|r)?|para(?:la|lo|le|r)?|pare|detente|deten(?:la|lo|er)?|detene|stop)" + OBJ_ES),
        play=(r"(?:(?:dale|ponle|pon|dele|pongale|ponele)(?: (?:al|el))? play|play|reproduce(?:la|lo)?|reproducir"
              r"|reanuda(?:la|lo|r)?|reanude|continua|continuar|sigue|segui|despausa(?:la|lo|r)?"
              r"|(?:quita|saca)(?:le)? (?:la )?pausa|pon (?:algo de )?musica)" + OBJ_ES),
        next=(rf"(?:(?:pon(?:me|le)? |pone(?:me)? |pones |pasa(?:me|te)? (?:a )?|pasar a |ve a |vete a |salta(?:te)? a "
              rf"|cambia a |dale (?:a )?|vamos a |a )?(?:la |el )?siguiente(?: {N_ES})?"
              rf"|(?:pasa|pasala|pasale|pasalo|pasar|pasame|pasas|salta|saltala|saltalo|saltate|saltar|saltea"
              rf"|saltealo|skipea|skipeala|skipealo)(?: (?:la|esta|este|el|esa|ese))?(?: {N_ES})?"
              rf"|(?:cambia(?:la|lo|me)?|cambiar|cambias|quita(?:la|lo|me)?) (?:de |la |el |esta |este |esa |ese )?{N_ES}"
              rf"|cambiala|(?:pon(?:me)? |pone )?otra(?: {N_ES})?|(?:dale |pon |dale a )?(?:skip|next))"),
        prev=(rf"(?:(?:pon(?:me|le)? |pone(?:me)? |regresa(?:me)? a |regresar a |vuelve a |volve a |volver a |ve a "
              rf"|pasa a |dale a |devuelve(?:te)? a |vamos a )?(?:la |el )?(?:{N_ES} )?(?:anterior|de antes|pasada|previa)"
              rf"(?: {N_ES})?|(?:regresa|vuelve|volve|devuelve)(?: a)?(?: la| el)? {N_ES} (?:anterior|de antes|pasada)"
              rf"|(?:pon(?:me)? |vuelve a poner |repite )?la que (?:sono|estaba) antes)"),
        mute=(r"(?:silencia(?:lo|la|r|le)?|silencio|mutea(?:lo|la|r|le)?|mute|desmutea(?:lo|r)?"
              r"|quita(?:le)?(?: el)? (?:sonido|audio|volumen)|activa(?:le)? el (?:sonido|audio)"
              r"|pon(?:le)? (?:el )?(?:sonido|mute|silencio)|pon en silencio)"),
        vol_up=(rf"(?:(?:sube|subi|suba|subes|subir|subile|subele|subale|subelo|aumenta|aumentale|aumente|aumentar)"
                rf"(?: (?:un poco|un poquito))?(?: (?:el|la|al|a la|del))?(?: {VOL_ES})?"
                rf"|(?:pon(?:lo|la|le|me)? |pone(?:lo|le)? |dale |ponga(?:lo|le)? )?(?:un poco )?(?:mas (?:alto|fuerte)|mas volumen))"
                + BIT_ES),
        vol_down=(rf"(?:(?:baja|baje|bajas|bajar|bajale|bajele|bajalo|bajali|disminuye|disminuyele|reduce|reducele)"
                  rf"(?: (?:un poco|un poquito))?(?: (?:el|la|al|a la|del))?(?: {VOL_ES})?"
                  rf"|(?:pon(?:lo|la|le|me)? |pone(?:lo|le)? |dale |ponga(?:lo|le)? )?(?:un poco )?"
                  rf"(?:mas (?:bajo|bajito|suave|despacio)|menos volumen|bajito))" + BIT_ES),
        desktop=r"(?:(?:muestra(?:me)?|ensena(?:me)?|ve a|ir a|vete a|llevame a)(?: el| al)? escritorio|minimiza(?:lo)? todo(?: las ventanas)?)",
        search_site=[rf"{SV_ES} (?P<q>.+?) en (?P<site>youtube|google)",
                     rf"{SV_ES} en (?P<site>youtube|google)(?: a| por)? (?P<q>.+)",
                     r"(?:pon(?:me)?|pone(?:me)?|ponga) (?P<q>.+?) en (?P<site>youtube)",
                     r"(?:pon(?:me)?|pone(?:me)?) en (?P<site>youtube) (?P<q>.+)"],
        search_web=rf"{SV_ES}(?: en (?:internet|la web|google))? (?P<q>.+)",
        open=(r"(?:abre(?:me|lo|la)?|abri(?:me|lo)?|abra(?:me)?|abres|abris|abrir(?:me)?|inicia(?:me)?|inicie|iniciar"
              r"|lanza|ejecuta|arranca(?:me)?|arrancar|pon(?:me)?|prende(?:me)?|entra a|entra en|entrame a|metete a"
              r"|metete en)(?: el| la| mi)?(?: (?:aplicacion|app|programa|juego)(?: de)?)? (?P<name>.+)"),
        close=(r"(?:cierra(?:me|lo|la)?|cierre(?:me)?|cierras|cerra(?:me)?|cerrar(?:me)?|sal de|salte de|salir de|mata)"
               r"(?: el| la| mi)?(?: (?:aplicacion|app|programa|ventana)(?: de)?)? (?P<name>.+)"),
        switch=(r"(?:cambia(?:te|me)?|cambiar|ve|vete|ir|vuelve|volve|volver|regresa|pasa(?:me|te)?|pasar|llevame)"
                r"(?: a| al)(?: la| el| mi)?(?: (?:ventana|aplicacion|app) de)? (?P<name>.+)"),
        press=r"(?:presiona|pulsa|aprieta|dale a|dale|teclea|toca)(?: la tecla| el boton)? (?P<k>.+)",
        click=(r"(?:haz (?:clic|click) en|(?:clic|click) en|dale (?:clic|click) a|pulsa(?: en)?|selecciona|elige"
               r"|pincha en|clica en|clickea)(?: el| la)?(?: boton| enlace| pestana| opcion)? (?P<name>.+)"),
    ),
    "ro": dict(
        filler_start=["voice bar", "voicebar", "hei", "hey", "salut", "buna", "deci", "bine", "bun", "hai da", "hai de", "hai ca", "hai",
                      "ia", "auzi", "ba", "bai", "ma", "frate", "boss", "sefu", "bro", "pai", "uite", "ok", "okay",
                      "asa", "claude", "acum", "te rog", "te rog frumos", "poti sa", "poti", "poti te rog sa",
                      "ai putea sa", "ai putea", "vrei sa", "vreau sa", "as vrea sa", "as vrea", "vreau",
                      "ma ajuti sa", "ma ajuti", "fii bun si", "imi poti", "imi", "mi", "hei claude"],
        filler_end=["te rog", "te rog frumos", "va rog", "acum", "mersi", "multumesc", "pentru mine", "si asta",
                    "si pe asta", "din nou", "iar", "imediat", "frate", "boss", "sefu", "bro", "ma", "ba", "bai",
                    "putin", "un pic", "nitel", "repede", "rapid", "daca poti", "daca se poate", "odata", "o data"],
        anywhere=r"\b(?:(?:te )?rog frumos|te rog|va rog(?: frumos)?|si mie|si pentru mine)\b",
        multi=r"\b(?:si|apoi|dupa aceea|dupa|dar|pe urma)\b",
        browser=(r"(?:deschide(?: ?mi)?|deschizi|porneste(?: ?mi)?|intra pe|intra in|du te pe|du te in|mergi pe)"
                 r"(?: un| in)? (?:browser(?: ?ul)?|chrome(?: ?ul)?|google chrome|opera(?: gx)?|edge(?: ?ul)?"
                 r"|firefox(?: ?ul)?|brave(?: ?ul)?)(?: si)? "),
        pause=(rf"(?:(?:(?:pune|pui|baga)(?: ?(?:i|o|mi))?|{DA})(?: (?:pe|in|la))? pauza|fa pauza|pauza"
               rf"|opreste(?: ?(?:o|l|mi))?|opresti|stop|{DA} stop)" + OBJ_RO),
        play=(rf"(?:(?:{DA}|pune(?: ?i)?|baga(?: ?i)?) play|play|porneste(?: ?o)?|pornesti|reia|reiei|continua|reda"
              rf"|pune(?: ?o)?|pui|{DA} drumul(?: la)? (?:muzica|muzicii|melodie|melodiei|piesa|piesei))" + OBJ_RO),
        next=(rf"(?:(?:{DA} |pune(?: ?mi)? |pui |treci(?: la)? |sari la |du te la |mergi la |da mi )?(?:la )?"
              rf"(?:urmatoarea|urmatorul)(?: (?:melodie|piesa|cantec|video))?"
              rf"|(?:melodia|piesa) urmatoare|cantecul urmator"
              rf"|(?:(?:{DA}|pune|baga|fa)(?: ?i)? )?(?:skip|next|schip|scip)(?: (?:la|pe) {N_RO}(?: (?:asta|aia|curenta))?)?"
              rf"|sari peste(?: {N_RO})?(?: (?:asta|aia))?"
              rf"|(?:schimba|schimbi)(?: ?(?:mi|o))? {N_RO}(?: (?:asta|aia))?|(?:schimba|schimbi) ?o"
              rf"|(?:schimba|schimbi)(?: ?mi)? spotify(?: ?ul)?"     # "poți să-mi schimbi Spotify" = change the song
              rf"|(?:pune(?: ?mi)? |{DA}(?: ?mi)? |baga(?: ?mi)? )?(?:alta|alt|o alta) (?:melodie|piesa|cantec)"
              rf"|{DA} (?:mai )?departe|treci mai departe|{DA} inainte)"),
        prev=(rf"(?:(?:{DA} |pune(?: ?mi)? |treci(?: inapoi)? la |inapoi la |intoarce te la |revino la "
              rf"|{DA} inapoi la |du te la |mergi la )?(?:(?:melodia|piesa|cantecul) )?"
              rf"(?:anterioara|precedenta|de dinainte|de inainte|dinainte|trecuta|de mai inainte|din urma)"
              rf"|{DA} (?:inapoi|back|previous)(?: la {N_RO}(?: (?:anterioara|precedenta|de dinainte))?)?|previous)"),
        mute=(rf"(?:(?:(?:{DA}|pune|baga)(?: ?i)? )?(?:mute|pe mut|unmute)|mut|taie(?: ?i)? sunetul"
              rf"|opreste(?: ?i)? sunetul|porneste sunetul|{DA} sunetul(?: inapoi)?|fa liniste)"),
        vol_up=(rf"(?:(?:(?:{DA}|fa|pune)(?: ?(?:i|l|o))? )?(?:putin |un pic )?mai tare"
                rf"|(?:{DA}|fa|pune)(?: ?i)? {VOL_RO} (?:mai )?(?:tare|sus)"
                rf"|(?:creste|cresti|mareste|maresti|ridica|ridici|urca|urci)(?: {VOL_RO}| ?l| ?o)"
                rf"|{VOL_RO} (?:mai )?(?:tare|sus)|{DA} tare|mai tare {VOL_RO})" + LA_RO + BIT_RO),
        vol_down=(rf"(?:(?:(?:{DA}|fa|pune)(?: ?(?:i|l|o))? )?(?:putin |un pic )?mai (?:incet|jos)"
                  rf"|(?:{DA}|fa|pune)(?: ?i)? {VOL_RO} (?:mai )?(?:incet|jos)"
                  rf"|(?:scade|scazi|micsoreaza|micsorezi|coboara|cobori|reduce|reduci)(?: {VOL_RO}| ?l| ?o)"
                  rf"|{VOL_RO} (?:mai )?(?:incet|jos)|{DA} incet|mai incet {VOL_RO})" + LA_RO + BIT_RO),
        desktop=(r"(?:(?:arata(?: ?mi)?|du te la|du ma la|mergi la|treci la|du te pe) desktop(?: ?ul)?"
                 r"|minimizeaza(?: ?le)? (?:tot(?:ul)?|toate(?: ferestrele)?))"),
        search_site=[rf"{SV_RO} (?P<q>.+?) pe {SITE_RO}",
                     rf"{SV_RO} pe {SITE_RO}(?: dupa)? (?P<q>.+)",
                     r"(?:pune|pui|baga)(?: ?mi)? (?P<q>.+?) pe (?P<site>youtube)(?: ?ul)?",
                     r"(?:pune|pui|baga)(?: ?mi)? pe (?P<site>youtube)(?: ?ul)? (?P<q>.+)"],
        search_web=rf"{SV_RO}(?: pe (?:net|internet|google))? (?P<q>.+)",
        open=(rf"(?:deschide(?: ?(?:mi|l|o))?|deschizi|deschid|porneste(?: ?mi)?|pornesti|lanseaza|lansezi|intra pe"
              rf"|intra in|intri pe|{DA}(?: ?mi)? drumul la)(?: (?:aplicatia|site ul|siteul|jocul|programul))? (?P<name>.+)"),
        close=(r"(?:inchide(?: ?(?:mi|l|o))?|inchizi|inchid|iesi din|iese din|omoara)"
               r"(?: (?:aplicatia|fereastra|programul|jocul))? (?P<name>.+)"),
        switch=(r"(?:treci|du te|du ma|mergi|comuta|comuti|schimba|schimbi|intoarce te|intoarce ma|revino)"
                r"(?: inapoi)? (?:la|pe|in)(?: (?:aplicatia|fereastra))? (?P<name>.+)"),
        press=rf"(?:apasa|apesi|{DA})(?: pe)?(?: tasta| butonul)? (?P<k>.+)",
        click=(rf"(?:{DA} (?:click|clic) pe|(?:click|clic) pe|apasa(?: pe)? butonul|apasa pe|selecteaza|alege)"
               r"(?: butonul)? (?P<name>.+)"),
    ),
    "fr": dict(
        filler_start=["voice bar", "voicebar", "salut", "bonjour", "coucou", "hey", "he", "eh", "euh", "heu", "bon", "alors", "ok", "okay",
                      "claude", "dis", "dis moi", "ecoute", "wesh", "frere", "frero", "mec", "bro", "maintenant",
                      "vas y", "allez", "please", "stp", "svp", "tu peux", "tu peux me", "peux tu", "peux tu me",
                      "est ce que tu peux", "est ce que tu peux me", "tu pourrais", "pourrais tu", "vous pouvez",
                      "pouvez vous", "je veux que tu", "je voudrais que tu", "j'aimerais que tu", "il faut que tu",
                      "je veux", "je voudrais", "aide moi a", "tu veux bien", "ok claude"],
        filler_end=["stp", "svp", "please", "maintenant", "tout de suite", "vite", "vite fait", "merci",
                    "merci beaucoup", "pour moi", "aussi", "encore", "encore une fois", "a nouveau", "frere", "frero",
                    "mec", "bro", "si tu peux", "si possible", "un peu", "un petit peu"],
        anywhere=r"\b(?:s'?il (?:te|vous) plait|stp|svp|please)\b",
        multi=r"\b(?:et|puis|ensuite|apres|mais)\b",
        browser=(r"(?:ouvre(?: moi)?|ouvrir|lance|va sur)(?: (?:le|mon|un))? (?:navigateur|chrome|google chrome"
                 r"|opera(?: gx)?|edge|firefox|brave)(?: et(?: puis)?)? "),
        pause=(r"(?:(?:met(?:s|tre|tes|tez)?|fais)(?: (?:la|le|cette|ce) (?:musique|chanson|video|morceau|son))?"
               r"(?: (?:en|sur|une))? pause|pause|arrete(?:r|s)?|stop(?:pe)?|coupe la musique)" + OBJ_FR),
        play=(r"(?:(?:appuie sur |mets )?(?:play|lecture)"
              r"|(?:reprends|reprendre|relance|continue|remets)(?: (?:la|le) (?:musique|lecture|video|chanson))?"
              r"|(?:mets|mettre|joue|lance|demarre)(?: moi)? (?:la |de la |du )(?:musique|son))"),
        next=(rf"(?:(?:(?:passe|passer|mets|mettre|va|saute|joue)(?: moi)? )?(?:a )?(?:la |le |au )?(?:{N_FR} )?suivante?(?: {N_FR})?"
              rf"|(?:passe|passer|passes|saute|sauter|skip|skippe|skipper|zappe|zapper)(?: (?:cette|la|ce|le))?(?: {N_FR})?"
              rf"|(?:change|changer|changes)(?: (?:de|la|cette|ce|le))? {N_FR}"
              rf"|(?:(?:mets|joue)(?: moi)? )?(?:une |un )?autre {N_FR}|next)"),
        prev=(rf"(?:(?:(?:mets|mettre|remets|reviens|revenir|retourne|va|passe|joue|rejoue)(?: moi)? )?"
              rf"(?:a la |au |la |le )?(?:{N_FR} )?(?:precedente?|d'avant)(?: {N_FR})?)"),
        mute=(r"(?:(?:coupe|couper|enleve|remets|active|desactive|reactive)(?: moi)? le son|mute|unmute|muet"
              r"|(?:mets|mettre) (?:en|sur) (?:muet|sourdine|silencieux)|silence)"),
        vol_up=(rf"(?:(?:monte|monter|montes|augmente|augmenter|hausse)(?: un (?:petit )?peu)?(?: {VOL_FR})?"
                rf"|(?:(?:mets|mettre)(?: {VOL_FR})? )?(?:un (?:petit )?peu )?plus fort|plus de (?:son|volume))" + BIT_FR),
        vol_down=(rf"(?:(?:baisse|baisser|baisses|diminue|diminuer|reduis)(?: un (?:petit )?peu)?(?: {VOL_FR})?"
                  rf"|(?:(?:mets|mettre)(?: {VOL_FR})? )?(?:un (?:petit )?peu )?(?:moins fort|plus bas|plus doucement)"
                  rf"|moins de (?:son|volume))" + BIT_FR),
        desktop=(r"(?:(?:montre(?: moi)?|affiche(?: moi)?|va sur|retourne sur|reviens sur) le bureau"
                 r"|(?:minimise|reduis) (?:tout|toutes les fenetres))"),
        search_site=[rf"{SV_FR} (?P<q>.+?) sur (?P<site>youtube|google)",
                     rf"{SV_FR} sur (?P<site>youtube|google) (?P<q>.+)",
                     r"(?:mets|met|mettre|lance|joue|montre)(?: moi)? (?P<q>.+?) sur (?P<site>youtube)"],
        search_web=rf"{SV_FR}(?: sur (?:internet|le web|le net|google))? (?P<q>.+)",
        open=(r"(?:ouvre|ouvrir|ouvres|lance|lancer|lances|demarre|demarrer|execute|allume)(?: moi)?"
              r"(?: (?:le|la|les|mon|ma|une?))?(?: ?l')?(?: ?(?:appli(?:cation)?|jeu|logiciel|programme|site)(?: de)?)? ?(?P<name>.+)"),
        close=(r"(?:ferme|fermer|fermes|quitte|quitter)(?: moi)?(?: (?:le|la|les|mon|ma))?(?: ?l')?"
               r"(?: ?(?:appli(?:cation)?|fenetre|jeu|logiciel|programme)(?: de)?)? ?(?P<name>.+)"),
        switch=(r"(?:va|vas|aller|passe|passer|retourne|retourner|reviens|bascule|emmene moi|amene moi)"
                r" (?:sur|a|dans|vers)(?: (?:le|la|mon|ma))?(?: ?l')?(?: ?(?:fenetre|appli(?:cation)?)(?: de)?)? ?(?P<name>.+)"),
        press=r"(?:appuie|appuyer|presse)(?: sur)?(?: la touche| le bouton)? (?P<k>.+)",
        click=(r"(?:clique|cliquer|appuie|selectionne|choisis)(?: sur)?(?: le bouton| le lien| l'onglet| l'option)?"
               r" (?P<name>.+)"),
    ),
}

REPLIES = {
    "pause":   {"en": "Paused.", "es": "En pausa.", "ro": "Am pus pauză.",
                "fr": "En pause."},
    "play":    {"en": "Playing.", "es": "Reproduciendo.", "ro": "Am pornit redarea.",
                "fr": "C'est reparti."},
    "music": {"en": "Playing {q}.", "es": "Suena {q}.", "ro": "Se aude {q}.", "fr": "Voici {q}."},
    "next":    {"en": "Skipped to the next track.", "es": "Siguiente canción.", "ro": "Am trecut la următoarea melodie.",
                "fr": "Chanson suivante."},
    "prev":    {"en": "Back to the previous track.", "es": "Canción anterior.", "ro": "Am revenit la melodia anterioară.",
                "fr": "Chanson précédente."},
    "mute":    {"en": "Toggled mute.", "es": "Sonido silenciado o activado.", "ro": "Am comutat sunetul.",
                "fr": "Son coupé ou rétabli."},
    "vol_up":  {"en": "Volume up.", "es": "Volumen subido.", "ro": "Am dat mai tare.",
                "fr": "Volume augmenté."},
    "vol_down": {"en": "Volume down.", "es": "Volumen bajado.", "ro": "Am dat mai încet.",
                "fr": "Volume baissé."},
    "vol_set": {"en": "Volume at {n}%.", "es": "Volumen al {n}%.", "ro": "Volumul e la {n}%.",
                "fr": "Volume à {n} %."},
    "desktop": {"en": "Showing the desktop.", "es": "Mostrando el escritorio.", "ro": "Îți arăt desktopul.",
                "fr": "Voilà le bureau."},
    "window":  {"en": "{name} {where}.", "es": "{name} {where}.", "ro": "{name} {where}.", "fr": "{name} {where}."},
    "video":   {"en": "Playing {q} on YouTube.", "es": "Reproduciendo {q} en YouTube.", "ro": "Pun {q} pe YouTube.",
                "fr": "Je lance {q} sur YouTube."},
    "search":  {"en": "Searching {site} for {q}.", "es": "Buscando {q} en {site}.", "ro": "Caut {q} pe {site}.",
                "fr": "Je cherche {q} sur {site}."},
    "open":    {"en": "Opening {name}.", "es": "Abriendo {name}.", "ro": "Deschid {name}.",
                "fr": "J'ouvre {name}."},
    "close":   {"en": "Closed {name}.", "es": "Cerré {name}.", "ro": "Am închis {name}.",
                "fr": "J'ai fermé {name}."},
    "switch":  {"en": "Switched to {name}.", "es": "Cambié a {name}.", "ro": "Am trecut la {name}.",
                "fr": "Je suis passé à {name}."},
    "press":   {"en": "Pressed {k}.", "es": "Pulsé {k}.", "ro": "Am apăsat {k}.",
                "fr": "J'ai appuyé sur {k}."},
    "click":   {"en": "Clicked {name}.", "es": "Hice clic en {name}.", "ro": "Am dat click pe {name}.",
                "fr": "J'ai cliqué sur {name}."},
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
BROWSER_WORDS = {"browser", "web browser", "the browser", "internet", "the internet", "navegador",
                 "el navegador", "internetul", "browserul", "navigateur", "le navigateur"}   # "open my browser": the default browser
BUILTIN = {  # Windows apps that have no Start-menu shortcut file
    "notepad": "notepad.exe", "bloc de notas": "notepad.exe", "calculator": "calc.exe",
    "calculadora": "calc.exe", "calculatorul": "calc.exe", "paint": "mspaint.exe",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "explorador de archivos": "explorer.exe", "task manager": "taskmgr.exe",
    "administrador de tareas": "taskmgr.exe", "settings": "ms-settings:", "configuracion": "ms-settings:",
    "ajustes": "ms-settings:", "setari": "ms-settings:", "setarile": "ms-settings:",
    "cmd": "cmd.exe", "command prompt": "cmd.exe", "terminal": "wt.exe", "terminalul": "wt.exe",
    "bloc notes": "notepad.exe", "bloc note": "notepad.exe", "calculatrice": "calc.exe",
    "explorateur de fichiers": "explorer.exe", "gestionnaire des taches": "taskmgr.exe",
    "parametres": "ms-settings:", "reglages": "ms-settings:", "invite de commandes": "cmd.exe",
    "powershell": "powershell.exe", "snipping tool": "ms-screenclip:", "camera": "microsoft.windows.camera:",
}
ARTICLES = r"\b(?:the|app|application|program|el|la|los|las|aplicacion|programa|aplicatia|programul|le|les|appli|logiciel|programme)\b"
# Names Whisper garbles, mostly in Romanian/Spanish ("Stim-ul" = Steam-ul)
NAME_ALIASES = {"spotifai": "Spotify", "spotifay": "Spotify", "spotifi": "Spotify", "stim": "Steam", "stam": "Steam", "steem": "Steam",
                "opera gix": "Opera GX", "opera gics": "Opera GX", "opera g x": "Opera GX",
                **dict.fromkeys(("euro truck", "euro truck simulator", "euro truck simulator 2", "eurotruc",
                                 "eurotruc simulator 2", "euro truc"), "eurotrucks2"),   # its program's name
                "discor": "Discord", "iutub": "YouTube", "yutub": "YouTube", "youtub": "YouTube",
                "crom": "Chrome", "gugal": "Google"}
# Pronouns and vague words: "close this", "cierra la ventana", "închide asta" go to Claude
VAGUE = {"it", "this", "that", "them", "this one", "that one", "everything", "all", "all of them",
         "window", "this window", "that window", "tab", "this tab", "app", "program", "application",
         "esto", "eso", "esta", "este", "esa", "ese", "todo", "todos", "ventana", "esta ventana",
         "pestana", "esta pestana", "aplicacion", "programa", "lo", "la",
         "asta", "aia", "ala", "aceasta", "acesta", "tot", "totul", "toate", "fereastra", "fereastra asta",
         "fereastra aia", "tabul", "tab ul", "aplicatia", "aplicatia asta", "programul", "o", "l",
         "ca", "cela", "fenetre", "cette fenetre", "onglet", "longlet", "cet onglet", "tout", "lappli",
         "lapplication", "cette appli", "jeu", "ce jeu", "logiciel", "programme"}
NOT_CLOSABLE = {"computer", "the computer", "pc", "laptop", "calculatorul", "ordenador", "computadora",
                "el ordenador", "sistemul", "windows", "system",
                "ordinateur", "lordinateur", "ordi", "lordi"}
NO_QUERY = re.compile(r"(?:(?:for|on|in|the|pe|la|dupa|en|el|por|a|de|sur|pour|des|le|youtube|google|ul)\b ?)*")  # "search YouTube for" + pause
PERSONAL = re.compile(r"\b(?:my|mine|mis|mi|meu|mea|mei|mele|nostru|noastra|mon|ma|mes)\b")


def _alts(words):
    """'a|b|c', longest first, so "te rog frumos" wins over "te rog"."""
    return "|".join(sorted(words, key=len, reverse=True))


def _compile(spec):
    c = {k: re.compile(v) for k, v in spec.items()
         if isinstance(v, str) and k not in ("anywhere", "multi", "browser")}
    c["start"] = re.compile(rf"^(?:(?:{_alts(spec['filler_start'])})\b[\s,!.]*)+")
    c["end"] = re.compile(rf"(?:[\s,]+(?:{_alts(spec['filler_end'])}))+$")
    c["anywhere"] = re.compile(spec["anywhere"])
    c["multi"] = re.compile(spec["multi"])
    c["browser"] = re.compile(spec["browser"])
    c["search_site"] = [re.compile(p) for p in spec["search_site"]]
    return c


_C = {lang: _compile(spec) for lang, spec in L.items()}
_APP_SUFFIX = re.compile(APP_SUFFIX + "$")
_APP_OBJ = re.compile(APP_OBJ + "$")
_SITE_FIRST = re.compile(r"(spotify|youtube(?: music)?) ")
_LEAD = re.compile(r"(?:the|my|your|el|la|lo|los|las|mi|mis|tu|pe|un|una|a|an|le|les|mon|ma|mes|une) ")
_TAIL_RO = re.compile(r"(?<=[a-z0-9])(?: ?ului| ?ul| ?u)$")     # Romanian article: Discordul, Steam-ul
_SPACES = re.compile(r"\s+")


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", fold(s)).strip()


# "Poți porni Spotify?" is the same command as "pornește Spotify"
_RO_DO = {"porni": "pornește", "opri": "oprește", "lansa": "lansează", "trece": "treci", "relua": "reia", "mări": "mărește",
          "micșora": "micșorează", "reduce": "redu"}
_RO_CAN = re.compile(rf"(?i)\b(po[tțţ]i|putea)((?: te rog)?(?: (?:îmi|imi|mi))?) ({'|'.join(_RO_DO)})\b")


def _clean(text):
    """Whisper's punctuation and hyphens out: "Băi, poți să-mi pornești Steam-ul?" ->
    "Băi poți să mi pornești Steam ul"."""
    t = text.replace("’", "'")
    t = re.sub(r"[¿¡\"“”«»]", " ", t)
    t = re.sub(r"[-‐–—_]", " ", t)
    t = re.sub(r"[,;:!?…]+|\.+(?=\s|$)", " ", t)
    t = re.sub(r"(?i)\b(?:you tube|iu tub|you tub)\b", "YouTube", t)
    t = re.sub(r"(?i)\bspotif(?:ai|ay|i)\b", "Spotify", t)
    t = _RO_CAN.sub(lambda m: f"{m[1]}{m[2]} {_RO_DO[m[3].lower()]}", _SPACES.sub(" ", t))
    return _SPACES.sub(" ", t).strip()


def _drop(text, rx):
    """Remove what rx finds in the folded text from the original text (fold is 1:1)."""
    low = fold(text)
    spans = [m.span() for m in rx.finditer(low)]
    if not spans:
        return text
    out, i = [], 0
    for a, b in spans:
        out.append(text[i:a])
        i = b
    out.append(text[i:])
    return _SPACES.sub(" ", "".join(out)).strip()


def steam_games():
    """{name: steam:// link} of the installed Steam games, from Steam's own library files."""
    import winreg
    games = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            root = Path(winreg.QueryValueEx(k, "SteamPath")[0])
        libs = re.findall(r'"path"\s+"([^"]+)"',
                          (root / "steamapps/libraryfolders.vdf").read_text("utf-8", "replace"))
        for lib in libs or [str(root)]:
            for f in (Path(lib.replace("\\\\", "\\")) / "steamapps").glob("appmanifest_*.acf"):
                t = f.read_text("utf-8", "replace")
                gid, name = re.search(r'"appid"\s+"(\d+)"', t), re.search(r'"name"\s+"([^"]+)"', t)
                if gid and name and not re.search(r"redistributable|bonus content|proton|soundtrack",
                                                  name[1], re.I):
                    games[name[1]] = f"steam://rungameid/{gid[1]}"
    except (OSError, ValueError):
        pass   # no Steam here
    return games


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
    """Drop greetings and politeness at the start and end ("yo can you ... for me"),
    plus Whisper's punctuation and politeness anywhere ("te rog", "por favor")."""
    c = _C[lang]
    text = _drop(_clean(text), c["anywhere"])
    low = fold(text)
    m = c["start"].match(low)
    i = m.end() if m else 0
    m = c["end"].search(low, i)
    j = m.start() if m else len(low)
    return text[i:j].strip(" ,.!?")


def _variants(name):
    """Spoken app name -> names to try: as said, without "the/my/el/la", without the
    Romanian article ("Discordul", "Steam-ul" -> "Discord", "Steam"), known mishearings."""
    out = []

    def add(s):
        s = s.strip(" .,'\"")
        if s and s not in out:
            out.append(s)

    add(name)
    for n in list(out):
        m = _LEAD.match(fold(n))
        if m:
            add(n[m.end():])
    for n in list(out):
        m = _TAIL_RO.search(fold(n))
        if m:
            add(n[:m.start()])
    for n in list(out):
        alias = NAME_ALIASES.get(_norm(n))
        if alias:
            add(alias)
    return out


def _vague(name, closing=False):
    n = _norm(name)
    m = _LEAD.match(n + " ")
    rest = n[m.end():] if m and m.end() <= len(n) else n
    return (not n or n in VAGUE or rest in VAGUE
            or (closing and (n in NOT_CLOSABLE or rest in NOT_CLOSABLE)))


# Clear ways to say each instant command. A sentence that matches nothing exactly is compared
# with these by its letters, ignoring spaces, accents and hyphens, because that's where Whisper
# slips: "Dumă pe Discord" = "Du-mă pe Discord", "Con la canción anterior" = "Pon la ...".
SOUNDS = {
    "ro": {"next": ["da skip", "da i skip", "da skip la melodia asta", "da i skip la melodia asta", "da skip la piesa asta",
                    "schimba melodia", "poti sa mi schimbi melodia", "poti sa schimbi melodia", "urmatoarea melodie",
                    "baga urmatoarea melodie", "pune urmatoarea melodie", "treci la urmatoarea melodie", "urmatoarea piesa"],
           "prev": ["pune piesa de dinainte", "mai da mi o data piesa de dinainte", "melodia anterioara",
                    "pune melodia de dinainte", "pune melodia anterioara"],
           "pause": ["pune pauza", "pune pe pauza", "pune pe pauza muzica", "opreste muzica", "opreste melodia"],
           "play": ["da drumul la muzica", "porneste muzica", "pune muzica"],
           "vol_up": ["da mai tare", "da l mai tare", "da mai tare muzica", "da volumul mai tare"],
           "vol_down": ["da mai incet", "da l mai incet", "da l mai incet putin", "da volumul mai incet", "lasa mai incet"],
           "desktop": ["arata mi desktopul"],
           "app": ["deschide {}", "deschide mi {}", "porneste {}", "porneste mi {}", "poti sa deschizi {}",
                   "poti sa pornesti {}", "inchide {}", "poti sa inchizi {}", "du ma pe {}"]},
    "es": {"next": ["pasa esta cancion", "pasa la cancion", "salta esta cancion", "siguiente cancion", "quitame esta cancion",
                    "cambia la cancion", "cambiame la cancion", "pon la siguiente cancion", "salta a la siguiente cancion"],
           "prev": ["pon la cancion anterior", "vuelve a la cancion anterior", "la cancion anterior"],
           "pause": ["pon la musica en pausa", "para la musica", "pausa la musica", "pon pausa"],
           "play": ["pon la musica", "reproduce la musica"],
           "vol_up": ["sube el volumen", "sube un poco el volumen", "sube el volumen un poco"],
           "vol_down": ["baja el volumen", "baja un poco el volumen", "baja el volumen un poco"],
           "desktop": ["ensename el escritorio", "muestrame el escritorio"],
           "app": ["abre {}", "abreme {}", "ponme {}", "puedes abrir {}", "cierra {}", "puedes cerrar {}", "llevame a {}"]},
    "en": {"next": ["skip this song", "skip the song", "skip this one", "next song", "can you skip this song", "change the song"],
           "prev": ["go back to the previous song", "previous song", "play the previous song"],
           "pause": ["pause the music", "stop the music", "pause the song"], "play": ["play the music", "resume the music"],
           "vol_up": ["turn it up", "turn it up a bit", "turn the volume up", "turn it up a little"],
           "vol_down": ["turn it down", "turn it down a bit", "turn it down a little", "turn the volume down"],
           "desktop": ["show me my desktop", "show me the desktop"],
           "app": ["open {}", "can you open {}", "open {} for me", "start {}", "can you start {}", "close {}",
                   "can you close {}", "switch to {}", "go to {}"]},
    "fr": {"next": ["passe cette chanson", "chanson suivante", "passe la chanson", "change de chanson", "passe a la suivante",
                    "mets la chanson suivante", "passe a la chanson suivante", "change la musique"],
           "prev": ["mets la chanson precedente", "chanson precedente", "reviens a la chanson precedente", "remets la chanson d'avant"],
           "pause": ["mets la musique en pause", "mets en pause", "mets pause", "arrete la musique", "coupe la musique"],
           "play": ["mets de la musique", "remets la musique", "relance la musique", "reprends la lecture"],
           "vol_up": ["monte le volume", "monte le son", "monte un peu le son", "augmente le volume", "mets plus fort"],
           "vol_down": ["baisse le volume", "baisse le son", "baisse un peu le son", "baisse un peu le volume", "mets moins fort"],
           "mute": ["coupe le son"],
           "desktop": ["montre moi le bureau", "affiche le bureau"],
           "app": ["ouvre {}", "ouvre moi {}", "tu peux ouvrir {}", "lance {}", "tu peux lancer {}", "ferme {}",
                   "tu peux fermer {}", "va sur {}"]},
}
_ACTION = {"inchi": "close", "poti sa inchi": "close", "cierr": "close", "puedes cerr": "close",
           "close": "close", "can you close": "close",
           "ferm": "close", "tu peux ferm": "close"}


_VOL_SET = re.compile(r"(?=.*\bvolum(?:e|en|ul)?\b)(?!.*\b(?:spotify|discord|youtube)\b).*\b(?:to|at|la|al|pe|a) "
                      r"(?P<n>\d{1,3}) ?(?:%|percent|por ciento|la suta|procente|pour cent)?")


# "play Kanye West on Spotify", "pune ceva de la Drake": straight to Spotify. Without the
# word Spotify it must say it's music ("some", "a song by"): "play Roblox" is a game.
_MUSIC = {
    "en": (r"(?:play|put on|put|start|(?:i want to |let me )?(?:hear|listen to))(?: me)?",
           r"(?:some|something by|something from|music by|music from|songs? by|a song by|songs? from|the song|the album)", r"(?:on|in|from|with)"),
    "es": (r"(?:pon|ponme|reproduce|toca|tocame|(?:quiero )?(?:escuchar|oir))",
           r"(?:algo de|musica de|canciones de|una cancion de|la cancion(?: de)?|el album|el disco)", r"(?:en|de|desde)"),
    "ro": (r"(?:pune|pune mi|pune ne|baga|baga mi|reda|da drumul la|(?:vreau sa )?ascult)",
           r"(?:niste|ceva de la|ceva de|muzica de la|muzica lui|muzica de|melodii de la|o melodie de la|o piesa de la|melodia|piesa|albumul)", r"(?:pe|in|din|de pe)"),
    "fr": (r"(?:mets|met|joue|lance|(?:je veux )?(?:ecouter|entendre))(?: moi)?",
           r"(?:du|de la musique de|une chanson de|des chansons de|quelque chose de|la chanson|l'album|le morceau)", r"(?:sur|dans|avec)"),
}
_MUSIC = {ln: (re.compile(rf"{v} (?:{kind} )?(?P<q>.+?) {on} spotify"), re.compile(rf"{v} {kind} (?P<q>.+)"))
          for ln, (v, kind, on) in _MUSIC.items()}
_ANY_MUSIC = re.compile(r"(?:some |a |any |good |una? |algo de |o |niste |une |de la |du |des )*(?:music|songs?|something|anything|tunes"
                        r"|musica|cancion(?:es)?|algo|muzica|melodi[ei]|piesa|ceva|musique|chansons?|son|quelque chose)")
_NOT_MUSIC = re.compile(r"\b(?:videos?|clip\w*|youtube|film\w*|movies?|peliculas?|game|juego|joc\w*|jeu|it|this|that|asta|aia|esto|eso|ca|cela"
                        r"|next|previous|last|siguiente|anterior|urmatoarea|suivante|liked|que me gustan|playlist ?ul meu)\b")


def set_volume(level):
    """Exact volume, silently; False if Windows wouldn't."""
    try:
        import desktop
        return desktop.volume(level) is not None
    except Exception:
        return False


def play_music(query):
    """What plays now ('Artist - Song'), or None if it couldn't be started."""
    import desktop
    ok, _ = desktop.play_spotify(query)
    return desktop.now_playing() if ok else None


def play_video(query):
    """Start the best YouTube video for `query`. False if only the results could be opened."""
    import desktop
    return desktop.play_youtube(query)[0]


def spotify_playing():
    """Is Spotify playing right now? (its window is then called "Artist - Song")"""
    return any(process_name(h) == "spotify" and window_title(h).lower() not in
               ("spotify", "spotify premium", "spotify free") for h in _windows_matching("spotify"))


def _volume_level(low):
    """"volume to 50%", "dă volumul la 50" -> 50; "up by 10%" and app volumes -> None."""
    m = _VOL_SET.fullmatch(low)
    return int(m["n"]) if m and int(m["n"]) <= 100 else None


class Intents:
    def nearest(self, text, lang, sure=0.88, margin=0.05):
        """The clear command that `text` sounds almost exactly like, or None. The runner-up
        that would do something else must be clearly further off ("oprește" / "pornește")."""
        if lang not in SOUNDS or len(text.split()) > 9:
            return None
        heard = _norm(_strip(text, lang)).replace(" ", "")
        if len(heard) < 8:
            return None
        best, second, seen = (0.0, None, None), 0.0, difflib.SequenceMatcher(autojunk=False)
        seen.set_seq2(heard)

        def consider(phrase, does):
            nonlocal best, second
            seen.set_seq1(phrase.replace(" ", ""))
            if seen.real_quick_ratio() < 0.8 or seen.quick_ratio() < 0.8:
                return
            r = seen.ratio()
            if r > best[0]:
                if best[2] != does:
                    second = max(second, best[0])
                best = (r, phrase, does)
            elif does != best[2]:
                second = max(second, r)

        names = [n for n in dict.fromkeys(list(self.apps) + list(SITES)) if 3 < len(n) < 30]
        for key, phrases in SOUNDS[lang].items():
            for ph in phrases:
                if key != "app":
                    consider(ph, key)
                    continue
                does = next((v for k, v in _ACTION.items() if ph.startswith(k)), "open")
                for n in names:
                    consider(ph.format(n), (does, n))
        if best[0] < sure or best[0] - second < margin:
            return None
        # "volume up to 50%" isn't "volume up": numbers must be part of the command
        return best[1] if re.findall(r"\d+", text) == re.findall(r"\d+", best[1]) else None

    def __init__(self):
        self.apps = {**{_norm(n): u for n, u in steam_games().items()}, **_shortcuts()}

    def refresh(self):
        self.apps = {**{_norm(n): u for n, u in steam_games().items()}, **_shortcuts()}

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
        if _vague(name):
            return None
        variants = _variants(name)
        for v in variants:
            target = self.find_app(v)
            if target:
                os.startfile(target)
                shown = Path(target).stem if os.sep in target else v
                return variants[0] if shown.islower() and " " not in shown else shown     # "eurotrucks2"
        for v in variants:
            n = _norm(re.sub(r"\b(?:website|site|siteul|site ul|sitio|pagina|web)\b", "", fold(v)))
            if n in SITES:
                webbrowser.open(SITES[n])
                return v
            if n in BROWSER_WORDS:
                webbrowser.open("https://www.google.com")
                return v
        return None

    def _focus(self, name):
        """Bring an open window to the front; returns the name that matched, or None."""
        if _vague(name):
            return None
        for v in _variants(name):
            if focus_window(v):
                return v
        return None

    # -- main entry -------------------------------------------------------------------
    def handle(self, text, lang="en"):
        """Try the spoken language's phrasings first, then the others (people mix:
        "dă skip", "pon play", and the language guess can be wrong). The reply is in
        the spoken language."""
        lang = lang if lang in L else "en"
        self.partial = []              # what was done before something failed: Claude does the rest
        for try_lang in [lang] + [x for x in L if x != lang]:
            steps = combos.several(self, text, try_lang)
            if steps:
                return self._do_steps(steps, lang)
        for try_lang in [lang] + [x for x in L if x != lang]:
            reply = self._handle(text, try_lang, lang)
            if reply:
                return reply
        clear = self.nearest(text, lang)
        return self._handle(clear, lang, lang) if clear else None

    def _do_steps(self, steps, lang):
        replies = []
        for key, name, act in steps:
            done = act()
            if not done:
                self.partial = replies
                return None
            replies.append(self._say(done, lang))
        return " ".join(replies)

    @staticmethod
    def _say(done, lang):
        """The reply for (key, values)."""
        key, kw = done
        if key == "window":
            where = combos.WHERE[lang]
            kw = {"name": kw["name"] or where["this"], "where": where[kw["how"]]}
        return REPLIES[key][lang].format(**kw)

    def _parse(self, text, ln, longest=9):
        """(text, folded text, site said first, without "on Spotify", without the app name),
        or None when it's several steps or too complex for an instant command."""
        c = _C[ln]
        t = _strip(text, ln)
        low = fold(t)
        # "open my browser and search YouTube for X" is just a search
        m = c["browser"].match(low)
        if m and m.end() < len(low):
            t = _strip(t[m.end():], ln)
            low = fold(t)
        if not low or len(low.split()) > longest or c["multi"].search(low):
            return None  # let Claude do it
        site_first = None
        m = _SITE_FIRST.match(low)   # "Spotify, pause" (the comma is gone by now)
        if m and m.end() < len(low):
            site_first = m.group(1)
            t, low = t[m.end():].strip(), low[m.end():].strip()
        bare = _APP_SUFFIX.sub("", low)        # "skip the song on Spotify"
        return t, low, site_first, bare, _APP_OBJ.sub("", bare)      # "pause Spotify"

    def kind(self, text, lang="en"):
        """What handle() would do, without doing it: "now" (music, volume, desktop: nothing
        more can follow), "app" (open, close or go to an app that's really there), or None."""
        for ln in [lang] + [x for x in L if x != lang]:
            steps = combos.several(self, text, ln)
            if steps:
                return "app" if steps[-1][0] not in combos.FREE + ("file",) else None
            longer = self._parse(text, ln, 14)
            more = longer and combos.single(self, longer[0], longer[1], longer[3], ln, dry=True)
            if more:
                return "app" if more[0] in ("window", "folder") else None
            c, parsed = _C[ln], self._parse(text, ln)
            if not parsed or " " not in parsed[1]:      # one word ("pune...") may go on
                continue
            t, low, _, bare, bare_obj = parsed
            if (any(c[k].fullmatch(bare) or (k != "play" and c[k].fullmatch(bare_obj))
                    for k in ("pause", "play", "next", "prev", "mute"))
                    or any(c[k].fullmatch(bare) for k in ("vol_up", "vol_down"))
                    or c["desktop"].fullmatch(low) or _volume_level(low) is not None):
                return "now"
            for k in ("close", "switch", "open"):
                m = c[k].fullmatch(low)
                if m:
                    name = t[m.start("name"):m.end("name")].strip(" .")
                    if not _vague(name, closing=(k == "close")) and any(
                            self.find_app(v) or _norm(v) in SITES or _windows_matching(v)
                            for v in _variants(name)):
                        return "app"
                    break
        return None

    def _music(self, t, low, ln):
        """What to play on Spotify ("" = anything), or None if it isn't such a request."""
        for rx in _MUSIC[ln]:
            m = rx.fullmatch(low)
            if m:
                q = t[m.start("q"):m.end("q")].strip(" .,\"'")
                if _ANY_MUSIC.fullmatch(m["q"]):
                    return ""
                if (_NOT_MUSIC.search(m["q"]) or PERSONAL.search(m["q"]) or
                        ("spotify" not in low and self.find_app(q))):       # "play some Roblox"
                    return None
                return q
        return None

    def _there(self, name, key):
        """(key, name) if that app or site can be opened or is open."""
        if _vague(name):
            return None
        for v in _variants(name):
            if self.find_app(v) or _norm(v) in SITES or _norm(v) in BROWSER_WORDS or _windows_matching(v):
                return key, v
        return None

    def _handle(self, text, ln, reply_lang, dry=False, last=None):
        """One command. dry: do nothing, return (what it is, its name). reply_lang None: return
        (key, values) instead of the reply. last: the app "it" means, inside a longer sentence."""
        say = lambda key, **kw: self._say((key, kw), reply_lang) if reply_lang else (key, kw)
        c, parsed = _C[ln], self._parse(text, ln)
        longer = parsed or self._parse(text, ln, 14)
        if longer:
            more = combos.single(self, longer[0], longer[1], longer[3], ln, dry, last)
            if more:
                return more if dry or not reply_lang else self._say(more, reply_lang)
        if not parsed:
            return None
        t, low, site_first, bare, bare_obj = parsed
        for key in ("pause", "play", "next", "prev", "mute"):
            if c[key].fullmatch(bare) or (key != "play" and c[key].fullmatch(bare_obj)):
                if dry:
                    return key, ""
                if key == "play" and spotify_playing():       # the key would pause it
                    return say(key)
                keyboard.send(MEDIA_KEYS[key])
                return say(key)
        for key in ("vol_up", "vol_down"):
            if c[key].fullmatch(bare):
                if dry:
                    return key, ""
                for _ in range(5):
                    keyboard.send("volume up" if key == "vol_up" else "volume down")
                return say(key)
        level = _volume_level(low)
        if level is not None:
            if dry:
                return "vol_set", level
            if not set_volume(level):
                for _ in range(50):                  # each key press is 2%
                    keyboard.send("volume down")
                for _ in range(round(level / 2)):
                    keyboard.send("volume up")
            return say("vol_set", n=level)
        if c["desktop"].fullmatch(low):
            if dry:
                return "desktop", ""
            keyboard.send("windows+d")
            return say("desktop")

        q = self._music(t, low, ln)
        if q is not None:
            if dry:
                return "music", q
            playing = play_music(q)
            return say("music", q=playing) if playing else None

        for rx in c["search_site"]:
            m = rx.fullmatch(low)
            if m:
                site = m.group("site")
                q = t[m.start("q"):m.end("q")].strip(" .,\"'")
                if NO_QUERY.fullmatch(fold(q)):
                    continue
                if PERSONAL.search(fold(q)) and combos._NOT_VIDEO.search(fold(q)):      # "my liked videos"
                    return None
                if dry:
                    return "search", q
                url = ("https://www.youtube.com/results?search_query=" if site == "youtube"
                       else "https://www.google.com/search?q=") + urllib.parse.quote_plus(q)
                webbrowser.open(url)
                return say("search", site="YouTube" if site == "youtube" else "Google", q=q)

        m = c["close"].fullmatch(low)
        if m:
            name = t[m.start("name"):m.end("name")]
            if _vague(name, closing=True):
                return None
            for v in _variants(name):
                if dry:
                    if 0 < len(_windows_matching(v)) <= 3:
                        return "close", v
                elif close_windows(v):
                    return say("close", name=v)
            return None
        m = c["switch"].fullmatch(low)
        if m:
            name = t[m.start("name"):m.end("name")]
            if dry:
                return self._there(name, "switch")
            shown = self._focus(name)
            if shown:
                return say("switch", name=shown)
            shown = self._open(name)        # not open yet: open it
            return say("open", name=shown) if shown else None
        m = c["open"].fullmatch(low)
        if m:
            name = t[m.start("name"):m.end("name")].strip(" .")
            if dry:
                return self._there(name, "open")
            shown = self._open(name)
            if shown:
                return say("open", name=shown)
            shown = self._focus(name)
            if shown:
                return say("switch", name=shown)
            return None
        m = c["search_web"].fullmatch(low)
        if m:
            q = t[m.start("q"):m.end("q")].strip(" .,\"'")
            if PERSONAL.search(fold(q)) or NO_QUERY.fullmatch(fold(q)):  # "search my emails for...": not a web search
                return None
            if dry:
                return "search", q
            if site_first == "youtube":        # "YouTube, search X"
                webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q))
                return say("search", site="YouTube", q=q)
            webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(q))
            return say("search", site="Google", q=q)

        m = c["press"].fullmatch(low)
        if m:
            combo = key_combo(m.group("k"))
            if combo:
                if dry:
                    return "press", combo
                keyboard.send(combo)
                return say("press", k=combo)
        # buttons by name in the window in front (idea from Opensky/Skywin, MIT)
        m = c["click"].fullmatch(low)
        if m and not dry:
            name = click_named(t[m.start("name"):m.end("name")].strip())
            if name:
                return say("click", name=name)
        return None


# ---- what's on screen (sent to Claude so it can skip a Snapshot) ---------------------
def front_program():
    """The program of the window in front, e.g. 'spotify'."""
    return process_name(user32.GetForegroundWindow())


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
    "entree": "enter", "echap": "esc", "echappement": "esc", "espace": "space", "tabulation": "tab",
    "effacer": "backspace", "supprimer": "delete", "haut": "up", "bas": "down", "gauche": "left",
    "droite": "right", "majuscule": "shift", "maj": "shift",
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
# Spoken app name -> its program, when that isn't in the window title. Needed because titles
# change: while a song plays, Spotify's window is called "Artist - Song".
PROGRAMS = {"google chrome": "chrome", "ecosia": "ecosiabrowser", "microsoft edge": "msedge", "edge": "msedge", "opera gx": "opera",
            "vs code": "code", "visual studio code": "code", "file explorer": "explorer", "word": "winword",
            "power point": "powerpnt", "powerpoint": "powerpnt", "obs": "obs64", "vlc": "vlc",
            "task manager": "taskmgr", "roblox": "robloxplayerbeta", "steam": "steamwebhelper"}
_SHELL = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")    # desktop and taskbar


def window_title(hwnd):
    buf = ctypes.create_unicode_buffer(user32.GetWindowTextLengthW(hwnd) + 1)
    user32.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value


def process_name(hwnd):
    """'spotify' for a window of Spotify.exe."""
    k = ctypes.windll.kernel32
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    k.OpenProcess.restype = wt.HANDLE
    h = k.OpenProcess(0x1000, False, pid.value)            # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(520), wt.DWORD(520)
        ok = k.QueryFullProcessImageNameW(wt.HANDLE(h), 0, buf, ctypes.byref(n))
        return buf.value.rsplit("\\", 1)[-1].rsplit(".", 1)[0].lower() if ok else ""
    finally:
        k.CloseHandle(wt.HANDLE(h))


def _windows_matching(name):
    """Open windows whose title has the name, or that belong to the program of that name."""
    n = _norm(name)
    by_title, by_program = [], []
    if len(n) < 3:
        return by_title
    program = PROGRAMS.get(n, n.replace(" ", ""))

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            ln = user32.GetWindowTextLengthW(hwnd)
            if ln:
                buf = ctypes.create_unicode_buffer(ln + 1)
                user32.GetWindowTextW(hwnd, buf, ln + 1)
                title = _norm(buf.value)
                cls = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, cls, 64)
                if "voicebar" in title or cls.value in _SHELL:
                    return True
                hidden = wt.DWORD()             # e.g. the inner window of a minimized Store app
                ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(hidden), 4)
                if hidden.value:
                    return True
                if process_name(hwnd) == program and not user32.GetWindow(hwnd, 4):   # 4: no owner window
                    by_program.append(hwnd)
                elif re.search(rf"\b{re.escape(n)}\b", title):
                    by_title.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(cb), 0)
    return by_program or by_title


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


import combos  # noqa: E402  (it uses the names above)
