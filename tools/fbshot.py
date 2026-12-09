#!/usr/bin/env python3
"""
Captures d'écran du Cardputer Zero (lit /dev/fb0, RGB565) -> PNG.

    python3 fbshot.py SORTIE.png                 # une capture
    python3 fbshot.py DOSSIER --watch 180        # pendant 180 s, une capture par seconde,
                                                 # seulement quand l'écran de CardPhone est ouvert
                                                 # et que l'image a changé

Utile pour faire les captures du store, ou pour vérifier l'appli à distance.
"""

import fcntl
import hashlib
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import UI_LOCK  # noqa: E402


def grab(device="/dev/fb0"):
    info = Path("/sys/class/graphics") / Path(device).resolve().name
    width, height = map(int, (info / "virtual_size").read_text().split(","))
    stride = int((info / "stride").read_text())
    with open(device, "rb") as f:
        raw = f.read(stride * height)
    px = np.frombuffer(raw, dtype="<u2").reshape(height, stride // 2)[:, :width].astype(np.uint32)
    r, g, b = (px >> 11) & 0x1F, (px >> 5) & 0x3F, px & 0x1F
    rgb = np.dstack(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2))).astype(np.uint8)
    return Image.fromarray(rgb, "RGB")


def ui_open():
    try:
        fd = os.open(UI_LOCK, os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out = Path(sys.argv[1])
    if "--watch" not in sys.argv:
        grab().save(out)
        print(f"Saved {out}")
        return
    seconds = float(sys.argv[sys.argv.index("--watch") + 1])
    out.mkdir(parents=True, exist_ok=True)
    end, last, n = time.time() + seconds, None, 0
    while time.time() < end:
        if ui_open():
            img = grab()
            digest = hashlib.md5(img.tobytes()).hexdigest()
            if digest != last:
                last = digest
                n += 1
                img.save(out / f"{n:03d}_{time.strftime('%H%M%S')}.png")
        time.sleep(1)
    print(f"{n} captures in {out}")


if __name__ == "__main__":
    main()
