"""The short sounds when VoiceBar starts and stops listening.

They're files in the sounds folder. To use your own, put my_start.wav and/or my_stop.wav there:
updates leave those alone. usage: python sounds.py   makes the built-in ones again
"""
import wave
import winsound
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "sounds"


def play(name, look="classic"):
    """Play "start" or "stop" without waiting for it. Never an error: no sound is fine too."""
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
    rng = np.random.default_rng(3)

    def note(freq, length, fade, loud):
        """Something between a marimba and a glass: a soft knock, then a clear short tone."""
        t = np.arange(int(rate * length)) / rate
        tone = (np.sin(2 * np.pi * freq * t) + .28 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t * 26)
                + .16 * np.sin(2 * np.pi * 3.93 * freq * t) * np.exp(-t * 60))
        return loud * tone * np.exp(-t * fade) * np.minimum(1, t / .004)

    def bells(length, loud):
        """A light shake of sleigh bells."""
        t = np.arange(int(rate * length)) / rate
        ring = sum(np.sin(2 * np.pi * f * t + rng.random() * 6) * a for f, a in
                   ((4870, .5), (5630, .6), (6420, .5), (7350, .45), (8210, .35), (9480, .2)))
        shake = sum(np.exp(-np.maximum(0, t - at) * 48) * (t >= at) for at in (0, .055, .11))
        return loud * ring * shake * np.minimum(1, t / .003)

    def mix(*parts):
        out = np.zeros(max(int(rate * at) + len(x) for at, x in parts))
        for at, x in parts:
            i = int(rate * at)
            out[i:i + len(x)] += x
        n = int(rate * .02)
        out[-n:] *= np.linspace(1, 0, n)
        return out

    low, high = 659.3, 987.8                 # E5 and B5
    made = {
        "start": mix((0, note(low, .16, 24, .20)), (.065, note(high, .2, 21, .22))),
        "stop": mix((0, note(high, .16, 26, .16)), (.07, note(low, .24, 18, .19))),
    }
    made["start_christmas"] = mix((0, made["start"] * .9), (.01, bells(.22, .035)))
    made["stop_christmas"] = mix((0, made["stop"] * .9), (.02, bells(.24, .024)))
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
