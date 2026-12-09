"""
Envoi d'images à l'écran du Cardputer Zero via le framebuffer.

Le framebuffer (/dev/fb0), c'est un fichier spécial : chaque groupe de 2 octets
dedans = 1 pixel à l'écran. Écrire dans le fichier = dessiner. Rien de plus !

Format des pixels ici : RGB565 (16 bits = 2 octets par pixel)
    rrrrrggg gggbbbbb
    5 bits de rouge, 6 de vert (l'œil y est plus sensible), 5 de bleu.
Pillow travaille en RGB888 (3 octets par pixel), donc on convertit avec numpy,
qui fait le calcul sur les 54 400 pixels d'un coup au lieu d'une boucle lente.
"""

from pathlib import Path


class Framebuffer:
    def __init__(self, device="/dev/fb0"):
        import numpy as np  # importé ici : l'aperçu PNG sur PC n'en a pas besoin
        self.np = np

        # On lit les caractéristiques de l'écran dans /sys (comme le faisait explore.sh).
        info = Path("/sys/class/graphics") / Path(device).resolve().name
        self.width, self.height = map(int, (info / "virtual_size").read_text().split(","))
        self.stride = int((info / "stride").read_text())  # octets par ligne
        bpp = int((info / "bits_per_pixel").read_text())
        if bpp != 16:
            raise RuntimeError(f"Format {bpp} bits non géré (attendu : 16 bits RGB565)")

        self.file = open(device, "r+b", buffering=0)
        # On garde une copie de ce qu'il y avait à l'écran pour le remettre en sortant.
        self.saved = self.file.read(self.stride * self.height)

    def show(self, image):
        np = self.np
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height))
        rgb = np.asarray(image.convert("RGB"), dtype=np.uint16)  # tableau hauteur × largeur × 3
        r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
        pixels = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)  # RGB888 -> RGB565
        data = pixels.astype("<u2")  # "<u2" = entier 16 bits petit-boutiste (little-endian)

        padding = self.stride - self.width * 2  # au cas où une ligne aurait des octets en plus
        if padding:
            data = np.pad(data.view(np.uint8).reshape(self.height, -1), ((0, 0), (0, padding)))
        self.file.seek(0)
        self.file.write(data.tobytes())

    def close(self):
        try:
            self.file.seek(0)
            self.file.write(self.saved)
        finally:
            self.file.close()


class PreviewDisplay:
    """Remplace l'écran sur PC : enregistre chaque image en PNG (agrandie 2x)."""

    def __init__(self, path):
        self.path = Path(path)

    def show(self, image):
        image.resize((image.width * 2, image.height * 2)).save(self.path)

    def close(self):
        pass
