"""Speech-to-text for VoiceBar, tuned for short spoken commands in several languages.

- Runs VoiceBar's own trained Whisper turbo on the GPU, compressed (int8). When it isn't sure,
  about 1 command in 10, the trained large model hears it too: nearly as accurate as asking
  that one every time, and about four times as quick. (A small model on the CPU if CUDA fails.)
- One pass per command. The slow part of Whisper is "encoding" the sound; writing out the
  words is quick. So the sound is encoded once, and the language check and the transcripts
  in each possible language all reuse that. The window is as long as the command (10 s at
  least) instead of Whisper's usual 30 s, which makes encoding about 7x faster.
- Language ("languages" in config.json): the command is transcribed in every language and
  the best mix of "sounds like this language" and "the words make sense" wins. Detection alone heard casual Romanian as English or Russian.
- A second, small model on the processor steps in when a game keeps the graphics card busy, and
  goes first on PCs without one. It's believed only when it's sure, or knows the command.
- While you talk, each live transcript re-hears everything, so a language it got wrong at
  first is corrected, including the words already shown.
- App names are NOT given to Whisper as hints: a long list made every test worse.
- Applies corrections.json (things it misheard -> what you meant) after transcribing.
- Learns: when you correct a transcript from the bar's right-click menu, the
  changed words are added to corrections.json and vocabulary.txt automatically.
- Every recording is kept (last 200) in history/ with its transcript, so mistakes
  can be reviewed later.
"""
import difflib
import glob
import json
import math
import os
import re
import sys
import time
import wave
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
VOCAB_FILE = HERE / "vocabulary.txt"
CORR_FILE = HERE / "corrections.json"
HISTORY = HERE / "history"
RATE = 16000


# ---- GPU libraries (installed as pip packages inside .venv) -----------------
def _add_cuda_dlls():
    venv = Path(sys.executable).resolve().parent.parent
    for d in glob.glob(str(venv / "Lib" / "site-packages" / "nvidia" / "*" / "bin")):
        try:
            os.add_dll_directory(d)
        except OSError:
            pass
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


# ---- vocabulary ----------------------------------------------------------------
def installed_app_names(limit=120):
    """Names of the shortcuts on the Desktop and in the Start menu."""
    roots = [
        Path(os.environ.get("USERPROFILE", "")) / "Desktop",
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
    ]
    skip = re.compile(r"uninstall|readme|help|documentation|license|website|release notes|"
                      r"manual|support|settings|\bfaq\b", re.I)
    names = []
    for root in roots:
        for p in (f for f in root.rglob("*") if f.suffix.lower() in (".lnk", ".url")) if root.exists() else []:
            n = p.stem.strip()
            if not skip.search(n) and 2 <= len(n) <= 40 and n not in names:
                names.append(n)
    return names[:limit]


def user_vocabulary():
    if not VOCAB_FILE.exists():
        VOCAB_FILE.write_text(
            "# Words and names VoiceBar should recognise, one per line.\n"
            "# Put the ones you say most at the top. Lines starting with # are ignored.\n",
            encoding="utf-8")
    return [l.strip() for l in VOCAB_FILE.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]


# Names people ask for that sound like something else ("the weekend", "scissor", "blocks fruits").
COMMON = ["The Weeknd", "SZA", "Doja Cat", "Playboi Carti", "Travis Scott", "Kendrick Lamar", "Kanye West", "XXXTentacion",
          "Juice WRLD", "21 Savage", "Metro Boomin", "Billie Eilish", "Bad Bunny", "Dua Lipa", "Tame Impala",
          "Inna", "Smiley", "Stromae", "Blox Fruits", "MrBeast", "Roblox", "Fortnite", "Valorant", "Counter-Strike 2",
          "Euro Truck Simulator 2", "Elden Ring", "Baldur's Gate 3", "CapCut", "Discord", "Opera GX", "Notepad", "WhatsApp"]
ARTISTS_FILE = HISTORY / "artists.json"     # who you listened to lately, only on this PC
HINTS = {"at": 0.0, "names": []}


def remember_artist(playing):
    """`playing` is Spotify's "Artist - Song"; keeps the last 12 artists."""
    artist = (playing or "").split(" - ")[0].split(",")[0].strip()
    if " - " not in (playing or "") or not 1 < len(artist) <= 30:
        return
    try:
        old = json.loads(ARTISTS_FILE.read_text(encoding="utf-8")) if ARTISTS_FILE.exists() else []
        if old[:1] != [artist]:
            HISTORY.mkdir(exist_ok=True)
            ARTISTS_FILE.write_text(json.dumps([artist] + [a for a in old if a != artist][:11], ensure_ascii=False), encoding="utf-8")
            HINTS["at"] = 0.0
    except (OSError, ValueError):
        pass


def name_hints(limit=40):
    """Your own words, artists you play, games you have, then popular names."""
    if time.time() - HINTS["at"] > 600:
        names = user_vocabulary()[:14]
        try:
            names += json.loads(ARTISTS_FILE.read_text(encoding="utf-8")) if ARTISTS_FILE.exists() else []
        except (OSError, ValueError):
            pass
        try:
            from intents import steam_games
            names += [re.sub(r"[™®©]", "", g).strip() for g in steam_games() if len(g) <= 30][:10]
        except Exception:
            pass
        out = {}
        for n in names + COMMON:
            out.setdefault(n.lower(), n)
        HINTS.update(at=time.time(), names=list(out.values())[:limit])
    return HINTS["names"]


def build_prompt(names):
    """Names as a spelling hint."""
    return ", ".join(names) + "." if names else None


# What Whisper invents when it hears only noise (it learned them from video subtitles).
PHANTOM = re.compile(r"^\W*(?:thank(?:s| you)(?: so much| very much)? for watching|"
                     r"(?:să )?vă mulțumi(?:m|t) pentru vizionare|mulțumesc pentru vizionare|"
                     r"gracias por ver(?: el v[ií]deo)?|subt[ií]tulos (?:realizados )?por .*|"
                     r"(?:please )?(?:like and )?subscribe.*|[\s.…♪]*)\W*$", re.I)


# ---- corrections -----------------------------------------------------------------
def load_corrections():
    if CORR_FILE.exists():
        try:
            return json.loads(CORR_FILE.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            pass
    return {}


# Things Whisper keeps writing for casual commands, found by testing (Romanian spells English
# words by ear). Only where the wrong version makes no sense as a command.
FIXES = {
    "ro": [(r"\bpot spune(?:-o)?(?= (?:pe )?\w+(?: \w+)?\W*$)", "poți să pornești"),
           (r"\b(?:schip|scip|skipp)\b", "skip"),
           (r"\b(din|de pe|pe|deschi\w*|porne\w*|închide\w*)( |-)(?:st[aei]m|steem)(?:-?(ul))?\b",
            lambda m: f"{m[1]}{m[2]}Steam" + ("-ul" if m[3] else "")),
           (r"\bporne[sșş]te[- ]?mii\b", "pornește-mi"), (r"\bdeschide[- ]?mii\b", "deschide-mi"),
           (r"\byoutube\.com (?=s[aă]\b)", "YouTube cum "),
           (r"\bcap ?cot\b", "CapCut"), (r"\bopera gi[xc]s?\b", "Opera GX"),
           (r"\bGK ?5\b", "GTA 5"), (r"\b(fac(?:i|e|em)?|rețetă de) plătite\b", r"\1 clătite")],
    "es": [(r"\bforni?te\b", "Fortnite"), (r"\broglox\b", "Roblox"), (r"\bcap ?cot\b", "CapCut")],
    "fr": [(r"^(\W*)(?:mais|met|m'est|nait|mes)(?= (?:la|le|l'|de la|du|les|une?|en pause|pause|plus fort|moins fort)\b)", r"\1Mets"),
           (r"\bmontre(?= (?:un peu )?le (?:volume|son)\b)", "monte"), (r"\bcouples? sont\b", "coupe le son"),
           (r"\bdiscords\b", "Discord"), (r"\bbloc notes?\b", "Bloc-notes")],
    "en": [(r"^(\W*(?:(?:yo|hey|ok|okay|please|can you|could you)\W+)*)(?:right|rite)(?= .+ (?:in|on) (?:notepad|word|discord|docs|google docs)\b)", r"\1write"),
           (r"^(\W*(?:(?:yo|hey|ok|okay|please|can you|could you)\W+)*)right(?= (?:a|an|the) (?:message|note|text|e-?mail|letter|list)\b)", r"\1write"),
           (r"^(\W*)(?:cue|que) (?=up\b)", r"\1Queue "),
           (r"\b(?:4|four) nights?\b(?= montage| video| clip|$)", "Fortnite"), (r"\bcupcut\b", "CapCut")],
}


def fix_common(text, lang):
    for rx, to in FIXES.get(lang, ()):
        text = re.sub(rx, to, text, flags=re.I)
    return text


def apply_corrections(text, corr):
    # longest first, whole words/phrases, case-insensitive
    for wrong in sorted(corr, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", corr[wrong], text, flags=re.I)
    return text


def learn(heard, meant):
    """Remember how `heard` should have been `meant`: store the changed phrases as
    corrections and add new words to vocabulary.txt. Returns what was learned."""
    a, b = heard.split(), meant.split()
    corr = load_corrections()
    learned = []
    ops = difflib.SequenceMatcher(a=[w.lower().strip(".,!?") for w in a],
                                  b=[w.lower().strip(".,!?") for w in b]).get_opcodes()
    for k, (op, i1, i2, j1, j2) in enumerate(ops):
        # A single changed word ("like" -> "Liked") is too risky to replace everywhere,
        # so learn it together with a neighbouring word ("like songs" -> "Liked Songs").
        if op in ("replace", "delete") and i2 - i1 == 1:
            nxt = ops[k + 1] if k + 1 < len(ops) else None
            prv = ops[k - 1] if k > 0 else None
            if nxt and nxt[0] == "equal":
                i2, j2 = i2 + 1, j2 + 1
            elif prv and prv[0] == "equal":
                i1, j1 = i1 - 1, j1 - 1
        if op in ("replace", "delete") and i2 > i1:
            wrong = " ".join(a[i1:i2]).strip(".,!?")
            right = " ".join(b[j1:j2]).strip(".,!?")
            if wrong and wrong.lower() != right.lower():
                corr[wrong.lower()] = right
                learned.append(f'"{wrong}" -> "{right}"')
        if op in ("replace", "insert"):
            vocab = user_vocabulary()
            for w in b[j1:j2]:
                w = w.strip(".,!?")
                if len(w) > 2 and w.lower() not in {v.lower() for v in vocab}:
                    with VOCAB_FILE.open("a", encoding="utf-8") as f:
                        f.write(w + "\n")
    CORR_FILE.write_text(json.dumps(corr, indent=2, ensure_ascii=False), encoding="utf-8")
    return learned


def _free_memory():
    """Free RAM in bytes."""
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                    ("total", "free", "page", "page_free", "virtual", "virtual_free", "ext")]
    s = Status(ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return s.free


# ---- the recogniser ----------------------------------------------------------------
# the same few letters or words at least five times in a row
LOOP = re.compile(r"(\w[^\n]{1,40}?)(?:[\s,.!?-]*\1){4,}", re.I)


class Recognizer:
    WORDS = 8.0        # weight of "the words make sense" against "sounds like this language"
    DOUBT = -0.4       # confidence below this: listen again with a longer window
    MIN_WINDOW = 1000  # shortest window to encode, in 10 ms frames
    QUICK_WINDOW = 700 # the same for VoiceBar's own small model on the processor: a quarter faster...
    QUICK_DOUBT = -0.15  # ...and below this confidence it listens again with the usual window
    PATIENCE = 0.7     # seconds the graphics card gets before the processor starts too
    SURE = -0.2        # the small model's confidence that is enough on its own (4% wrong words)
    SURE_ASK = -0.1    # the same on PCs without a card: our turbo hears a fifth of the commands again, 321 of 373 right instead of 310
    SURE_KNOWN = -0.4  # ... when what it heard is a command VoiceBar knows by heart
    SURE_TURBO = -0.05 # below this confidence turbo asks the large model, if there's room for it on the card
    AT_MOST = 4.0      # after this many seconds the processor's answer has to do
    names = False      # hint the names in name_hints()? Too slow on the processor
    helper = None      # the small model on the processor (a Recognizer of its own)
    second = None      # the large model on the graphics card, next to turbo (also a Recognizer)
    second_rests = 0   # don't ask it before this time: the card is busy with a game
    name = None        # the main model's name
    known = staticmethod(lambda text, lang: False)

    def __init__(self, cfg):
        self.cfg = cfg
        self.languages = [l for l in (cfg.get("languages") or [cfg.get("language") or "en"]) if l]
        self.lang = self.languages[0]   # the language you spoke last
        self.last = None  # (audio_path, text) of the most recent command
        import threading
        self.lock = threading.Lock()
        self.card, self.card_slow = None, False      # the read running on the graphics card
        self.model, self.device = self._load()

    def _load(self):
        """The best model that's already on this PC. self.better is set to (model, device) if
        this PC can do better once something is downloaded: see upgrade()."""
        import packs
        asked, old_turbo = self.cfg.get("speech_model", "large-v3"), "large-v3-turbo"
        best, turbo = packs.ours(asked), packs.ours(old_turbo)       # trained by us; the old ones do until they're here
        small = packs.small(self.cfg, self.languages)
        self.better = None
        gpu = self.cfg.get("whisper_device", "auto") != "cpu" and packs.nvidia_memory() >= 3500
        if gpu and packs.gpu_libraries():
            for name in dict.fromkeys((best, asked, turbo, old_turbo, small)):
                path = packs.local(name)
                if path:
                    try:
                        self._use(self._open(path, "cuda"))
                        self.name = name
                        print(f"Speech model '{name}' is on the graphics card.")
                        self.better = None if name == best else (best, "cuda")
                        return self.model, "cuda"
                    except Exception as e:
                        print(f"GPU speech failed ({e}); using the processor instead.")
                        gpu = False
                        break
        # "Too slow for turbo" was measured once, perhaps at a busy moment: try again after two weeks.
        slow = self.cfg.get("cpu_turbo") is False and time.time() - self.cfg.get("cpu_turbo_checked", 9e9) < 14 * 86400
        self.better = (best, "cuda") if gpu else None if slow else (turbo, "cpu")
        first = next((n for n in (turbo, old_turbo) if packs.local(n)), small) if self.cfg.get("cpu_turbo") else small
        names = list(dict.fromkeys((first, small, "voicebar-small", "small")))
        for name in names:
            try:
                self._use(self._open(packs.ensure(name), "cpu"))
                break
            except Exception as e:               # a damaged file, no memory for turbo, offline...
                print(f"Speech model '{name}' doesn't work here: {e}")
                if not isinstance(e, MemoryError):
                    packs.distrust(name)
                if name == names[-1]:
                    raise
        print(f"Speech model '{name}' is on the processor.")
        if name == turbo and not gpu:
            self.better = None
        return self.model, "cpu"

    def _open(self, path, device):
        """Load a model and try it once, so a broken setup shows here and not on a command."""
        import ctranslate2
        from faster_whisper import WhisperModel
        if device == "cuda":
            _add_cuda_dlls()
        can = ctranslate2.get_supported_compute_types(device)        # older cards can't do half precision
        kind = next((k for k in ("int8_float16", "int8_float32", "float32") if k in can), "default") if device == "cuda" else "int8"
        model = WhisperModel(path, device=device, compute_type=kind,
                             cpu_threads=max(4, min(8, (os.cpu_count() or 8) // 2)))
        model.quick = device == "cpu" and os.path.basename(str(path)) == "voicebar-small"
        trial = Recognizer.__new__(Recognizer)
        trial.languages, trial.lang = self.languages, self.lang
        trial._use(model)
        trial._read(np.zeros((model.model.n_mels, 100), np.float32), self.MIN_WINDOW)
        blank, times = np.zeros((1, model.model.n_mels, self.MIN_WINDOW), np.float32), []
        for _ in range(3 if device == "cpu" else 1):     # the slow part, for upgrade() to judge this PC by
            t = time.time()
            model.model.encode(ctranslate2.StorageView.from_array(blank))
            times.append(time.time() - t)
        self.trial_seconds = min(times)
        return model

    def upgrade(self, progress=None):
        """Download what self.better needs, then switch to it between two commands.
        Returns the model's name, or None if this PC is too slow for it."""
        import packs
        name, device = self.better
        if device == "cuda":
            packs.install_gpu_libraries()
        path = packs.ensure(name, progress)
        model = self._open(path, device)
        if device == "cpu" and self.trial_seconds > 2.2:        # + ~0.4 s to write it out
            self.better = None
            return None
        with self.lock:
            self._use(model)
            self.device, self.better, self.name = device, None, os.path.basename(str(path))
        return name

    def add_second(self, progress=None):
        """Get the large model next to turbo, if this graphics card has room for both. True if it did."""
        import packs
        if self.second or self.device != "cuda" or self.name != "voicebar-turbo" or self.cfg.get("second_opinion", True) is False:
            return False
        if packs.nvidia_memory() < 7500:
            return False
        path = packs.ensure("voicebar-large", progress)
        if packs.nvidia_memory("free") < 3500:           # a game is using it: next time
            return False
        s = Recognizer.__new__(Recognizer)
        s.cfg, s.languages, s.lang, s.device = self.cfg, self.languages, self.lang, "cuda"
        s._use(s._open(path, "cuda"))
        self.second = s
        return True

    def _ask_second(self, work):
        """work(large model), or None if there isn't one or the card is too busy for it."""
        s = self.second
        if s is None or time.time() < self.second_rests:
            return None
        s.languages, s.lang, t = self.languages, self.lang, time.time()
        try:
            out = work(s)
        except Exception as e:                           # no video memory left, for example
            print(f"(second opinion: {e})")
            self.second_rests = time.time() + 600
            return None
        if time.time() - t > 1.5:
            self.second_rests = time.time() + 120
        return out

    def newer_small(self):
        """A copy from before 1.4 has the original small model: get ours and use that instead.
        True if it changed something."""
        import packs
        if packs.small(self.cfg, self.languages) != "small":
            return False
        path = packs.ensure("voicebar-small")
        if not packs.local("voicebar-small"):
            return False
        who = self if self.device == "cpu" and not self.cfg.get("cpu_turbo") else self.helper
        if who:
            model = self._open(path, "cpu")
            with who.lock:
                who._use(model)
        return True

    def speaks(self, languages):
        """Can the loaded models hear these languages? English-only ones hear just English."""
        return languages == ["en"] or all(x.model.model.is_multilingual for x in (self, self.helper) if x)

    def set_languages(self, languages):
        """Slow if an English-only model has to be replaced: call it from a thread then."""
        import packs
        if not self.speaks(languages):
            path = packs.ensure(packs.small(self.cfg, languages))
            for x in (self, self.helper):
                if x and not x.model.model.is_multilingual:
                    model = self._open(path, x.device)
                    with x.lock:
                        x._use(model)
        self.languages = list(languages)
        if self.lang not in languages:
            self.lang = languages[0]

    def add_helper(self):
        """Load the small model on the processor next to the main one. False if there's no point."""
        import packs
        small = packs.small(self.cfg, self.languages)
        if self.helper or self.device == "cpu" and not self.cfg.get("cpu_turbo"):
            return False                             # the small one is the main one already
        if self.cfg.get("cpu_helper", True) is False:
            return False
        if (os.cpu_count() or 1) < 4 or _free_memory() < (3e9 if self.device == "cuda" else 1.2e9):
            if self.device == "cpu":                 # no room for both, and turbo alone is slow
                model = self._open(packs.ensure(small), "cpu")
                with self.lock:
                    self._use(model)
            return False
        h = Recognizer.__new__(Recognizer)
        h.cfg, h.languages, h.lang, h.device = self.cfg, self.languages, self.lang, "cpu"
        import threading
        h.lock = threading.Lock()
        h._use(h._open(packs.ensure(small), "cpu"))
        self.helper = h
        return True

    def _use(self, model):
        from faster_whisper.vad import VadOptions
        self.model, self.tok = model, {}
        self.names = model.model.device == "cuda"
        self.vad = VadOptions(min_silence_duration_ms=700, speech_pad_ms=300)

    @staticmethod
    def _clean_audio(audio):
        if not len(audio):
            return np.zeros(0, np.float32)
        audio = audio - float(np.mean(audio))           # remove DC offset
        peak = float(np.max(np.abs(audio)))
        if 0.001 < peak < 0.5:                           # quiet mic: boost to a good level
            audio = audio * (0.7 / peak)
        return audio.astype(np.float32)

    def _tokenizer(self, lang):
        if lang not in self.tok:
            from faster_whisper.tokenizer import Tokenizer
            self.tok[lang] = Tokenizer(self.model.hf_tokenizer, self.model.model.is_multilingual,
                                       task="transcribe", language=lang)
        return self.tok[lang]

    def _decode(self, enc, langs, hint, frames=3000):
        """{lang: (text, confidence, chance it's not speech)}, all languages in one batch.
        `frames`: how long the speech is, in 10 ms steps; nobody says more than 16 pieces of text
        a second, and one language stuck in a loop would keep all of them waiting."""
        import ctranslate2
        from faster_whisper.transcribe import get_suppressed_tokens
        prompts = []
        for l in langs:
            t = self._tokenizer(l)
            prompts.append(self.model.get_prompt(t, t.encode(" " + hint) if hint else [],
                                                 without_timestamps=True))
        if len(langs) > 1:
            one = np.array(enc.to_device(ctranslate2.Device.cpu))
            enc = ctranslate2.StorageView.from_array(np.repeat(one, len(langs), axis=0))
        results = self.model.model.generate(
            enc, prompts, beam_size=1, return_scores=True, return_no_speech_prob=True,
            max_length=min(self.model.max_length, max(map(len, prompts)) + 24 + frames * 16 // 100),
            suppress_tokens=get_suppressed_tokens(self._tokenizer(langs[0]), [-1]))
        out = {}
        for l, r in zip(langs, results):
            ids = r.sequences_ids[0]
            text = self._tokenizer(l).decode(ids).strip()
            conf = r.scores[0] * len(ids) / (len(ids) + 1) if text else -9.0
            if LOOP.search(text):
                conf -= 3.0                  # it's always very sure of a repetition
            out[l] = (text, conf, r.no_speech_prob)
        return out

    def _read(self, feats, window, hint=None, names=None):
        """(language, (text, confidence, silence)): encode once, then pick the language.
        `names`: a longer hint for English only; it made short Romanian commands worse."""
        from faster_whisper.audio import pad_or_trim
        enc = self.model.encode(pad_or_trim(feats, window))
        if len(self.languages) == 1:
            p = {self.languages[0]: 1.0}
        else:
            probs = {t[2:-2]: v for t, v in self.model.model.detect_language(enc)[0]}
            p = {l: max(probs.get(l, 0.0), 1e-6) for l in self.languages}
        total = sum(p.values())
        # Always all languages: it costs ~15% more than one, and even a "99% sure" detection
        # was wrong on some short Romanian commands.
        heard = self._decode(enc, self.languages, names if names and self.languages == ["en"] else hint, feats.shape[-1])
        best = max(heard, key=lambda l: math.log(p[l] / total) + self.WORDS * heard[l][1])
        if names and best == "en" and len(self.languages) > 1:
            again = self._decode(enc, ["en"], names, feats.shape[-1])["en"]
            if again[0] and again[1] > heard["en"][1] - 0.3:
                return best, again
        return best, heard[best]

    def _hear(self, audio, live=False):
        """(text, language) of clean audio. `live`: one quick read only, for the text shown
        while you talk; self.final says whether that read is good enough to use as it is."""
        self.final, self.conf = True, -9.0
        from faster_whisper.vad import collect_chunks, get_speech_timestamps
        speech = get_speech_timestamps(audio, self.vad)
        if not speech:
            return "", self.lang
        whole, audio = audio, np.concatenate(collect_chunks(audio, speech)[0], axis=0)
        feats = self.model.feature_extractor(audio)[:, :-1]
        n = feats.shape[-1]
        if n > 2800:                                     # nearly 30 s or longer: the usual way
            return self._careful(audio, None)            # turbo is as good as the large one at these
        window = min(3000, max(self.MIN_WINDOW, -(-(n + 200) // 100) * 100))
        words, more = build_prompt(user_vocabulary()[:12]), build_prompt(name_hints()) if self.names else None
        short = min(window, max(self.QUICK_WINDOW, -(-(n + 100) // 50) * 50)) if getattr(self.model, "quick", False) else window
        best, (text, conf, silence) = self._read(feats, short, words, more)
        if short < window and conf < self.QUICK_DOUBT:
            again = self._read(feats, window, words, more)
            if again[1][1] > conf:
                best, (text, conf, silence) = again
        self.conf = conf
        if live:
            self.final = bool(text) and conf >= (self.SURE_TURBO if self.second else self.DOUBT)
            return ("" if PHANTOM.match(text) else text), best
        if conf < self.SURE_TURBO:
            other = self._ask_second(lambda s: s._hear(whole))
            if other and (other[0] or conf < self.DOUBT):
                return other
        if conf < self.DOUBT and window < 2000:          # doubtful: listen again, longer window, no hint
            again = self._read(feats, 2000)
            if again[1][1] > conf:
                best, (text, conf, silence) = again
        raw = text.encode()
        if text and (conf < -1.0 or len(raw) / len(zlib.compress(raw)) > 2.4):  # unsure or looping
            return self._careful(audio, best)
        if PHANTOM.match(text) or (silence > 0.6 and conf < -0.7):
            text = ""
        return text, best

    def _careful(self, audio, lang):
        """Whisper's slower standard procedure, for long or hard recordings."""
        if lang is None:
            _, _, probs = self.model.detect_language(audio=audio)
            probs = dict(probs)
            lang = max(self.languages, key=lambda l: probs.get(l, 0.0))
        segs, _ = self.model.transcribe(audio, language=lang, beam_size=5, temperature=[0.0, 0.2, 0.4],
                                        condition_on_previous_text=False, without_timestamps=True)
        text = " ".join(x.text.strip() for x in segs).strip()
        return ("" if PHANTOM.match(text) else text), lang

    def raw(self, audio, live=False):
        """(transcript, language) with no corrections and nothing saved. Thread-safe."""
        audio = self._clean_audio(audio)
        if self.helper is None or len(audio) > 28 * RATE:        # long: once, by the best model
            with self.lock:
                return self._hear(audio, live)
        return self._race(audio, live) if self.device == "cuda" else self._small_first(audio, live)

    def _ask_helper(self, audio):
        """(text, language, good enough?) from the small model."""
        h = self.helper
        with h.lock:
            h.languages, h.lang = self.languages, self.lang
            text, lang = h._hear(audio, live=True)
            conf = h.conf
        return text, lang, bool(text) and (conf >= (self.SURE if self.device == "cuda" else self.SURE_ASK) or conf >= self.SURE_KNOWN and self.known(text, lang))

    def _small_first(self, audio, live):
        """No graphics card: the big model only when the small one isn't sure."""
        text, lang, good = self._ask_helper(audio)
        if good or live or (not text and self.helper.conf == -9.0):      # -9: nobody spoke
            self.final = good or not live
            return text, lang
        with self.lock:
            return self._hear(audio)

    def _on_card(self, work):
        """Run work() on the graphics card in the background; None if it's still busy. The card
        can't be interrupted, so while a game holds it up the processor carries on alone."""
        import threading
        if self.card and not self.card["done"].is_set():
            return None
        job = {"done": threading.Event(), "out": None}

        def run():
            t = time.time()
            try:
                with self.lock:
                    job["out"] = work()
                self.card_slow = time.time() - t > 1.2
            except Exception as e:                  # e.g. no video memory left
                print(f"(graphics card: {e})")
                self.card_slow = True
            finally:
                job["done"].set()
        self.card = job
        threading.Thread(target=run, daemon=True).start()
        return job

    def wake(self):
        """Called when you start talking: gets the model back into video memory if a game pushed
        it out, and shows whether the card is quick right now."""
        if self.device == "cuda" and self.helper:
            import ctranslate2
            blank = np.zeros((1, self.model.model.n_mels, self.MIN_WINDOW), np.float32)
            self._on_card(lambda: self.model.model.encode(ctranslate2.StorageView.from_array(blank)) and None)

    def _race(self, audio, live):
        """The graphics card first; the processor joins when the card is slow."""
        t0 = time.time()
        if live and self.card_slow:                 # keep the card free for the real thing
            text, lang, self.final = self._ask_helper(audio)
            return text, lang
        job = self._on_card(lambda: (self._hear(audio, live), self.final))
        if job and job["done"].wait(self.PATIENCE if not self.card_slow else 0.05) and job["out"]:
            out, self.final = job["out"]
            return out
        text, lang, good = self._ask_helper(audio)
        while not good and time.time() - t0 < self.AT_MOST:       # not sure: give the card more time
            job = job or self._on_card(lambda: (self._hear(audio, live), self.final))
            if job is None:
                time.sleep(0.05)
            elif job["done"].wait(0.05):
                break
        if job and job["done"].is_set() and job["out"]:
            out, self.final = job["out"]
            return out
        self.final = good or not live
        return text, lang

    def transcribe(self, audio, raw=None):
        """Final transcript with your corrections applied; the recording is kept in
        history/. Pass `raw` ((text, lang)) to reuse an early (speculative) transcript.
        The language is left in self.lang."""
        text, lang = raw if raw is not None else self.raw(audio)
        self.lang = lang
        text = apply_corrections(fix_common(text, lang), load_corrections())
        self._save(self._clean_audio(audio), text)
        return text

    @staticmethod
    def is_silent(audio, threshold=0.012):
        return len(audio) == 0 or float(np.sqrt(np.mean(np.square(audio)))) < threshold

    @classmethod
    def nothing_new(cls, audio, voice=0.015):
        """Was nothing said here? A short word after a pause hardly changes the average loudness,
        so this looks for 0.15 s of voice; a click of the mouse or a key is shorter."""
        k = RATE // 20
        parts = audio[:len(audio) // k * k].reshape(-1, k)
        return cls.is_silent(audio) and int((np.sqrt(np.mean(np.square(parts), axis=1)) > voice).sum()) < 3

    def _save(self, audio, text):
        try:
            HISTORY.mkdir(exist_ok=True)
            stem = time.strftime("%Y%m%d-%H%M%S")
            path = HISTORY / f"{stem}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
                w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
            (HISTORY / f"{stem}.txt").write_text(text, encoding="utf-8")
            self.last = (path, text)
            olds = sorted(HISTORY.glob("*.wav"))[:-200]
            for o in olds:
                o.unlink(missing_ok=True)
                o.with_suffix(".txt").unlink(missing_ok=True)
        except OSError:
            pass
