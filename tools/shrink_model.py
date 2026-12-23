"""Turn a faster-whisper model folder into 8-bit, half the download, with the same result:
VoiceBar loads the full model as 8-bit anyway. usage: shrink_model.py source-folder new-folder"""
import shutil
import struct
import sys
from pathlib import Path

import numpy as np

TYPES = {0: np.float32, 1: np.int8, 2: np.int16, 3: np.int32, 4: np.float16}
IDS = {np.dtype(v): k for k, v in TYPES.items()}


def shrink(src, dst):
    f = open(src, "rb")
    take = lambda fmt: struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]
    text = lambda: f.read(take("H"))[:-1].decode()
    out = open(dst, "wb")
    put = lambda fmt, v: out.write(struct.pack(fmt, v))

    def put_text(t):
        put("H", len(t.encode()) + 1)
        out.write(t.encode() + b"\0")
    version, name, revision, count = take("I"), text(), take("I"), take("I")
    assert version == 6, version
    items = []
    for _ in range(count):
        n = text()
        shape = [take("I") for _ in range(take("B"))]
        kind, size = take("B"), take("I")
        items.append((n, shape, kind, f.tell(), size))
        f.seek(size, 1)
    aliases = [(text(), text()) for _ in range(take("I"))]
    big = lambda n, shape, kind: n.endswith("/weight") and len(shape) == 2 and kind in (0, 4)
    changed = {n for n, s, k, _, _ in items if big(n, s, k)}
    put("I", version), put_text(name), put("I", revision), put("I", count + len(changed))

    def write(n, a):
        put_text(n), put("B", a.ndim)
        for d in a.shape:
            put("I", d)
        put("B", IDS[a.dtype]), put("I", a.nbytes)
        out.write(a.tobytes())
    for n, shape, kind, at, size in items:
        f.seek(at)
        a = np.frombuffer(f.read(size), TYPES[kind]).reshape(shape)
        if n in changed:                       # same as ctranslate2's own int8 conversion
            a = a.astype(np.float32)
            top = np.amax(np.absolute(a), axis=1)
            top[top == 0] = 127.0
            scale = (127.0 / top).astype(np.float32)
            write(n, np.rint(a * scale[:, None]).astype(np.int8))
            write(n + "_scale", scale)
        else:
            write(n, a)
    more = [(a + "_scale", v + "_scale") for a, v in aliases if v in changed]
    put("I", len(aliases) + len(more))
    for a, v in aliases + more:
        put_text(a), put_text(v)
    out.close()


if __name__ == "__main__":
    a, b = map(Path, sys.argv[1:3])
    b.mkdir(parents=True, exist_ok=True)
    for x in a.iterdir():
        if x.is_file() and x.name != "model.bin":
            shutil.copyfile(x, b / x.name)
    shrink(a / "model.bin", b / "model.bin")
    print(f"{(a / 'model.bin').stat().st_size / 1e6:.0f} MB -> {(b / 'model.bin').stat().st_size / 1e6:.0f} MB")
