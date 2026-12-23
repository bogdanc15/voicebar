"""Learned shortcuts (idea from WINDOLIVE's "Memory", MIT).

When Claude handles a request using only simple, repeatable steps (open or switch
to an app, press a key combo, type into the focused field, wait), those steps are
saved in learned.json. The next time you say the same thing they are replayed on
the PC directly: no Claude call, well under a second.

Saying "no, that's wrong" right after a shortcut or instant command forgets it
and hands the request to Claude instead.
"""
import json
import re
import time
from pathlib import Path

import keyboard

HERE = Path(__file__).resolve().parent
FILE = HERE / "learned.json"
PREFIX = "mcp__windows-mcp__"
READ_ONLY = {"Snapshot", "Screenshot", "Scrape", "DisplayInventory", "ControlStatus"}
WRONG = re.compile(  # matched on folded text with hyphens as spaces ("n-ai" -> "n ai")
    r"^(?:(?:no+|non|nan|nope|nah|nu|ba nu|bai nu|oops|ups)[\s,.!?]*)*"
    r"(?:(?:that'?s|that is|this is|it'?s|you did)?\s*(?:wrong|not (?:it|right|that|what i (?:said|meant|wanted|asked(?: for)?))"
    r"|incorrect|the wrong (?:one|thing|app|song))"
    r"|(?:eso |esto )?(?:esta mal|no es (?:eso|asi|lo que (?:dije|queria|pedi))|incorrecto|te equivocaste|no era eso"
    r"|eso no|asi no|mal)"
    r"|(?:e |asta e |nu e |ai )?(?:gresit|nu asta|nu aia|nu e asta|nu (?:e |asta )?(?:ce am (?:zis|vrut|cerut)|bine)"
    r"|nu asta am vrut|n ai inteles|nu ai inteles|te ai inselat)"
    r"|(?:(?:c'?est|c est) )?(?:pas (?:ca|bon|ce que (?:j'ai dit|je voulais|j'ai demande))|faux|la mauvaise (?:appli|chanson)"
    r"|(?:tu t'es )trompe))"
    r"[\s,.!?]*$")
CONTEXTUAL = re.compile(r"\b(?:it|this|that|these|those|them|here|there|again|"
                        r"lo|esto|eso|esta|ese|esa|aqui|ahi|otra vez|"
                        r"asta|aia|ala|astea|alea|acesta|aceasta|aici|acolo|iar|din nou|"
                        r"ca|cela|celui|celle|cette|cet|ici|encore)\b")
FAILED = re.compile(r"\b(?:couldn'?t|can'?t|unable|failed|not sure|didn'?t"
                    r"|no (?:pude|puedo|encontre|he podido|se pudo|logre|consegui)|no estoy seguro"
                    r"|nu (?:am putut|pot|am gasit|reusesc|am reusit|sunt sigur)|n am (?:putut|gasit|reusit)"
                    r"|je n'ai pas (?:pu|trouve|reussi)|je ne (?:peux|trouve) pas|impossible de|je ne suis pas sur)\b")


def key_for(text):
    """The request without greetings or politeness, in any language, for lookups."""
    from intents import L, _strip, fold
    t = text
    for lang in L:
        t = _strip(t, lang)
    return re.sub(r"[^a-z0-9 ]", "", fold(t)).strip()


def is_wrong(text):
    from intents import fold
    return bool(WRONG.match(fold(text.strip()).replace("-", " ")))


class Learned:
    def __init__(self, intents):
        self.intents = intents
        self.data = {"shortcuts": {}, "never_fast": []}
        if FILE.exists():
            try:
                self.data.update(json.loads(FILE.read_text(encoding="utf-8-sig")))
            except json.JSONDecodeError:
                pass

    def _save(self):
        FILE.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

    # ---- learning ---------------------------------------------------------------
    @staticmethod
    def replayable(steps):
        """Keep only steps we can repeat safely; None if any step can't be repeated."""
        out = []
        for name, args in steps:
            if not name.startswith(PREFIX):
                continue  # Claude's own bookkeeping (e.g. ToolSearch), not a PC action
            name = name.replace(PREFIX, "")
            if name in READ_ONLY:
                continue
            if name == "App" and args.get("mode", "launch") in ("launch", "switch") and args.get("name"):
                out.append(["App", {"mode": args.get("mode", "launch"), "name": args["name"]}])
            elif name == "Shortcut" and args.get("shortcut"):
                out.append(["Shortcut", {"shortcut": args["shortcut"]}])
            elif name == "Type" and args.get("text") and args.get("loc") in (None, "") \
                    and args.get("label") is None:
                out.append(["Type", {"text": args["text"],
                                     "press_enter": str(args.get("press_enter")).lower() == "true"}])
            elif name in ("Wait", "WaitFor"):
                out.append(["Wait", {"seconds": min(float(args.get("duration", 1.5) or 1.5), 3.0)}])
            else:
                return None  # clicks, scrolling, coordinates... depend on the screen
        while out and out[-1][0] == "Wait":
            out.pop()
        return out if any(s[0] != "Wait" for s in out) else None

    def learn(self, text, steps, reply):
        key = key_for(text)
        if not key or CONTEXTUAL.search(key) or key in self.data["never_fast"]:
            return False
        from intents import fold
        if FAILED.search(fold(reply or "").replace("-", " ")):   # in any of the three languages
            return False
        plan = self.replayable(steps)
        if not plan or not self._can_run(plan):
            return False
        self.data["shortcuts"][key] = {"steps": plan, "reply": reply, "learned": time.strftime("%Y-%m-%d")}
        self._save()
        return True

    def _can_run(self, plan):
        return all(self.intents.find_app(a["name"]) or a["mode"] == "switch"
                   for n, a in plan if n == "App")

    # ---- replaying ----------------------------------------------------------------
    def lookup(self, text):
        return self.data["shortcuts"].get(key_for(text))

    def replay(self, entry):
        import os
        from intents import focus_window
        plan = entry["steps"]
        for i, (name, a) in enumerate(plan):
            if name == "App":
                if a["mode"] == "switch" and focus_window(a["name"]):
                    pass
                else:
                    os.startfile(self.intents.find_app(a["name"]))
                    if i < len(plan) - 1:
                        time.sleep(1.2)  # give the app a moment before the next step
            elif name == "Shortcut":
                keyboard.send(a["shortcut"].lower().replace("win+", "windows+"))
            elif name == "Type":
                keyboard.write(a["text"], delay=0.005)
                if a.get("press_enter"):
                    keyboard.send("enter")
            elif name == "Wait":
                time.sleep(a["seconds"])
            time.sleep(0.05)
        return entry.get("reply") or "Done."

    # ---- forgetting -------------------------------------------------------------
    def forget(self, text):
        key = key_for(text)
        self.data["shortcuts"].pop(key, None)
        if key and key not in self.data["never_fast"]:
            self.data["never_fast"].append(key)
        self._save()

    def blocked(self, text):
        return key_for(text) in self.data["never_fast"]
