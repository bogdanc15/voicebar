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

    def note(freq, length, rise, fade, loud):
        """A soft round tone: it swells in instead of being struck, so there's no knock."""
        t = np.arange(int(rate * length)) / rate
        swell = np.sin(np.pi / 2 * np.minimum(1, t / rise)) ** 2
        tone = np.sin(2 * np.pi * freq * t) + .05 * np.sin(2 * np.pi * 2 * freq * t)
        return loud * tone * swell * np.exp(-np.maximum(0, t - rise) * fade)

    def mix(*parts):
        out = np.zeros(max(int(rate * at) + len(x) for at, x in parts))
        for at, x in parts:
            i = int(rate * at)
            out[i:i + len(x)] += x
        n = int(rate * .08)
        out[-n:] *= np.cos(np.linspace(0, np.pi / 2, n)) ** 2
        return out

    low, high = 523.3, 784.0                 # C5 and G5
    made = {
        "start": mix((0, note(low, .30, .022, 13, .055)), (.07, note(high, .26, .028, 13, .060))),
        "stop": mix((0, note(high, .30, .022, 14, .045)), (.07, note(low, .28, .028, 12, .055))),
    }
    # Christmas: the same, with a faint glimmer two octaves up
    made["start_christmas"] = mix((0, made["start"]), (.09, note(high * 4, .24, .012, 17, .007)),
                                  (.13, note(low * 8, .20, .012, 19, .005)))
    made["stop_christmas"] = mix((0, made["stop"]), (.05, note(low * 8, .24, .012, 19, .004)),
                                 (.10, note(high * 4, .24, .012, 17, .006)))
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
