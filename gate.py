"""The gate between VoiceBar and its tools (fast_tools.py runs in a process of its own).

Claude gets a head start: it begins on a request in the pause after your last word, before it's
certain that you've finished. Until then the gate is closed and its tool calls wait. When you go on
talking the request is dropped, and `turn` moves on: a call from an earlier turn never runs.

Two numbers in shared memory: the turn, and 1 when the gate is open. Memory nobody has written to
is all zeros, so without VoiceBar the gate is closed.
"""
import mmap
import os
import struct
import time


class Gate:
    def __init__(self, name=None):
        self.name = name or f"VoiceBar.Gate.{os.getpid()}"
        self.mem = mmap.mmap(-1, 16, tagname=self.name)

    def read(self):
        return struct.unpack("<qq", self.mem[:16])

    def _write(self, turn, is_open):
        self.mem[:16] = struct.pack("<qq", turn, is_open)

    # ---- VoiceBar's side
    def hold(self):
        """A new turn whose tool calls have to wait."""
        self._write(self.read()[0] + 1, 0)

    def go(self):
        """You've finished talking: the waiting calls may run."""
        self._write(self.read()[0], 1)

    def fresh(self):
        """A new turn that needn't wait."""
        self._write(self.read()[0] + 1, 1)

    # ---- the tools' side
    def wait(self, turn, cancelled=lambda: False, most=60.0):
        """True when a call that arrived in `turn` may run; False if it never may."""
        end = time.time() + most
        while time.time() < end:
            now, is_open = self.read()
            if now != turn or cancelled():
                return False
            if is_open:
                return True
            time.sleep(0.008)
        return False


def from_env():
    name = os.environ.get("VOICEBAR_GATE")
    return Gate(name) if name else None
