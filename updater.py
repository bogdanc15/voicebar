"""Automatic updates from the GitHub repository's releases.

VoiceBar checks the latest release (a minute after it starts, then every few hours).
If its version is higher than app.json's, it downloads that release's source,
replaces the app files, keeps your own files (settings, corrections, learned
shortcuts, vocabulary, recordings, the Python environment), installs any new
packages, and restarts itself.

To ship an update: push to GitHub, bump "version" in app.json, and publish a
release tagged with that version (e.g. v1.1.0).
"""
import filecmp
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_FILE = HERE / "app.json"
# Never overwritten by an update: they belong to the person using the app.
KEEP = {".venv", "history", "config.json", "vocabulary.txt", "corrections.json", "learned.json",
        "voicebar.log", "mcp.json", ".git", "models", "python", "uv.exe", "VoiceBar.exe", "fonts"}


def app_info():
    return json.loads(APP_FILE.read_text(encoding="utf-8-sig"))


def _version(tag):
    nums = []
    for part in tag.lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits or 0))
    return tuple(nums + [0] * (3 - len(nums)))


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "VoiceBar-updater",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check():
    """Returns the latest release (dict) if it's newer than this copy, else None."""
    info = app_info()
    rel = json.loads(_get(f"https://api.github.com/repos/{info['repo']}/releases/latest"))
    if rel.get("draft") or rel.get("prerelease"):
        return None
    if _version(rel.get("tag_name", "0")) > _version(info["version"]):
        return rel
    return None


def _merge_config(new_cfg_path):
    """Add settings that are new in the update; keep every value the user already has."""
    mine = json.loads((HERE / "config.json").read_text(encoding="utf-8-sig"))
    theirs = json.loads(new_cfg_path.read_text(encoding="utf-8-sig"))
    added = {k: v for k, v in theirs.items() if k not in mine}
    if added:
        mine.update(added)
        tmp = HERE / "config.json.tmp"           # never half a file, even with a full disk
        tmp.write_text(json.dumps(mine, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(HERE / "config.json")


def _packages(folder):
    try:
        return (folder / "requirements.txt").read_text(encoding="utf-8").split()
    except OSError:
        return []


def apply(rel, log=print):
    """Download release `rel` and install it. Returns the new version, or None when it needs new
    packages: Windows can't replace those while VoiceBar uses them, so restart(folder) lets a
    helper finish the job in between."""
    data = _get(rel["zipball_url"], timeout=120)
    tmp = Path(tempfile.mkdtemp(prefix="voicebar-update-"))
    try:
        zipfile.ZipFile(io.BytesIO(data)).extractall(tmp)
        src = next(tmp.iterdir())            # GitHub puts everything in one top folder
        if _packages(src) != _packages(HERE):
            log("This update brings new packages: they're installed while VoiceBar restarts.")
            rel["folder"] = str(src)
            return None
        _copy_app(src)
    finally:
        if "folder" not in rel:
            shutil.rmtree(tmp, ignore_errors=True)
    return app_info()["version"]


def _copy_app(src):
    """The new files, each in one move. app.json goes last: until then this still counts as the
    old version, so an update that was cut short is simply done again.
    (1.6.0 keeps outfit/Outfit-Regular.ttf locked while it runs and copies every file: never ship
    a file with that name again, or those copies can't update.)"""
    items = [i for i in src.rglob("*") if i.is_file() and i.relative_to(src).parts[0] not in KEEP]
    late = {"requirements.txt": 1, "app.json": 2}
    for item in sorted(items, key=lambda i: late.get(str(i.relative_to(src)), 0)):
        if item.name == "app.json" and (src / "config.json").exists():
            _merge_config(src / "config.json")
        dest = HERE / item.relative_to(src)
        if dest.is_file() and filecmp.cmp(item, dest, shallow=False):
            continue                          # the same already (and maybe in use)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".new")
        shutil.copyfile(item, part)
        part.replace(dest)


def finish(folder, pid, log=print):
    """Runs on its own between two copies of VoiceBar: packages first, then the files. If the
    packages can't be had, the old version starts again and tries another time."""
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    old = k.OpenProcess(0x00100000, False, int(pid))         # SYNCHRONIZE
    if old:
        k.WaitForSingleObject(ctypes.c_void_p(old), 30000)
        k.CloseHandle(ctypes.c_void_p(old))
    src = Path(folder)
    try:
        py, uv, wanted = HERE / ".venv" / "Scripts" / "python.exe", HERE / "uv.exe", str(src / "requirements.txt")
        subprocess.run([str(uv), "pip", "install", "--python", str(py), "-r", wanted] if uv.exists() else
                       [str(py), "-m", "pip", "install", "-r", wanted, "--quiet", "--disable-pip-version-check"],
                       creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=1800)
        _copy_app(src)
        log(f"Updated to {app_info()['version']}.")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        log(f"The update didn't work, trying again later: {e}")
    finally:
        shutil.rmtree(src.parent, ignore_errors=True)
        _start("voicebar.py", "--after-update")


def _exe_version(path):
    import win32api
    v = win32api.GetFileVersionInfo(str(path), "\\")
    return (v["FileVersionMS"] >> 16, v["FileVersionMS"] & 0xFFFF, v["FileVersionLS"] >> 16)


def refresh_launcher(log=print):
    """VoiceBar.exe isn't part of the source, so an update leaves the old one behind: fetch the
    one that belongs to this version, checked against the SHA-256 GitHub lists for it."""
    exe, info = HERE / "VoiceBar.exe", app_info()
    if not exe.exists() or _exe_version(exe) >= _version(info["version"]):
        return False
    rel = json.loads(_get(f"https://api.github.com/repos/{info['repo']}/releases/tags/v{info['version']}"))
    asset = next((a for a in rel.get("assets", []) if a["name"] == "VoiceBar.exe"), None)
    if not asset or not str(asset.get("digest", "")).startswith("sha256:"):
        return False
    import hashlib
    data = _get(asset["browser_download_url"], timeout=120)
    if hashlib.sha256(data).hexdigest() != asset["digest"][7:]:
        log("(the new VoiceBar.exe arrived damaged; keeping the old one)")
        return False
    new = exe.with_suffix(".exe.new")
    new.write_bytes(data)
    import time
    old = exe.with_name(f"VoiceBar.exe.old{int(time.time())}")
    exe.replace(old)                          # works even while its window is open
    try:
        new.replace(exe)
    except OSError:
        old.replace(exe)
        raise
    for f in exe.parent.glob("VoiceBar.exe.old*"):
        try:
            f.unlink()
        except OSError:
            pass                              # open right now: gone next time
    log("VoiceBar.exe is up to date.")
    return True


def _start(script, *args):
    pyw = HERE / ".venv" / "Scripts" / "pythonw.exe"
    subprocess.Popen([str(pyw), str(HERE / script), *args], cwd=HERE,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def restart(folder=None):
    """Start a fresh copy (it waits for this one to exit) and quit. `folder`: an update that
    still has to be put in place, see apply()."""
    if folder:
        _start("updater.py", "--finish", folder, str(os.getpid()))
    else:
        _start("voicebar.py", "--after-update")
    os._exit(0)


def _log(text):
    try:
        with open(HERE / "voicebar.log", "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass


if __name__ == "__main__" and "--finish" in sys.argv:
    finish(*sys.argv[sys.argv.index("--finish") + 1:][:2], log=_log)
elif __name__ == "__main__":  # manual check: .venv\Scripts\python.exe updater.py
    r = check()
    print(f"Installed {app_info()['version']}; latest release:",
          r["tag_name"] if r else "nothing newer")
    if r and "--apply" in sys.argv:
        print("Updated to", apply(r) or "...")
        if "folder" in r:
            restart(r["folder"])
