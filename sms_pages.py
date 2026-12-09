"""
Les textos : la page Textos (liste des conversations) et l'écran d'une conversation.

Les textos sont rangés par le service dans ~/.local/share/cardphone/messages.json, du plus
ancien au plus récent :
    {"id", "time", "direction": "in" | "out", "peer", "text", "read",
     "status": "sending" | "sent" | "failed" (envoyés seulement), "error"}
L'appli lit ce fichier (app.messages) et demande au service d'envoyer, de marquer lu ou
de supprimer (commandes sms_send, sms_read, sms_delete).

Une conversation, c'est tous les textos d'un même numéro (common.conversation_key).
"""

import math
import time

from PIL import Image, ImageDraw

from common import conversation_key, number_key, pretty_number
from i18n import tr
from pages import Page, group_digits, when
from region import region_of
from ui import BOTTOM, COLORS, TOP, WIDTH, ScrollList, dot, fit_text, font, wrap_text

SMS_MAX = 480          # comme le service (daemon.py)


def sms_count(text):
    """Nombre de SMS facturés : 160 caractères pour un seul, 153 par morceau au-delà."""
    n = len(text)
    return 1 if n <= 160 else math.ceil(n / 153)


def can_text(key):
    """voip.ms n'envoie qu'aux numéros à 10 chiffres (Canada, États-Unis). L'indicatif régional
    ne commence jamais par 0 ou 1."""
    key = number_key(key or "")
    return len(key) == 10 and key.isdigit() and key[0] not in "01"


def display_name(app, key):
    return app.contacts.name_for(key) or pretty_number(key)


def conversations(messages):
    """[{key, last, unread}] du plus récent au plus ancien."""
    groups = {}
    for m in messages:
        key = conversation_key(m.get("peer"))
        group = groups.setdefault(key, {"key": key, "last": m, "unread": 0})
        group["last"] = m
        if m.get("direction") == "in" and not m.get("read"):
            group["unread"] += 1
    return sorted(groups.values(), key=lambda g: g["last"].get("time", 0), reverse=True)


# ---------------------------------------------------------------------- #
class MessagesPage(Page):
    title = "Messages"
    ROW_H = 31

    def __init__(self, app):
        super().__init__(app)
        self.list = ScrollList()
        self.confirm_delete = None   # (conversation, heure) : ⌫ une 2e fois pour confirmer

    def items(self):
        return self.app.conversations()

    def header(self):
        unread = (self.app.state or {}).get("unread_sms", 0)
        return f"{tr(self.title)} ({unread})" if unread else None

    def hints(self):
        if self.items():
            return f"↵ {tr('open')}  N {tr('new')}  A {tr('contact')}  ⌫ {tr('delete')}"
        return f"N {tr('new text')}  {tr('← → pages')}"

    def on_key(self, actions, names, char):
        items = self.items()
        if "KEY_N" in names:
            self.app.conversation.open(None)
        elif "up" in actions:
            self.list.move(-1, len(items))
        elif "down" in actions:
            self.list.move(1, len(items))
        elif not items:
            return False
        elif "enter" in actions:
            self.app.conversation.open(items[self.list.selected]["key"])
        elif "KEY_A" in names:
            self.app.editor.open(items[self.list.selected]["key"])
        elif "erase" in actions:
            key = items[self.list.selected]["key"]
            if self.confirm_delete and self.confirm_delete[0] == key and time.time() - self.confirm_delete[1] < 3:
                if self.app.command("sms_delete", peer=key).get("ok"):
                    self.app.flash(tr("Conversation deleted"))
                self.confirm_delete = None
            else:
                self.confirm_delete = (key, time.time())
                self.app.flash(tr("⌫ again to delete {name}").format(name=display_name(self.app, key)), 3)
        else:
            return False
        return True

    def render(self, img, d, t):
        items = self.items()
        if not items:
            d.text((WIDTH // 2, 74), tr("No texts yet"), font=font(13), fill=COLORS["dim"], anchor="mm")
            d.text((WIDTH // 2, 98), tr("Press N to write one,"), font=font(10), fill=COLORS["dim"], anchor="mm")
            d.text((WIDTH // 2, 112), tr("or T on a contact or a call."), font=font(10), fill=COLORS["dim"],
                   anchor="mm")
            return
        y0 = TOP + 2
        rows = (BOTTOM - y0) // self.ROW_H
        for row, i in enumerate(self.list.visible(len(items), rows)):
            conv, y = items[i], y0 + row * self.ROW_H
            last, unread = conv["last"], conv["unread"]
            if i == self.list.selected:
                d.rectangle((0, y, WIDTH - 5, y + self.ROW_H - 2), fill=COLORS["select"])
            if unread:
                dot(d, 10, y + 9, COLORS["accent"], 3)
            right = when(last.get("time", 0))
            right_w = d.textlength(right, font=font(10))
            d.text((WIDTH - 10, y + 9), right, font=font(10), anchor="rm",
                   fill=COLORS["accent"] if unread else COLORS["dim"])
            name = display_name(self.app, conv["key"])
            if unread > 1:
                name = f"{name} ({unread})"
            d.text((20, y + 9), fit_text(d, name, font(12, True), WIDTH - 40 - right_w), font=font(12, True),
                   fill=COLORS["accent"] if unread else COLORS["text"], anchor="lm")
            preview = " ".join(last.get("text", "").split())
            if last.get("direction") == "out":
                status = last.get("status")
                prefix = tr("Not sent") + " · " if status == "failed" else tr("You: ")
                preview = prefix + preview
            d.text((20, y + 22), fit_text(d, preview, font(10), WIDTH - 32), font=font(10), anchor="lm",
                   fill=COLORS["red"] if last.get("status") == "failed" else
                   (COLORS["text"] if unread else COLORS["dim"]))
        self.list.draw_scrollbar(d, len(items), rows, y0, BOTTOM)


# ---------------------------------------------------------------------- #
class ConversationView:
    """Une conversation : les bulles (reçus à gauche, envoyés à droite) et la zone d'écriture.

    Ouverte sans numéro (touche N), elle demande d'abord à qui écrire (étape « to »)."""

    AREA_TOP, AREA_BOTTOM = TOP + 2, 124      # zone des bulles
    BUBBLE_W = 222
    LINE_H = 13
    GAP = 5
    SCROLL_STEP = 26

    def __init__(self, app):
        self.app = app
        self.active = False
        self.stage = "compose"   # "to" (choisir le numéro) ou "compose"
        self.key = None          # conversation_key
        self.number = ""         # étape « to »
        self.contact_index = -1
        self.text = ""
        self.drafts = {}         # brouillons gardés quand on ferme une conversation
        self.scroll = 0          # pixels remontés depuis le bas (0 = derniers textos)
        self.max_scroll = 0
        self.unread_until_key = False  # ouverte par le service : « lu » seulement après une touche
        self._layout_cache = {}

    # ------------------------------------------------------------------ ouvrir / fermer
    def open(self, key=None, mark_read=True):
        self.active, self.scroll = True, 0
        self.unread_until_key = not mark_read
        if key:
            self._enter(key)
        else:
            self.stage, self.key, self.number, self.contact_index, self.text = "to", None, "", -1, ""

    def _enter(self, key):
        self.stage, self.key = "compose", key
        self.text = self.drafts.get(key, "")
        if not self.unread_until_key:
            self.mark_read()

    def close(self):
        if self.key and self.text.strip():
            self.drafts[self.key] = self.text
        elif self.key:
            self.drafts.pop(self.key, None)
        self.active = False

    def mark_read(self):
        if any(m.get("direction") == "in" and not m.get("read") for m in self.messages()):
            self.app.command("sms_read", quiet=True, peer=self.key)

    def messages(self):
        return [m for m in self.app.messages if conversation_key(m.get("peer")) == self.key]

    # ------------------------------------------------------------------ touches
    def on_key(self, actions, names, char):
        if self.unread_until_key:  # quelqu'un est bien là : maintenant c'est lu
            self.unread_until_key = False
            self.mark_read()
        if self.stage == "to":
            return self._on_key_to(actions, names, char)
        if "KEY_UP" in names or (not self.text and "up" in actions):
            self.scroll = min(self.max_scroll, self.scroll + self.SCROLL_STEP)
        elif "KEY_DOWN" in names or (not self.text and "down" in actions):
            self.scroll = max(0, self.scroll - self.SCROLL_STEP)
        elif "enter" in actions:
            if self.text.strip():
                self.send()
            elif self.failed_last():
                self.resend(self.failed_last())
        elif "KEY_ESC" in names:
            self.close()
        elif "erase" in actions:
            self.text = self.text[:-1]
        elif char and can_text(self.key):
            if len(self.text) < SMS_MAX:
                self.text += char
            else:
                self.app.flash(tr("message too long"))
        return True  # la conversation garde toutes les touches (lettres comprises)

    def _on_key_to(self, actions, names, char):
        contacts = [(n, name) for n, name in self.app.contacts.sorted() if can_text(number_key(n))]
        if char and char.isdigit():
            if len(self.number) < 11:
                self.number += char
                self.contact_index = -1
        elif "erase" in actions:
            self.number = self.number[:-1]
            self.contact_index = -1
        elif "KEY_ESC" in names:
            self.active = False
        elif actions & {"up", "down"} and contacts:
            step = -1 if "up" in actions else 1
            self.contact_index = (self.contact_index + step) % len(contacts) if self.contact_index >= 0 \
                else (len(contacts) - 1 if step < 0 else 0)
            self.number = number_key(contacts[self.contact_index][0])
        elif "enter" in actions:
            key = number_key(self.number)
            if can_text(key):
                self._enter(key)
            else:
                self.app.flash(tr("Texts go to 10-digit numbers only"))
        return True

    def send(self):
        text = self.text.strip()
        if not text:
            return
        if self.app.command("sms_send", to=self.key, text=text).get("ok"):
            self.text = ""
            self.drafts.pop(self.key, None)
            self.scroll = 0

    def failed_last(self):
        """Le dernier texto de la conversation, s'il est envoyé et raté (↵ le renvoie)."""
        messages = self.messages()
        last = messages[-1] if messages else None
        return last if last and last.get("direction") == "out" and last.get("status") == "failed" else None

    def resend(self, message):
        self.app.command("sms_send", to=self.key, text=message.get("text", ""), replace=message.get("id"))
        self.scroll = 0

    # ------------------------------------------------------------------ dessin
    def title(self, d):
        if self.stage == "to":
            return tr("New text")
        return fit_text(d, display_name(self.app, self.key), font(11), 130)

    def hints(self):
        if self.stage == "to":
            return f"{tr('0-9 number')}  {tr('↑↓ contacts')}  ↵ {tr('next')}  Esc"
        if self.text:
            return f"↵ {tr('send')}  ⌫  Esc {tr('close')}"
        if self.failed_last():
            return f"↵ {tr('send again')}  {tr('↑↓ scroll')}  Esc {tr('close')}"
        return f"{tr('Type to write')}  {tr('↑↓ scroll')}  Esc {tr('close')}"

    def render(self, img, d, t):
        if self.stage == "to":
            return self._render_to(d, t)
        self._render_bubbles(img, d)
        self._render_compose(d, t)

    def _render_to(self, d, t):
        d.text((12, 38), tr("To"), font=font(11), fill=COLORS["dim"], anchor="lm")
        d.rounded_rectangle((10, 48, WIDTH - 10, 74), radius=6, fill=COLORS["panel"], outline=COLORS["accent"])
        if self.number:
            shown = group_digits(self.number)
            d.text((20, 61), shown, font=font(17, "mono"), fill=COLORS["text"], anchor="lm")
            cursor_x = 20 + d.textlength(shown, font=font(17, "mono")) + 2
            # La région seulement pour un numéro complet (sinon « 819555… » ressemble au Japon, +81)
            who = self.app.contacts.name_for(self.number) or \
                (region_of(self.number) if len(self.number) >= 10 else "")
            if who:
                d.text((WIDTH - 18, 61), fit_text(d, who, font(10, True), 120), font=font(10, True),
                       fill=COLORS["accent"], anchor="rm")
        else:
            d.text((20, 61), tr("Type a number"), font=font(12), fill=COLORS["dim"], anchor="lm")
            cursor_x = None
        if cursor_x and int(t * 2) % 2 == 0:
            d.rectangle((cursor_x, 53, cursor_x + 1, 69), fill=COLORS["accent"])
        d.text((12, 92), tr("Type the number, or ↑↓ for a contact."), font=font(10), fill=COLORS["dim"],
               anchor="lm")
        d.text((12, 106), tr("Texts go to 10-digit numbers only"), font=font(10), fill=COLORS["dim"],
               anchor="lm")

    def _layout(self, d, m):
        """(lignes, largeur, hauteur) d'une bulle ; gardé en mémoire (le Zero est lent)."""
        cache_key = (m.get("id") or m.get("time"), m.get("text"))
        if cache_key not in self._layout_cache:
            lines = wrap_text(d, m.get("text", ""), font(11), self.BUBBLE_W - 14)
            width = max(d.textlength(line, font=font(11)) for line in lines) + 14
            self._layout_cache[cache_key] = (lines, width, len(lines) * self.LINE_H + 7)
        return self._layout_cache[cache_key]

    def _render_bubbles(self, img, d):
        height = self.AREA_BOTTOM - self.AREA_TOP
        messages = self.messages()
        if not messages:
            name = display_name(self.app, self.key)
            where = region_of(self.key)
            d.text((WIDTH // 2, 58), fit_text(d, name, font(16, True), WIDTH - 20), font=font(16, True),
                   fill=COLORS["text"], anchor="mm")
            sub = " · ".join(p for p in (pretty_number(self.key) if name != pretty_number(self.key) else "",
                                         where) if p)
            if sub:
                d.text((WIDTH // 2, 78), fit_text(d, sub, font(11), WIDTH - 20), font=font(11),
                       fill=COLORS["dim"], anchor="mm")
            d.text((WIDTH // 2, 102), tr("No messages yet"), font=font(10), fill=COLORS["dim"], anchor="mm")
            return
        # On dessine dans une image à part : les bulles coupées en haut ne débordent pas.
        area = Image.new("RGB", (WIDTH, height), COLORS["bg"])
        ad = ImageDraw.Draw(area)
        blocks = [(m, *self._layout(ad, m)) for m in messages]
        total = sum(b[3] for b in blocks) + self.GAP * (len(blocks) - 1) + 4
        self.max_scroll = max(0, total - height)
        self.scroll = min(self.scroll, self.max_scroll)
        bottom = height - 2 + self.scroll
        for m, lines, w, h in reversed(blocks):
            top = bottom - h
            if top < height and bottom > 0:
                self._bubble(ad, m, lines, w, top, bottom)
            bottom = top - self.GAP
            if bottom < 0:
                break
        img.paste(area, (0, self.AREA_TOP))
        if self.max_scroll:  # petite barre : où on est dans la conversation
            bar = max(8, height * height // total)
            y = self.AREA_TOP + (height - bar) * (self.max_scroll - self.scroll) // self.max_scroll
            d.rectangle((WIDTH - 3, self.AREA_TOP, WIDTH - 1, self.AREA_BOTTOM), fill=COLORS["panel"])
            d.rectangle((WIDTH - 3, y, WIDTH - 1, y + bar), fill=COLORS["dim"])

    def _bubble(self, ad, m, lines, w, top, bottom):
        out = m.get("direction") == "out"
        status = m.get("status")
        if out:
            x1 = WIDTH - 8
            x0 = x1 - w
            fill = COLORS["red_dark"] if status == "failed" else COLORS["green_dark"]
        else:
            x0 = 6
            x1 = x0 + w
            fill = COLORS["panel"]
        ad.rounded_rectangle((x0, top, x1, bottom), radius=7, fill=fill)
        for i, line in enumerate(lines):
            ad.text((x0 + 7, top + 3 + i * self.LINE_H), line, font=font(11), fill=COLORS["text"])
        if out and status == "sending":
            label, color = tr("sending…"), COLORS["dim"]
        elif out and status == "failed":
            label, color = tr("not sent"), COLORS["red"]
        else:
            label, color = when(m.get("time", 0)), COLORS["dim"]
        if out:
            ad.text((x0 - 4, bottom - 1), label, font=font(9), fill=color, anchor="rd")
        else:
            ad.text((x1 + 4, bottom - 1), label, font=font(9), fill=color, anchor="ld")

    def _render_compose(self, d, t):
        box = (6, 128, WIDTH - 6, 151)
        if not can_text(self.key):
            d.text((WIDTH // 2, 139), tr("Can't reply to this sender"), font=font(10), fill=COLORS["dim"],
                   anchor="mm")
            return
        d.rounded_rectangle(box, radius=6, fill=COLORS["panel"],
                            outline=COLORS["accent"] if self.text else COLORS["bar_bg"])
        cy = (box[1] + box[3]) // 2
        right = box[2] - 7
        if self.text:
            n, parts = len(self.text), sms_count(self.text)
            counter = f"{n}/160" if parts == 1 else f"{n} · {parts} SMS"
            d.text((right, cy), counter, font=font(9), fill=COLORS["orange"] if parts > 1 else COLORS["dim"],
                   anchor="rm")
            right -= d.textlength(counter, font=font(9)) + 6
        max_w = right - (box[0] + 8)
        shown = self.text
        while shown and d.textlength(shown, font=font(12)) > max_w:
            shown = shown[1:]  # on garde la fin visible pendant la frappe
        if shown:
            d.text((box[0] + 8, cy), shown, font=font(12), fill=COLORS["text"], anchor="lm")
        else:
            d.text((box[0] + 12, cy), tr("Write a text"), font=font(12), fill=COLORS["dim"], anchor="lm")
        if int(t * 2) % 2 == 0:
            cx = box[0] + 8 + (d.textlength(shown, font=font(12)) + 1 if shown else 0)
            d.rectangle((cx, cy - 7, cx + 1, cy + 7), fill=COLORS["accent"])
