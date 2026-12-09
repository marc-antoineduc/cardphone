"""
Briques de dessin communes (Pillow) : couleurs, polices, cadre, listes, boutons.
Rien ici ne touche à l'écran ou au clavier : on fabrique des images,
donc tout se teste sur le PC (app.py --preview).
"""

from PIL import Image, ImageDraw, ImageFont

from i18n import tr

APP_NAME = "CardPhone"
WIDTH, HEIGHT = 320, 170
TOP, BOTTOM = 22, HEIGHT - 16  # zone de contenu entre le bandeau et l'aide
ROW = 16                       # hauteur d'une ligne de liste

COLORS = {
    "bg": (8, 14, 24),
    "panel": (18, 30, 48),
    "bar_bg": (34, 50, 74),
    "select": (30, 64, 96),
    "accent": (80, 200, 255),
    "text": (230, 238, 246),
    "dim": (120, 140, 165),
    "green": (90, 220, 130),
    "green_dark": (24, 92, 52),
    "orange": (245, 160, 70),
    "red": (240, 90, 90),
    "red_dark": (110, 32, 36),
    "gold": (245, 205, 80),
}

FONT_FILES = {
    False: [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0), ("C:/Windows/Fonts/segoeui.ttf", 0)],
    True: [("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0), ("C:/Windows/Fonts/segoeuib.ttf", 0)],
    "mono": [("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 0), ("C:/Windows/Fonts/consola.ttf", 0)],
}
_font_cache = {}


def font(size, bold=False):
    """bold : False, True, ou "mono" (chiffres alignés)."""
    key = (bold, size)
    if key not in _font_cache:
        for path, index in FONT_FILES[bold]:
            try:
                _font_cache[key] = ImageFont.truetype(path, size, index=index)
                break
            except OSError:
                continue
        else:
            _font_cache[key] = ImageFont.load_default(size)
    return _font_cache[key]


def new_screen():
    img = Image.new("RGB", (WIDTH, HEIGHT), COLORS["bg"])
    return img, ImageDraw.Draw(img)


# La police du Zero (DejaVu) n'a pas les émojis en couleur : on les remplace par ce qu'elle sait
# dessiner (☺ ☹ ♥) ou par leur version en texte. Les autres restent des carrés.
EMOJI = str.maketrans({
    **{e: "☺" for e in "🙂😊😀😃😄😁😆😇☺"}, **{e: "☹" for e in "🙁😞😟😕☹"},
    **{e: "♥" for e in "❤💕💖💗💓💞😍🥰"}, "😂": "xD", "🤣": "xD", "😉": ";)", "😘": ":*",
    "😢": ":'(", "😭": ":'(", "😮": ":o", "😛": ":P", "😜": ";P", "👍": "(y)", "👎": "(n)",
    "️": None,  # sélecteur de variante (❤️ = ❤ + U+FE0F)
})


def fit_text(d, text, fnt, max_width):
    """Raccourcit un texte avec « … » s'il est trop large."""
    text = str(text).translate(EMOJI)
    if d.textlength(text, font=fnt) <= max_width:
        return text
    while text and d.textlength(text + "…", font=fnt) > max_width:
        text = text[:-1]
    return text + "…"


def wrap_text(d, text, fnt, max_width):
    """Coupe un texte en lignes qui tiennent dans max_width (les mots trop longs sont coupés)."""
    lines = []
    for paragraph in str(text).translate(EMOJI).replace("\r", "").split("\n"):
        words = []
        for word in paragraph.split(" "):  # « passant ? » : le « ? » reste avec son mot
            if words and (word in ("?", "!", ":", ";", "»", "$") or words[-1] == "«"):
                words[-1] += " " + word
            else:
                words.append(word)
        line = ""
        for word in words:
            candidate = f"{line} {word}" if line else word
            if d.textlength(candidate, font=fnt) <= max_width:
                line = candidate
                continue
            if line:
                lines.append(line)
            while d.textlength(word, font=fnt) > max_width:  # ex. une adresse web
                cut = len(word) - 1
                while cut > 1 and d.textlength(word[:cut], font=fnt) > max_width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


def render_message(title, subtitle=""):
    img, d = new_screen()
    d.text((WIDTH // 2, 70), title, font=font(18, True), fill=COLORS["accent"], anchor="mm")
    if subtitle:
        d.text((WIDTH // 2, 100), fit_text(d, subtitle, font(11), WIDTH - 20),
               font=font(11), fill=COLORS["dim"], anchor="mm")
    return img


def frame(d, titles, page, status, hints, title=None, highlight=False):
    """Bandeau du haut (nom, page, heure, batterie) + aide et points de page en bas."""
    d.rectangle((0, 0, WIDTH, TOP - 1), fill=COLORS["panel"])
    d.text((8, 11), APP_NAME, font=font(13, True), fill=COLORS["accent"], anchor="lm")
    title_x = 8 + d.textlength(APP_NAME, font=font(13, True)) + 8
    d.text((title_x, 11), fit_text(d, title or tr(titles[page]), font(11), WIDTH - title_x - 104),
           font=font(11), anchor="lm", fill=COLORS["gold"] if highlight else COLORS["dim"])
    _status(d, status)
    dots_x = WIDTH - 9 - (len(titles) - 1) * 8 if titles else WIDTH
    d.text((6, HEIGHT - 8), fit_text(d, hints, font(10), dots_x - 14), font=font(10),
           fill=COLORS["dim"], anchor="lm")
    for i in range(len(titles)):
        x = dots_x + i * 8
        color = COLORS["accent"] if i == page else COLORS["bar_bg"]
        d.ellipse((x - 2, HEIGHT - 10, x + 2, HEIGHT - 6), fill=color)


def _status(d, status):
    x = WIDTH - 8
    percent = status.get("battery")
    if percent is not None:
        color = COLORS["green"] if percent > 20 else COLORS["orange"]
        d.rectangle((x - 2, 9, x, 13), fill=COLORS["dim"])
        d.rectangle((x - 22, 6, x - 2, 16), outline=COLORS["dim"])
        d.rectangle((x - 20, 8, x - 20 + round(16 * min(percent, 100) / 100), 14), fill=color)
        x -= 26
        label = f"{percent}%" + (" ⚡" if status.get("charging") else "")
        d.text((x, 11), label, font=font(11), fill=COLORS["text"], anchor="rm")
        x -= d.textlength(label, font=font(11)) + 8
    if status.get("time"):
        d.text((x, 11), status["time"], font=font(11, True), fill=COLORS["text"], anchor="rm")


def dot(d, x, y, color, r=4):
    d.ellipse((x - r, y - r, x + r, y + r), fill=color)


def button(d, box, label, fill, text_color=None):
    """Bouton arrondi avec son texte centré (ex. « ↵ Répondre »)."""
    d.rounded_rectangle(box, radius=(box[3] - box[1]) // 2, fill=fill)
    cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    label = fit_text(d, label, font(12, True), box[2] - box[0] - 12)
    d.text((cx, cy), label, font=font(12, True), fill=text_color or COLORS["text"], anchor="mm")


def call_arrow(d, x, y, kind, size=9):
    """Petite flèche d'appel : entrant (vers le bas-gauche) ou sortant (vers le haut-droite)."""
    color = {"in": COLORS["green"], "missed": COLORS["red"], "out": COLORS["accent"],
             "declined": COLORS["dim"]}[kind]
    s = size
    if kind == "out":
        d.line((x, y + s, x + s, y), fill=color, width=2)
        d.line((x + 3, y, x + s, y), fill=color, width=2)
        d.line((x + s, y, x + s, y + s - 3), fill=color, width=2)
    else:
        d.line((x + s, y, x, y + s), fill=color, width=2)
        d.line((x, y + 3, x, y + s), fill=color, width=2)
        d.line((x, y + s, x + s - 3, y + s), fill=color, width=2)
        if kind == "declined":
            d.line((x + s - 3, y - 1, x + s + 1, y + 3), fill=COLORS["red"], width=2)


class ScrollList:
    """Liste avec une ligne sélectionnée et défilement automatique."""

    def __init__(self):
        self.selected = 0
        self.offset = 0

    def move(self, delta, count):
        if count:
            self.selected = max(0, min(count - 1, self.selected + delta))

    def visible(self, count, rows):
        """Indices des lignes à dessiner pour garder la sélection à l'écran."""
        self.selected = min(self.selected, max(count - 1, 0))
        if self.selected < self.offset:
            self.offset = self.selected
        elif self.selected >= self.offset + rows:
            self.offset = self.selected - rows + 1
        self.offset = max(0, min(self.offset, max(count - rows, 0)))
        return range(self.offset, min(count, self.offset + rows))

    def draw_scrollbar(self, d, count, rows, y0, y1):
        if count <= rows:
            return
        h = y1 - y0
        bar = max(8, h * rows // count)
        top = y0 + (h - bar) * self.offset // max(count - rows, 1)
        d.rectangle((WIDTH - 3, y0, WIDTH - 1, y1), fill=COLORS["panel"])
        d.rectangle((WIDTH - 3, top, WIDTH - 1, top + bar), fill=COLORS["dim"])
