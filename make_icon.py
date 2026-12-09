#!/usr/bin/env python3
"""
Dessine l'icône de CardPhone : un combiné de téléphone et deux ondes.

    python3 make_icon.py SORTIE.png [TAILLE] [MODELE.png]

TAILLE : 64 pour le lanceur, 256 pour le store. Si MODELE.png est donné (l'icône
d'une autre appli), on prend sa largeur pour avoir la même taille dans le menu.
"""

import math
import sys

from PIL import Image, ImageDraw

BG = (14, 26, 44)
ACCENT = (80, 200, 255)
GREEN = (90, 220, 130)


def make_icon(size):
    s = 4  # dessin en 4x puis réduction : bords lisses
    big = size * s
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=big // 5, fill=BG)

    # Le combiné : un arc épais (la poignée) et deux gros bouts (écouteur et micro)
    # qui débordent vers l'intérieur, comme sur un vrai téléphone.
    cx, cy, r = big * 0.58, big * 0.58, big * 0.34
    width = round(big * 0.12)
    start, end = 140, 310           # degrés, sens des aiguilles d'une montre depuis 3 h
    d.arc((cx - r, cy - r, cx + r, cy + r), start, end, fill=GREEN, width=width)
    ends = []
    for angle in (start, end):
        a = math.radians(angle)
        inner = r - width * 0.95    # un peu vers le centre : le bout dépasse à l'intérieur
        x, y = cx + inner * math.cos(a), cy + inner * math.sin(a)
        e = big * 0.12
        d.ellipse((x - e, y - e, x + e, y + e), fill=GREEN)
        ends.append((x, y))

    # Deux ondes près de l'écouteur : « ça sonne »
    ox, oy = ends[1]
    for radius in (0.17, 0.25):
        rr = big * radius
        d.arc((ox - rr, oy - rr, ox + rr, oy + rr), 300, 360, fill=ACCENT, width=max(3, big // 22))
    return img.resize((size, size), Image.LANCZOS)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out = sys.argv[1]
    size = int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 64
    if len(sys.argv) > 3:
        try:
            size = Image.open(sys.argv[3]).width
        except OSError:
            pass
    make_icon(size).save(out)
    print(f"Icon {size}x{size} saved: {out}")


if __name__ == "__main__":
    main()
