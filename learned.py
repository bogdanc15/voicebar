"""Learned shortcuts (idea from WINDOLIVE's "Memory", MIT).

When Claude handles a request using only simple, repeatable steps (open or switch
to an app, press a key combo, type text, play music, arrange windows...), those steps are
saved in learned.json. The next time you say the same thing they are replayed on
the PC directly: no Claude call, well under a second.

Saying "no, that's wrong" right after a shortcut or instant command forgets it
and hands the request to Claude instead.
"""
import json
import re
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE = HERE / "learned.json"
PREFIX = "mcp__voicebar__"
OLD_PREFIX = "mcp__windows-mcp__"
# Steps that do the same thing every time. Not: click/fill (depend on the screen), open_file
# (the newest match changes), look/read_window (the answer changes).
REPEATABLE = {"open_app", "switch_to", "close_app", "type_text", "press", "web_search", "play_music", "play_video",
              "window", "volume", "media"}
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
                self.data["shortcuts"] = {k: v for k, v in self.data["shortcuts"].items()   # old kind: drop
                                          if all(t in REPEATABLE or t == "wait" for t, _ in v["steps"])}
            except json.JSONDecodeError:
                pass

    def _save(self):
        FILE.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

    # ---- learning ---------------------------------------------------------------
    @staticmethod
    def replayable(steps):
        """The steps as [tool, arguments], or None if any can't simply be repeated."""
        out = []
        for name, args in steps:
            if name.startswith(OLD_PREFIX):
                return None                     # mouse and screenshots depend on the screen
            if not name.startswith(PREFIX):
                continue                        # Claude's own bookkeeping, not a PC action
            tool, args = name[len(PREFIX):], dict(args)
            many = args.get("steps") if tool == "do" else [{"tool": tool, **args}]
            for step in many if isinstance(many, list) else [{}]:
                step = dict(step) if isinstance(step, dict) else {}
                t = step.pop("tool", "")
                if t == "wait":
                    out.append([t, step])
                elif (t not in REPEATABLE or (t == "volume" and step.get("level") is None)
                        or (t == "window" and not step.get("name"))):
                    return None
                else:
                    out.append([t, step])
        return out if any(t != "wait" for t, _ in out) else None

    def learn(self, text, steps, reply):
        key = key_for(text)
        if not key or CONTEXTUAL.search(key) or key in self.data["never_fast"]:
            return False
        from intents import fold
        if FAILED.search(fold(reply or "").replace("-", " ")):   # in any of the three languages
            return False
        plan = self.replayable(steps)
        if not plan or len(plan) > 8:
            return False
        self.data["shortcuts"][key] = {"steps": plan, "reply": reply, "learned": time.strftime("%Y-%m-%d")}
        self._save()
        return True

    # ---- replaying ----------------------------------------------------------------
    def lookup(self, text):
        return self.data["shortcuts"].get(key_for(text))

    def replay(self, entry):
        """Do the steps again without Claude. None if one fails, so Claude can take over."""
        import fast_tools
        plan = [{"tool": t, **a} for t, a in entry["steps"]]
        did = fast_tools.call("do", {"steps": plan})
        if did.startswith("ERROR"):
            return None
        if any(t == "play_music" for t, _ in entry["steps"]):     # the song differs each time
            import desktop
            return "♪ " + (desktop.now_playing() or "Spotify")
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
