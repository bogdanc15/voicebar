"""VoiceBar's icon in the notification area (by the clock)."""
import os
import subprocess
from pathlib import Path

import pystray
from PIL import Image

HERE = Path(__file__).resolve().parent
STARTUP_LINK = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/VoiceBar.lnk"


def make_shortcut(path):
    """A shortcut that starts VoiceBar hidden, with its icon."""
    import win32com.client
    lnk = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    lnk.TargetPath = str(HERE / ".venv" / "Scripts" / "pythonw.exe")
    lnk.Arguments = f'"{HERE / "voicebar.py"}"'
    lnk.WorkingDirectory = str(HERE)
    lnk.IconLocation = f"{HERE / 'icon.ico'},0"
    lnk.Description = "VoiceBar: hold Ctrl+Space or click the mic and speak"
    lnk.Save()


class Tray:
    def __init__(self, bar, on_correct, on_cancel, on_quit, on_update=None, on_settings=None):
        self.bar = bar
        ui = bar.call  # run on the bar's thread

        def toggle_login(icon, item):
            if STARTUP_LINK.exists():
                STARTUP_LINK.unlink()
            else:
                make_shortcut(STARTUP_LINK)

        self.icon = pystray.Icon(
            "VoiceBar",
            Image.open(HERE / "icon.png"),
            "VoiceBar: Ctrl+Space to talk",
            menu=pystray.Menu(
                pystray.MenuItem("Show / hide the bar", lambda: ui(bar.toggle), default=True),
                pystray.MenuItem("Settings", lambda: on_settings and ui(on_settings)),
                pystray.MenuItem("Correct what it heard...", lambda: ui(on_correct)),
                pystray.MenuItem("Stop current task", lambda: on_cancel()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Open at login", toggle_login,
                                 checked=lambda item: STARTUP_LINK.exists()),
                pystray.MenuItem("Open the VoiceBar folder",
                                 lambda: subprocess.Popen(["explorer", str(HERE)])),
                pystray.MenuItem("Open the log", lambda: os.startfile(HERE / "voicebar.log")),
                pystray.MenuItem("Check for updates", lambda: on_update and on_update()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit VoiceBar", lambda: self._quit(on_quit)),
            ),
        )

    def _quit(self, on_quit):
        self.icon.stop()
        on_quit()

    def stop(self):
        self.icon.stop()

    def start(self, visible=True):
        self.want = visible
        self.icon.run_detached(setup=lambda icon: setattr(icon, "visible", self.want))

    def set_visible(self, on):
        """Show or hide the icon by the clock (it keeps running either way)."""
        self.want = on
        try:
            self.icon.visible = on
        except Exception:
            pass   # not set up yet: setup() above applies `want`
