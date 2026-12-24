"""VoiceBar's shortcuts. Made through Windows' own Unicode interface: the usual script object can't
write a path with letters like Ș or Ł in it, such as the folder of a user called Ștefan.
usage: python shortcuts.py   makes the Desktop, Start menu and start-at-login shortcuts"""
from pathlib import Path

HERE = Path(__file__).resolve().parent


def folder(name):
    """Where Windows keeps "Startup", "Desktop" or "Programs" for this user."""
    from win32com.shell import shell
    ids = {"Startup": "{B97D20BB-F46A-4C97-BA10-5E3608430854}", "Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
           "Programs": "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}"}
    return Path(shell.SHGetKnownFolderPath(ids[name], 0, None))


def make(path, launcher=False):
    """A shortcut to VoiceBar itself, or to its launcher window (VoiceBar.exe) if that's there."""
    import pythoncom
    from win32com.shell import shell
    pythoncom.CoInitialize()
    exe = HERE / "VoiceBar.exe"
    lnk = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    if launcher and exe.exists():
        lnk.SetPath(str(exe))
    else:
        lnk.SetPath(str(HERE / ".venv" / "Scripts" / "pythonw.exe"))
        lnk.SetArguments(f'"{HERE / "voicebar.py"}"')
    lnk.SetWorkingDirectory(str(HERE))
    lnk.SetIconLocation(str(HERE / "icon.ico"), 0)
    lnk.SetDescription("VoiceBar: hold Ctrl+Space or click the mic and speak")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    lnk.QueryInterface(pythoncom.IID_IPersistFile).Save(str(path), 0)


if __name__ == "__main__":
    for name in ("Startup", "Desktop", "Programs"):
        make(folder(name) / "VoiceBar.lnk", launcher=name != "Startup")
        print("Created:", name)
