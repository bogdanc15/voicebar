"""Automatic updates from the GitHub repository's releases.

VoiceBar checks the latest release (a minute after it starts, then every few hours).
If its version is higher than app.json's, it downloads that release's source,
replaces the app files, keeps your own files (settings, corrections, learned
shortcuts, vocabulary, recordings, the Python environment), installs any new
packages, and restarts itself.

To ship an update: push to GitHub, bump "version" in app.json, and publish a
release tagged with that version (e.g. v1.1.0).
"""
import io
import json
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
        "voicebar.log", "mcp.json", ".git", "models", "python", "uv.exe", "VoiceBar.exe"}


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
        (HERE / "config.json").write_text(json.dumps(mine, indent=2), encoding="utf-8")


def apply(rel, log=print):
    """Download and install release `rel`. Returns the new version string."""
    data = _get(rel["zipball_url"], timeout=120)
    with tempfile.TemporaryDirectory() as tmp:
        zipfile.ZipFile(io.BytesIO(data)).extractall(tmp)
        src = next(Path(tmp).iterdir())  # GitHub puts everything in one top folder
        new_reqs = (src / "requirements.txt").read_text(encoding="utf-8") \
            if (src / "requirements.txt").exists() else ""
        old_reqs = (HERE / "requirements.txt").read_text(encoding="utf-8") \
            if (HERE / "requirements.txt").exists() else ""
        for item in src.rglob("*"):
            rel_path = item.relative_to(src)
            if rel_path.parts[0] in KEEP or item.is_dir():
                continue
            dest = HERE / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            part = dest.with_name(dest.name + ".new")
            shutil.copyfile(item, part)
            part.replace(dest)
        if (src / "config.json").exists():
            _merge_config(src / "config.json")
        if new_reqs != old_reqs:
            log("Installing new packages for the update...")
            py = HERE / ".venv" / "Scripts" / "python.exe"
            uv = HERE / "uv.exe"
            subprocess.run([str(uv), "pip", "install", "--python", str(py), "-r", str(HERE / "requirements.txt")]
                           if uv.exists() else
                           [str(py), "-m", "pip", "install", "-r", str(HERE / "requirements.txt"),
                            "--quiet", "--disable-pip-version-check"],
                           creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    return app_info()["version"]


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
    new, old = exe.with_suffix(".exe.new"), exe.with_suffix(".exe.old")
    new.write_bytes(data)
    old.unlink(missing_ok=True)
    exe.replace(old)                          # works even while its window is open
    new.replace(exe)
    try:
        old.unlink()
    except OSError:
        pass                                  # open right now: gone next time
    log("VoiceBar.exe is up to date.")
    return True


def restart():
    """Start a fresh copy (it waits for this one to exit) and quit."""
    import os
    pyw = HERE / ".venv" / "Scripts" / "pythonw.exe"
    subprocess.Popen([str(pyw), str(HERE / "voicebar.py"), "--after-update"], cwd=HERE,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    os._exit(0)


if __name__ == "__main__":  # manual check: .venv\Scripts\python.exe updater.py
    r = check()
    print(f"Installed {app_info()['version']}; latest release:",
          r["tag_name"] if r else "nothing newer")
    if r and "--apply" in sys.argv:
        print("Updated to", apply(r))
