"""The short sounds when VoiceBar starts and stops listening.

They're files in the sounds folder. To use your own, put my_start.wav and/or my_stop.wav there:
updates leave those alone. usage: python sounds.py   makes the built-in ones again
"""
import wave
import winsound
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "sounds"


def play(name, look="classic"):
    """Play "start" or "stop" without waiting for it. Never an error: no sound is fine too.
    A look can have its own: start_christmas.wav."""
    for f in (f"my_{name}.wav", f"{name}_{look}.wav", f"{name}.wav"):
        path = FOLDER / f
        if path.exists():
            try:
                winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
                return True
            except RuntimeError:              # no speakers, or not a wave file
                continue
    return False


def _make():
    import numpy as np
    rate = 44100

    def drop(start, end, length=.24, loud=.075):
        """One round drop that slides from one pitch to the other. It swells in, so there's no knock."""
        t = np.arange(int(rate * length)) / rate
        pitch = end + (start - end) * np.exp(-t * 28)
        swell = np.sin(np.pi / 2 * np.minimum(1, t / .014)) ** 2 * np.exp(-np.maximum(0, t - .014) * 19)
        close = np.cos(np.pi / 2 * np.clip((t - length + .06) / .06, 0, 1)) ** 2
        return loud * np.sin(2 * np.pi * np.cumsum(pitch) / rate) * swell * close

    made = {"start": drop(330, 620), "stop": drop(620, 360)}
    FOLDER.mkdir(exist_ok=True)
    for name, x in made.items():
        with wave.open(str(FOLDER / f"{name}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
        print(f"{name}: {len(x) / rate:.2f} s, loudest {abs(x).max():.2f}")


if __name__ == "__main__":
    _make()
