"""Speech-to-text for VoiceBar, tuned to understand *you*.

- Runs Whisper large-v3-turbo on the GPU (falls back to the CPU if CUDA fails).
- Primes Whisper with the names of the apps on this PC plus your own
  vocabulary.txt, so it spells "CapCut", "Viber", "Discord" right.
- Understands English, Spanish and Romanian ("languages" in config.json): it detects
  which one you're speaking, leans towards the language you used last for short
  phrases, and when two languages are close it transcribes both and keeps the one
  Whisper is more sure of. While you talk, the live transcript is redone in the new
  language as soon as the detection changes its mind.
- Applies corrections.json (things it misheard -> what you meant) after transcribing.
- Learns: when you correct a transcript from the bar's right-click menu, the
  changed words are added to corrections.json and vocabulary.txt automatically.
- Every recording is kept (last 200) in history/ with its transcript, so mistakes
  can be reviewed later.
"""
import difflib
import glob
import json
import os
import re
import sys
import time
import wave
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
        for p in root.rglob("*.lnk") if root.exists() else []:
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


PROMPT_INTRO = {
    "en": ("Voice commands for a Windows PC, e.g. open an app, play music, search the web. ", "Names: "),
    "es": ("Comandos de voz para un PC con Windows, por ejemplo: abre una aplicación, pon música, "
           "busca en internet. ", "Nombres: "),
    "ro": ("Comenzi vocale pentru un PC cu Windows, de exemplu: deschide o aplicație, pune muzică, "
           "caută pe internet. ", "Nume: "),
}


def build_prompt(vocab, apps, lang="en"):
    """Whisper's initial prompt, in the spoken language: a short context sentence plus
    names to spell right."""
    words, seen = [], set()
    for w in vocab + apps:
        if w.lower() not in seen:
            seen.add(w.lower())
            words.append(w)
    intro, label = PROMPT_INTRO.get(lang, PROMPT_INTRO["en"])
    out = intro + label
    for w in words:  # keep it well under Whisper's ~224-token prompt limit
        if len(out) + len(w) + 2 > 700:
            break
        out += w + ", "
    return out.rstrip(", ") + "."


def _is_prompt_echo(text):
    """Whisper sometimes repeats its prompt when it hears silence."""
    t = text.strip().lower()
    bare = t.rstrip(".!?:, ")
    return any(t.startswith(intro[:25].lower()) or bare == label.strip().rstrip(":").lower()
               or t.startswith(label.strip().lower()) for intro, label in PROMPT_INTRO.values())


# ---- corrections -----------------------------------------------------------------
def load_corrections():
    if CORR_FILE.exists():
        try:
            return json.loads(CORR_FILE.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            pass
    return {}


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


# ---- the recogniser ----------------------------------------------------------------
class Recognizer:
    def __init__(self, cfg):
        self.cfg = cfg
        self.languages = [l for l in (cfg.get("languages") or [cfg.get("language") or "en"]) if l]
        self.lang = self.languages[0]   # the language you spoke last (a tie-breaker)
        self.apps = installed_app_names()
        self.model, self.device = self._load()
        self.accurate = None   # the bigger model for some languages (see _load_accurate)
        self.last = None  # (audio_path, text) of the most recent command
        import threading
        self.lock = threading.Lock()
        if self.device == "cuda" and self._accurate_langs():
            threading.Thread(target=self._load_accurate, daemon=True).start()

    # -- a second, more accurate model for languages the fast one hears badly ------------
    def _accurate_langs(self):
        want = self.cfg.get("accurate_languages", ["es", "ro"])
        return [l for l in self.languages if l in want] if self.cfg.get("whisper_model_accurate") else []

    def _load_accurate(self):
        """Whisper large-v3 is much better than turbo at Romanian and Spanish, but slower,
        so it's used only for those. Loads in the background; until it's ready the fast
        model does everything."""
        from faster_whisper import WhisperModel
        name = self.cfg.get("whisper_model_accurate")
        try:
            print(f"Loading the accurate speech model '{name}' for {', '.join(self._accurate_langs())}...")
            m = WhisperModel(name, device="cuda", compute_type="float16")
            m.transcribe(np.zeros(RATE, np.float32), language="ro")
            self.accurate = m
            print("Accurate speech model ready.")
        except Exception as e:
            print(f"Couldn't load '{name}' ({e}); using the fast model for every language.")

    def model_for(self, lang, quick=False):
        """Quick (live-transcript) passes always use the fast model."""
        if not quick and self.accurate is not None and lang in self._accurate_langs():
            return self.accurate
        return self.model

    def _load(self):
        from faster_whisper import WhisperModel
        name = self.cfg.get("whisper_model", "large-v3-turbo")
        if self.cfg.get("whisper_device", "auto") != "cpu":
            try:
                _add_cuda_dlls()
                print(f"Loading speech model '{name}' on the GPU (first run downloads it)...")
                m = WhisperModel(name, device="cuda", compute_type="float16")
                m.transcribe(np.zeros(RATE, np.float32), language="en")  # make sure CUDA works
                return m, "cuda"
            except Exception as e:
                print(f"GPU speech failed ({e}); using the CPU instead.")
        cpu_name = self.cfg.get("whisper_cpu_model", "small")
        if cpu_name.endswith(".en") and self.languages != ["en"]:
            cpu_name = cpu_name[:-3]  # English-only models can't do Spanish or Romanian
        print(f"Loading speech model '{cpu_name}' on the CPU...")
        return WhisperModel(cpu_name, device="cpu", compute_type="int8"), "cpu"

    @staticmethod
    def _clean_audio(audio):
        audio = audio - float(np.mean(audio))           # remove DC offset
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        if 0.001 < peak < 0.5:                           # quiet mic: boost to a good level
            audio = audio * (0.7 / peak)
        return audio.astype(np.float32)

    # -- language ---------------------------------------------------------------------
    def detect(self, audio, prior=None):
        """Scores for each allowed language, best first: [(lang, score), ...].
        The language you spoke last gets a small head start, because detection
        is shaky on two or three words ("Spotify" sounds the same everywhere)."""
        if len(self.languages) == 1:
            return [(self.languages[0], 1.0)]
        _, _, probs = self.model.detect_language(audio=audio, vad_filter=True)
        probs = dict(probs)
        prior = prior or self.lang
        bonus = float(self.cfg.get("language_stickiness", 1.5))
        scores = {l: probs.get(l, 0.0) * (bonus if l == prior else 1.0) for l in self.languages}
        total = sum(scores.values()) or 1.0
        return sorted(((l, v / total) for l, v in scores.items()), key=lambda x: -x[1])

    def _transcribe_in(self, audio, lang, quick=False):
        """(text, confidence) for `audio` transcribed as `lang`."""
        segments, _ = self.model_for(lang, quick).transcribe(
            audio,
            language=lang,
            beam_size=3 if quick else 5,
            best_of=3 if quick else 5,
            temperature=[0.0] if quick else [0.0, 0.2, 0.4],
            initial_prompt=build_prompt(user_vocabulary(), [], lang),  # app names hurt: see build_prompt
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 700, "speech_pad_ms": 300},
            no_speech_threshold=0.6,
        )
        segs = list(segments)
        text = " ".join(x.text.strip() for x in segs).strip()
        conf = (sum(x.avg_logprob for x in segs) / len(segs)) if segs else -9.0
        return ("" if _is_prompt_echo(text) else text), conf

    def raw(self, audio, quick=False):
        """(transcript, language) with no corrections and nothing saved. Thread-safe.
        When two languages are close, both are tried and the one Whisper is more
        confident in wins."""
        audio = self._clean_audio(audio)
        with self.lock:
            ranked = self.detect(audio)
            best, p = ranked[0]
            text, conf = self._transcribe_in(audio, best, quick)
            if (not quick and len(ranked) > 1 and p < float(self.cfg.get("language_sure", 0.8))):
                other = ranked[1][0]
                text2, conf2 = self._transcribe_in(audio, other)
                if conf2 > conf + 0.05 and text2:
                    print(f"(language: {other} beat {best}: {conf2:.2f} vs {conf:.2f})")
                    return text2, other
            return text, best

    def transcribe(self, audio, raw=None):
        """Final transcript with your corrections applied; the recording is kept in
        history/. Pass `raw` ((text, lang)) to reuse an early (speculative) transcript.
        The language is left in self.lang."""
        text, lang = raw if raw is not None else self.raw(audio)
        self.lang = lang
        text = apply_corrections(text, load_corrections())
        self._save(self._clean_audio(audio), text)
        return text

    @staticmethod
    def is_silent(audio, threshold=0.012):
        return len(audio) == 0 or float(np.sqrt(np.mean(np.square(audio)))) < threshold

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
