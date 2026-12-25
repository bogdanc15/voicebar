"""Speech models and GPU libraries: small things first, big things in the background.

VoiceBar starts with whatever speech model is already here, so a new install works after a
few minutes. The best one for this PC is then downloaded while you use it (it carries on
where it stopped if the PC is switched off) and takes over by itself. Every file is checked
against its known SHA-256 before use.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODELS = HERE / "models"
NO_WINDOW = 0x08000000

# "ours": 8-bit copies made with tools/shrink_model.py, half the size of the originals with the
# same results, on this project's own "models-1" release. "theirs": the originals, if ours can't be had.
PACKS = {
    "large-v3": {
        "ours": {"model.bin": (1556722647, "8c21a08625c85b6b427f84c9baca15257733e98452eab850a895beb51f5fa0ce")},
        "ours_more": ["config.json", "tokenizer.json", "vocabulary.json", "preprocessor_config.json"],
        "theirs": "Systran/faster-whisper-large-v3", "theirs_size": 3087000000},
    "large-v3-turbo": {
        "ours": {"model.bin": (819451001, "f7dba4a56b0d641cf19b04e35e7cccddf1566fe67b8f3a4d6486c6639cc787f7")},
        "ours_more": ["config.json", "tokenizer.json", "vocabulary.json", "preprocessor_config.json"],
        "theirs": "mobiuslabsgmbh/faster-whisper-large-v3-turbo", "theirs_size": 1618000000},
    # "large-v3" after the same lessons: turbo's second opinion on graphics cards with room for both.
    "voicebar-large": {
        "ours": {"model.bin": (1551326177, "ac120c4b5952b9527783f470afa01bb51501a0a16d52033315e7591cdda51b18")},
        "ours_more": ["config.json", "tokenizer.json", "vocabulary.json", "preprocessor_config.json"],
        "theirs": "", "theirs_size": 0},
    # "large-v3-turbo" after the same lessons as below: better on commands than large-v3, and half its size.
    "voicebar-turbo": {
        "ours": {"model.bin": (814054531, "0c9e4183e19565c9581fe88979a80e6134c7e5f1278cec6cda46e9e078cc2c66")},
        "ours_more": ["config.json", "tokenizer.json", "vocabulary.json", "preprocessor_config.json"],
        "theirs": "", "theirs_size": 0},
    # "small" after extra lessons in spoken commands (Romanian, French, Spanish, English), 8-bit.
    "voicebar-small": {
        "ours": {"model.bin": (244612629, "e6a0d0d5d283057f04ab27cd90fdf4b96bd47920ca58cfa3a5fca5ef7b0c0ff7")},
        "ours_more": ["config.json", "tokenizer.json", "vocabulary.json"],
        "theirs": "", "theirs_size": 0},
    "small": {
        "ours": {}, "ours_more": [],
        "theirs": "Systran/faster-whisper-small", "theirs_size": 483546902,
        "theirs_files": {"model.bin": (483546902, "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
                         "config.json": None, "tokenizer.json": None, "vocabulary.txt": None}},
}

# Models we've trained further ourselves, and what they take over from.
OURS = {"large-v3": "voicebar-turbo", "large-v3-turbo": "voicebar-turbo", "small": "voicebar-small"}


def ours(name):
    """Our own trained version of speech model `name`, if there is one."""
    return OURS.get(name, name)


def local(name):
    """Something WhisperModel can load without the internet, or None."""
    folder = MODELS / name
    if (folder / "ready").exists():
        return str(folder)
    if os.path.isdir(name):
        return name
    try:
        from faster_whisper.utils import download_model
        return download_model(name, local_files_only=True)
    except Exception:
        return None


def small(cfg, languages):
    """The small model to use on the processor: ours if it's here, else the original if that is."""
    name = cfg.get("whisper_cpu_model", "small")
    if name.endswith(".en") and languages != ["en"]:
        name = name[:-3]                     # English-only models can't do Spanish or Romanian
    if name != "small":
        return name                          # someone chose their own
    return "voicebar-small" if local("voicebar-small") or not local("small") else "small"


def _fetch(url, dest, size=None, sha=None, progress=None):
    """Download to dest, carrying on from a half-finished .part file; check the SHA-256."""
    if dest.exists():
        return
    part = dest.with_name(dest.name + ".part")
    for attempt in range(6):
        have = part.stat().st_size if part.exists() and size else 0
        if size and have >= size:
            break
        req = urllib.request.Request(url, headers={"User-Agent": "VoiceBar", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                if have and r.status != 206:
                    have = 0
                due = have + int(r.headers.get("Content-Length") or 0)
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        block = r.read(1 << 18)
                        if not block:
                            break
                        f.write(block)
                        have += len(block)
                        if progress:
                            progress(have)
            if have < max(due, size or 0):       # closed early, without an error
                raise ConnectionError(f"only {have} bytes of {dest.name} arrived")
            break
        except urllib.error.HTTPError as e:
            if e.code != 416:
                raise
            break
        except OSError:                          # connection dropped: carry on from here
            if attempt == 5:
                raise
            time.sleep(2 * (attempt + 1))
    if sha:
        h = hashlib.sha256()
        with open(part, "rb") as f:
            while block := f.read(1 << 20):
                h.update(block)
        if h.hexdigest() != sha:
            part.unlink()
            raise OSError(f"{dest.name} arrived damaged")
    part.replace(dest)


def distrust(name):
    """Pack `name` won't open: throw away what may be damaged, so ensure() gets it again."""
    folder = MODELS / name
    if name not in PACKS or not (folder / "ready").exists():
        return
    (folder / "ready").unlink()
    for f in folder.iterdir():
        size, sha = (PACKS[name]["ours"].get(f.name) or PACKS[name].get("theirs_files", {}).get(f.name) or (None, None))
        if sha:
            h = hashlib.sha256()
            with open(f, "rb") as data:
                while block := data.read(1 << 20):
                    h.update(block)
            if h.hexdigest() == sha:
                continue
        f.unlink(missing_ok=True)


def ensure(name, progress=None):
    """Make sure speech model `name` is on this PC; returns what to load."""
    found = local(name)
    if found or name not in PACKS:
        return found or name
    pack, folder = PACKS[name], MODELS / name
    folder.mkdir(parents=True, exist_ok=True)
    share = lambda total: (lambda have: progress and progress(min(1.0, have / total)))
    try:
        if not pack["ours"]:
            raise FileNotFoundError
        repo = json.loads((HERE / "app.json").read_text(encoding="utf-8-sig"))["repo"]
        base = f"https://github.com/{repo}/releases/download/models-1/{name}."
        for f in pack["ours_more"]:
            _fetch(base + f, folder / f)
        for f, (size, sha) in pack["ours"].items():
            _fetch(base + f, folder / f, size, sha, share(size))
    except (urllib.error.HTTPError, FileNotFoundError):
        if name == "voicebar-small":
            return ensure("small", progress)
        if name == "voicebar-turbo":
            if local("large-v3") or local("large-v3-turbo"):
                raise                            # keep using that one, and try again later
            return ensure("large-v3-turbo", progress)
        if not pack["theirs"]:
            raise
        if "theirs_files" not in pack:
            from faster_whisper.utils import download_model
            return download_model(name)
        base = f"https://huggingface.co/{pack['theirs']}/resolve/main/"
        for f, check in pack["theirs_files"].items():
            size, sha = check or (None, None)
            _fetch(base + f, folder / f, size, sha, share(size) if size else None)
    (folder / "ready").write_text("ok")
    return str(folder)


def nvidia_memory(what="total"):
    """Video memory of the NVIDIA card in MB ("total" or "free"), 0 without one."""
    try:
        out = subprocess.run(["nvidia-smi", f"--query-gpu=memory.{what}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW).stdout
        return max((int(x) for x in out.split() if x.isdigit()), default=0)
    except (OSError, subprocess.SubprocessError):
        return 0


def gpu_libraries():
    """Are the NVIDIA libraries in place?"""
    base = Path(sys.executable).resolve().parent.parent / "Lib" / "site-packages" / "nvidia"
    return (base / "cublas" / "bin").is_dir() and (base / "cudnn" / "bin").is_dir()


def install_gpu_libraries():
    if gpu_libraries():
        return
    py, uv = HERE / ".venv" / "Scripts" / "python.exe", HERE / "uv.exe"
    cmd = ([str(uv), "pip", "install", "--python", str(py)] if uv.exists() else [str(py), "-m", "pip", "install", "--quiet"])
    subprocess.run(cmd + ["-r", str(HERE / "requirements-gpu.txt")], check=True, capture_output=True, creationflags=NO_WINDOW)
