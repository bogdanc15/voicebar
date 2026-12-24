"""Which Claude account VoiceBar uses: connect, see, sign out.

Installing VoiceBar doesn't sign in to anything. "Connect Claude" in the settings panel runs
Claude Code's own sign-in in the browser; no password or code passes through VoiceBar.

VoiceBar keeps its sign-in in its own folder, apart from Claude Code's. So signing out here
really removes the account from this PC, without signing you out of Claude Code or the other
way round. Copies from before 1.3 used Claude Code's own sign-in ("shared"): they carry on,
and signing out then asks whether you mean the whole PC or only VoiceBar.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OWN = Path.home() / ".voicebar" / "claude"
NO_WINDOW = 0x08000000
LOST = re.compile(r"not logged in|run /login|oauth token (?:has )?(?:expired|been revoked)|"
                  r"invalid (?:api key|authentication credentials)|authentication_error|failed to authenticate", re.I)
BLOCKED = re.compile(r"\b403\b|forbidden", re.I)     # a school or office network in the way, not a lost sign-in
CONNECT_FIRST = {
    "en": "I need Claude for that. Connect it in the settings: the cog on the bar.",
    "ro": "Pentru asta am nevoie de Claude. Conectează-l din setări: rotița de pe bară.",
    "es": "Para eso necesito a Claude. Conéctalo en los ajustes: el engranaje de la barra.",
    "fr": "Pour ça, j'ai besoin de Claude. Connecte-le dans les réglages : la roue sur la barre.",
}


def signed_out(text):
    """Does this answer from Claude Code mean that nobody is signed in?"""
    return bool(LOST.search(text)) and not BLOCKED.search(text)


def find_claude():
    for c in (shutil.which("claude"), Path.home() / ".local" / "bin" / "claude.exe"):
        if c and Path(c).exists():
            return str(c)
    return None


class Account:
    """state: off / getting (Claude Code) / signing / checking / on.   mode: own / shared / off."""

    def __init__(self, cfg, save, changed=lambda: None):
        self.cfg, self.save, self.changed = cfg, save, changed
        self.on_connect = self.on_disconnect = lambda: None
        self.email = self.plan = self.error = ""
        self.shared_email = ""               # Claude Code's sign-in on this PC, if there is one
        self.choosing = False                # asking "whole PC or only VoiceBar?"
        self.login = None
        self.lock = threading.Lock()
        self.turn = 0                        # goes up with every click, so older work can't overrule it
        self.removing = None                 # the thread that is signing out
        mode = cfg.get("claude_account")
        if mode not in ("own", "shared", "off"):
            # No answer yet: a copy that already worked with Claude (it wrote mcp.json) carries on.
            mode = "shared" if (HERE / "mcp.json").exists() else "off"
        self.mode = mode
        # Believe the last known state, so the first command doesn't wait for a check.
        self.state = "off" if mode == "off" or not find_claude() else "on"

    @property
    def connected(self):
        return self.state == "on"

    def env(self, mode=None):
        """The environment to run Claude Code in for this account."""
        env = dict(os.environ)
        if (mode or self.mode) != "shared":  # also when "off": never Claude Code's sign-in by accident
            env["CLAUDE_CONFIG_DIR"] = str(OWN)
        return env

    def _status(self, mode):
        exe = find_claude()
        if not exe:
            return {}
        if mode == "own":
            OWN.mkdir(parents=True, exist_ok=True)
        out = subprocess.run([exe, "auth", "status"], env=self.env(mode), capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=30, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW).stdout
        try:
            d = json.loads(out)
        except ValueError:
            return None                      # no clear answer: don't change anything
        return d if d.get("loggedIn") else {}

    def _set(self, state, mode=None, error=""):
        was = self.connected
        self.state, self.error, self.choosing = state, error, False
        if mode:
            self.mode = mode
            if self.cfg.get("claude_account") != mode:
                self.cfg["claude_account"] = mode
                try:
                    self.save()
                except (OSError, ValueError) as e:      # disk full, file held by a sync tool...
                    print(f"(couldn't save the account setting: {e})")
        if self.connected and not was:
            self.on_connect()
        elif was and not self.connected:
            self.on_disconnect()
        self.changed()

    def _took(self, d):
        self.email = d.get("email") or ""
        self.plan = (d.get("subscriptionType") or "").replace("_", " ").title()

    def check(self):
        """Ask Claude Code who is signed in. Slow (0.5 s), so call it from a thread."""
        turn, mode = self.turn, self.mode
        if mode == "off" and self.state == "off" and self._left_behind():
            self._start_removing("own")      # signing out was cut short last time
        try:
            if mode != "off" and self.state in ("on", "off"):
                d = self._status(mode)
                if turn != self.turn:        # you clicked something meanwhile
                    return
                if d:
                    self._took(d)
                    self._set("on", mode)
                elif d is not None and self.connected:
                    self._set("off", error="You were signed out")
            if self.mode != "shared":
                self.shared_email = (self._status("shared") or {}).get("email") or ""
                self.changed()
        except (OSError, subprocess.SubprocessError) as e:
            print(f"(couldn't check the Claude sign-in: {e})")

    def lost(self):
        """Claude answered that nobody is signed in."""
        self._set("off", error="Your sign-in ran out")

    # ---- connecting -----------------------------------------------------------------
    def connect(self, visible=False):
        """Sign in with the browser. `visible`: in a window, where a code can be pasted."""
        threading.Thread(target=self._connect, args=(visible,), daemon=True).start()

    def _connect(self, visible):
        with self.lock:
            old, self.login = self.login, None
            self.turn += 1
            turn = self.turn
        self._stop(old)
        if self.removing:                    # or it would take the new sign-in away again
            self._set("checking")
            self.removing.join(70)
        try:
            exe = find_claude()
            if not exe:
                self._set("getting")
                subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                                "irm https://claude.ai/install.ps1 | iex"], capture_output=True, timeout=1200,
                               stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
                exe = find_claude()
                if not exe:
                    return self._set("off", error="Couldn't get Claude Code. Are you online?")
            OWN.mkdir(parents=True, exist_ok=True)
            if turn != self.turn:
                return
            mine = subprocess.Popen([exe, "auth", "login"], env=self.env("own"),
                                    creationflags=subprocess.CREATE_NEW_CONSOLE if visible else NO_WINDOW)
            with self.lock:
                self.login = mine
            self._set("signing")
            try:
                mine.wait(900)
            except subprocess.TimeoutExpired:
                self._stop(mine)
            with self.lock:
                if self.login is not mine:       # cancelled, or replaced by the visible one
                    return
                self.login = None
            d = self._status("own")
            if turn != self.turn:                # cancelled in the last moment
                return
            if d:
                self._took(d)
                self._set("on", "own")
            else:
                self._set("off", error="That didn't finish. Try again?")
        except (OSError, subprocess.SubprocessError) as e:
            print(f"(connecting Claude failed: {e})")
            self._set("off", error="That didn't work. Try again?")

    def use_shared(self):
        """Use the sign-in Claude Code already has on this PC."""
        self.turn += 1
        turn = self.turn

        def work():
            self._set("checking")
            try:
                d = self._status("shared")
            except (OSError, subprocess.SubprocessError):
                d = None
            if turn != self.turn:
                return
            if d:
                self._took(d)
                self._set("on", "shared")
            else:
                self._set("off", error="Claude Code isn't signed in either")
        threading.Thread(target=work, daemon=True).start()

    def cancel(self):
        with self.lock:
            old, self.login = self.login, None
            self.turn += 1
        self._stop(old)
        self._set("off")
        if self.mode != "own" and self._left_behind():       # approved just before you cancelled
            self._start_removing("own")

    def close(self):
        """VoiceBar is closing: no sign-in may arrive after this, and signing out gets finished."""
        with self.lock:
            old, self.login = self.login, None
            self.turn += 1
        try:
            self._stop(old)
            if self.removing:
                self.removing.join(5)
            if self.mode != "own":
                (OWN / ".credentials.json").unlink(missing_ok=True)
        except (OSError, subprocess.SubprocessError) as e:
            print(f"(closing the account: {e})")

    @staticmethod
    def _stop(proc):
        if proc and proc.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=NO_WINDOW)

    # ---- signing out -----------------------------------------------------------------
    def sign_out(self, whole_pc=None):
        """VoiceBar's own sign-in: gone from this PC at once. Claude Code's: asks what you mean first."""
        if self.mode == "shared" and whole_pc is None:
            self.choosing = True
            return self.changed()
        mode = self.mode
        self.turn += 1
        self.email = self.plan = ""
        try:
            self._set("off", "off")          # stop using it now; removing it takes a moment
        finally:
            if mode == "own" or whole_pc:
                self._start_removing(mode)

    @staticmethod
    def _left_behind():
        return (OWN / ".credentials.json").exists()

    def _start_removing(self, mode):
        self.removing = threading.Thread(target=self._remove, args=(mode, self.turn), daemon=True)
        self.removing.start()

    def keep(self):
        self.choosing = False
        self.changed()

    def _remove(self, mode, turn):
        """Sign out for real, then make sure of it."""
        try:
            subprocess.run([find_claude(), "auth", "logout"], env=self.env(mode), capture_output=True, timeout=60,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
            left = self._status(mode)
        except (OSError, TypeError, subprocess.SubprocessError) as e:
            print(f"(signing out: {e})")
            left = None
        if mode == "own":
            try:
                (OWN / ".credentials.json").unlink(missing_ok=True)
            except OSError as e:
                print(f"(couldn't remove the sign-in: {e})")
                if turn == self.turn:
                    self._set("off", error="Couldn't remove it yet. Restart VoiceBar")
        elif (left is None or left) and turn == self.turn:
            self._set("off", error="Claude Code may still be signed in on this PC")
        if mode == "shared" and left == {}:
            self.shared_email = ""
        self.changed()

    # ---- the card in the settings panel ------------------------------------------------
    def row(self):
        r = {"type": "account", "on": self.connected, "letter": (self.email or "C")[0].upper(), "title": "Claude",
             "sub": "", "sub_bad": False, "buttons": [], "link": None}
        if self.choosing:
            r.update(title="Sign out of Claude on...", sub="This PC's Claude Code uses the same sign-in",
                     buttons=[("Only VoiceBar", lambda: self.sign_out(False), "quiet"), ("Whole PC", lambda: self.sign_out(True), "bad")],
                     link=("Stay signed in", self.keep))
        elif self.state == "on":
            r.update(title=self.email or "Claude is connected",
                     sub=("Connected" + (f"  ·  {self.plan} plan" if self.plan else "")),
                     buttons=[("Sign out", self.sign_out, "quiet")])
        elif self.state == "signing":
            r.update(title="Approve it in your browser", sub="Waiting for you to sign in...",
                     buttons=[("Cancel", self.cancel, "quiet")], link=("Browser didn't open?", lambda: self.connect(True)))
        elif self.state == "getting":
            r.update(title="Getting Claude ready", sub="A minute or two, only this once...")
        elif self.state == "checking":
            r.update(title="Claude", sub="Checking...")
        else:
            r.update(title="Claude isn't connected", sub=self.error or "Uses your own Claude plan", sub_bad=bool(self.error),
                     buttons=[("Connect Claude", self.connect, "main")])
            if self.mode == "own":           # the sign-in ran out, but it's still on this PC
                r["link"] = ("Sign out", self.sign_out)
            elif self.shared_email:
                r["link"] = ("Use Claude Code's sign-in on this PC", self.use_shared)
        return r
