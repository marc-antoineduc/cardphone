"""
Les écrans de l'appli. Chaque page sait :
    - se dessiner          render(img, d, t)
    - réagir aux touches   on_key(actions, names, char) -> True si la touche est utilisée
    - dire quoi afficher en bas   hints()
L'écran d'appel (CallView) passe par-dessus les pages tant qu'il y a un appel,
et la fiche contact (NameEditor) par-dessus les pages quand on nomme un numéro.
Les textos (page Textos et conversation) sont dans sms_pages.py.

Les pages ne parlent jamais à baresip : elles demandent au service (app.command),
et lisent ce qu'il raconte (app.state, app.history). Les contacts sont dans app.contacts.
"""

import re
import subprocess
import time

from common import (CALLER_NAME_MAX, caller_name_ok, format_duration, is_private, number_key, peer_user,
                    pretty_number)
from i18n import LANG_NAMES, LANGS, tr
from region import region_of
from ui import (BOTTOM, COLORS, HEIGHT, TOP, WIDTH, ScrollList, button, call_arrow, dot, fit_text, font)


def caller_lines(call, contacts=None):
    """(ligne principale, numéro) pour un appel ou une entrée d'historique.
    Ordre de préférence : nom du contact, nom envoyé par voip.ms (CNAM), numéro."""
    peer, name = call.get("peer", ""), (call.get("name") or "").strip()
    if is_private(peer, name):
        return tr("Private number"), ""
    number = pretty_number(peer)
    contact = contacts.name_for(peer) if contacts else ""
    if contact:
        return contact, number
    if name and not re.fullmatch(r"[\d\s()+\-.]+", name) and name.lower() != peer_user(peer).lower():
        return name, number
    return number, ""


def caller_history(history, peer):
    """Texte « 3 appels avant · dernier hier 14:32 », ou « Nouveau numéro »."""
    key = number_key(peer)
    if not key:
        return ""
    past = [h for h in history if number_key(h.get("peer")) == key]
    if not past:
        return tr("New number")
    count = len(past)
    label = tr("1 previous call") if count == 1 else tr("{n} previous calls").format(n=count)
    return f"{label} · {tr('last')} {when(max(h['time'] for h in past), lower=True)}"


def when(timestamp, lower=False):
    """14:32 aujourd'hui, « Hier 14:32 » (ou « hier 14:32 » en milieu de phrase), sinon 07/12 14:32."""
    t = time.localtime(timestamp)
    today = time.localtime()
    hm = time.strftime("%H:%M", t)
    if t.tm_yday == today.tm_yday and t.tm_year == today.tm_year:
        return hm
    if time.localtime(time.time() - 86400).tm_yday == t.tm_yday:
        yesterday = tr("Yesterday")
        return f"{yesterday.lower() if lower else yesterday} {hm}"
    return time.strftime("%d/%m ", t) + hm


def group_digits(number):
    """5145551234 -> « 514 555 1234 » pendant la frappe (plus facile à relire)."""
    if number.isdigit() and len(number) in (10, 11):
        n = number[-10:]
        return ("1 " if len(number) == 11 else "") + f"{n[:3]} {n[3:6]} {n[6:]}"
    return number


def history_kind(entry):
    if entry.get("direction") == "out":
        return "out"
    if entry.get("answered"):
        return "in"
    return "declined" if entry.get("declined") else "missed"


class Page:
    title = ""

    def __init__(self, app):
        self.app = app

    def on_show(self):
        pass

    def on_key(self, actions, names, char):
        return False

    def header(self):
        """Titre du bandeau, si la page veut autre chose que son nom."""
        return None

    def hints(self):
        return f"{tr('← → pages')}  {tr('Esc quit')}"

    def render(self, img, d, t):
        pass


# ---------------------------------------------------------------------- #
class PhonePage(Page):
    title = "Phone"

    def __init__(self, app):
        super().__init__(app)
        self.number = ""

    def no_account(self):
        return self.app.service_ok and (self.app.state or {}).get("service") == "no_account"

    def hints(self):
        if self.number:
            return f"↵ {tr('call')}  T {tr('text')}  A {tr('contact')}  Esc {tr('clear')}"
        if self.no_account():
            return f"↵ {tr('add account')}  {tr('← → pages')}  {tr('Esc quit')}"
        return f"{tr('0-9 dial  ↵ call')}  {tr('← → pages')}  {tr('Esc quit')}"

    def on_key(self, actions, names, char):
        if char and (char.isdigit() or char in "+*#"):
            if len(self.number) < 24:
                self.number += char
            return True
        if not self.number:
            if "enter" in actions and self.no_account():
                self.app.account.open()
                return True
            return False
        if "erase" in actions:
            self.number = self.number[:-1]
        elif "esc" in actions:
            self.number = ""
        elif "enter" in actions:
            if self.app.command("dial", number=self.number).get("ok"):
                self.number = ""
        elif "KEY_A" in names:
            self.app.editor.open(self.number)
        elif "KEY_T" in names:
            self.app.open_conversation(self.number)
        return True  # pendant la frappe, les autres touches ne changent pas de page

    def render(self, img, d, t):
        st, app = self.app.state or {}, self.app
        if not app.service_ok:
            color, label, sub = COLORS["red"], tr("Service stopped"), \
                tr("Start it in Settings, or: systemctl --user start cardphone")
        elif st.get("service") == "no_account":
            color, label, sub = COLORS["orange"], tr("No SIP account"), \
                tr("Press ↵ to add your SIP account.")
        elif st.get("registered"):
            color, label, sub = COLORS["green"], tr("Connected"), st.get("aor", "").replace("sip:", "")
        elif st.get("reg_error") and st.get("service") == "running":
            color, label, sub = COLORS["red"], tr("Not connected"), st["reg_error"]
        else:
            color, label, sub = COLORS["gold"], tr("Connecting…"), st.get("aor", "").replace("sip:", "")
        dot(d, 14, 36, color)
        d.text((24, 36), label, font=font(13, True), fill=COLORS["text"], anchor="lm")
        if st.get("dnd") and app.service_ok:
            badge = tr("Do not disturb")
            w = d.textlength(badge, font=font(10, True)) + 12
            d.rounded_rectangle((WIDTH - 10 - w, 28, WIDTH - 10, 44), radius=8, outline=COLORS["orange"])
            d.text((WIDTH - 10 - w / 2, 36), badge, font=font(10, True), fill=COLORS["orange"], anchor="mm")
        d.text((24, 53), fit_text(d, sub, font(10), WIDTH - 34), font=font(10), fill=COLORS["dim"], anchor="lm")

        # Champ du numéro à composer
        d.text((12, 70), tr("Number to call"), font=font(10), fill=COLORS["dim"], anchor="lm")
        border = COLORS["accent"] if self.number else COLORS["bar_bg"]
        d.rounded_rectangle((10, 78, WIDTH - 10, 104), radius=6, fill=COLORS["panel"], outline=border)
        if self.number:
            shown = fit_text(d, group_digits(self.number), font(17, "mono"), WIDTH - 40)
            d.text((20, 91), shown, font=font(17, "mono"), fill=COLORS["text"], anchor="lm")
            if int(t * 2) % 2 == 0:
                cx = 20 + d.textlength(shown, font=font(17, "mono")) + 2
                d.rectangle((cx, 83, cx + 1, 99), fill=COLORS["accent"])
            # Qui est-ce ? (contact connu, sinon la région du numéro)
            who = app.contacts.name_for(self.number) or region_of(self.number)
            if who:
                d.text((WIDTH - 18, 91), fit_text(d, who, font(10, True), 110), font=font(10, True),
                       fill=COLORS["accent"], anchor="rm")
        else:
            d.text((20, 91), tr("Type a number"), font=font(12), fill=COLORS["dim"], anchor="lm")

        # Appels manqués, ou dernier appel
        missed = st.get("missed", 0) if app.service_ok else 0
        if missed:
            dot(d, 16, 122, COLORS["red"], 3)
            text = f"{missed} {tr('missed call' if missed == 1 else 'missed calls')}"
            d.text((26, 122), text, font=font(12, True), fill=COLORS["red"], anchor="lm")
        elif app.history:
            last = app.history[0]
            main, _ = caller_lines(last, app.contacts)
            call_arrow(d, 12, 117, history_kind(last))
            text = f"{tr('Last call')} · {main} · {when(last['time'])}"
            d.text((28, 122), fit_text(d, text, font(11), WIDTH - 40), font=font(11),
                   fill=COLORS["text"], anchor="lm")
        else:
            d.text((12, 122), tr("No calls yet"), font=font(11), fill=COLORS["dim"], anchor="lm")
        unread = st.get("unread_sms", 0) if app.service_ok else 0
        if unread:  # textos non lus (la page Textos est juste à droite)
            dot(d, 16, 141, COLORS["accent"], 3)
            text = tr("1 new text") if unread == 1 else tr("{n} new texts").format(n=unread)
            d.text((26, 141), f"{text}  →", font=font(11, True), fill=COLORS["accent"], anchor="lm")
        elif st.get("volume") is not None:
            d.text((12, 141), f"{tr('Volume')} {st['volume']} %", font=font(10), fill=COLORS["dim"], anchor="lm")


# ---------------------------------------------------------------------- #
class ContactsPage(Page):
    title = "Contacts"
    ROW_H = 18

    def __init__(self, app):
        super().__init__(app)
        self.list = ScrollList()
        self.confirm_delete = None   # (numéro, heure) : ⌫ une 2e fois pour confirmer

    def hints(self):
        if self.app.contacts.names:
            return f"↵ {tr('call')}  T {tr('text')}  E {tr('rename')}  ⌫ {tr('delete')}"
        return tr("← → pages")

    def on_key(self, actions, names, char):
        items = self.app.contacts.sorted()
        if "up" in actions:
            self.list.move(-1, len(items))
        elif "down" in actions:
            self.list.move(1, len(items))
        elif not items:
            return False
        elif "enter" in actions:
            self.app.command("dial", number=items[self.list.selected][0])
        elif "KEY_E" in names:
            self.app.editor.open(items[self.list.selected][0])
        elif "KEY_T" in names:
            self.app.open_conversation(items[self.list.selected][0])
        elif "erase" in actions:
            number, name = items[self.list.selected]
            if self.confirm_delete and self.confirm_delete[0] == number and time.time() - self.confirm_delete[1] < 3:
                self.app.contacts.set(number, "")
                self.app.flash(tr("Contact removed"))
                self.confirm_delete = None
            else:
                self.confirm_delete = (number, time.time())
                self.app.flash(tr("⌫ again to delete {name}").format(name=name), 3)
        else:
            return False
        return True

    def render(self, img, d, t):
        items = self.app.contacts.sorted()
        if not items:
            d.text((WIDTH // 2, 70), tr("No contacts yet"), font=font(13), fill=COLORS["dim"], anchor="mm")
            d.text((WIDTH // 2, 96), tr("Press A on a call in History,"), font=font(10), fill=COLORS["dim"], anchor="mm")
            d.text((WIDTH // 2, 110), tr("or after typing a number."), font=font(10), fill=COLORS["dim"], anchor="mm")
            return
        y0 = TOP + 3
        rows = (BOTTOM - y0) // self.ROW_H
        for row, i in enumerate(self.list.visible(len(items), rows)):
            number, name = items[i]
            y = y0 + row * self.ROW_H
            if i == self.list.selected:
                d.rectangle((0, y, WIDTH - 5, y + self.ROW_H - 1), fill=COLORS["select"])
            right = pretty_number(number)
            right_w = d.textlength(right, font=font(10))
            d.text((WIDTH - 10, y + 9), right, font=font(10), fill=COLORS["dim"], anchor="rm")
            d.text((10, y + 9), fit_text(d, name, font(12, True), WIDTH - 30 - right_w), font=font(12, True),
                   fill=COLORS["text"], anchor="lm")
        self.list.draw_scrollbar(d, len(items), rows, y0, BOTTOM)


# ---------------------------------------------------------------------- #
class HistoryPage(Page):
    title = "History"
    ROW_H = 18

    def __init__(self, app):
        super().__init__(app)
        self.list = ScrollList()

    def on_show(self):
        self.list.selected = 0
        if (self.app.state or {}).get("missed"):
            self.app.command("seen", quiet=True)

    def hints(self):
        return f"↵ {tr('call back')}  T {tr('text')}  A {tr('contact')}  {tr('← → pages')}"

    def on_key(self, actions, names, char):
        count = len(self.app.history)
        if "up" in actions:
            self.list.move(-1, count)
        elif "down" in actions:
            self.list.move(1, count)
        elif count and ("enter" in actions or names & {"KEY_A", "KEY_T"}):
            entry = self.app.history[self.list.selected]
            if is_private(entry.get("peer"), entry.get("name")):
                self.app.flash(tr("Private number"))
            elif "enter" in actions:
                self.app.command("dial", number=peer_user(entry["peer"]))
            elif "KEY_T" in names:
                self.app.open_conversation(peer_user(entry["peer"]))
            else:
                self.app.editor.open(peer_user(entry["peer"]), entry.get("name", ""))
        else:
            return False
        return True

    def render(self, img, d, t):
        history = self.app.history
        if not history:
            d.text((WIDTH // 2, 85), tr("No calls yet"), font=font(13), fill=COLORS["dim"], anchor="mm")
            return
        y0 = TOP + 3
        rows = (BOTTOM - y0) // self.ROW_H
        for row, i in enumerate(self.list.visible(len(history), rows)):
            entry, y = history[i], y0 + row * self.ROW_H
            if i == self.list.selected:
                d.rectangle((0, y, WIDTH - 5, y + self.ROW_H - 1), fill=COLORS["select"])
            kind = history_kind(entry)
            call_arrow(d, 8, y + 4, kind)
            main, _ = caller_lines(entry, self.app.contacts)
            if entry.get("duration"):
                right = f"{when(entry['time'])} · {format_duration(entry['duration'])}"
            elif kind == "out":
                right = f"{when(entry['time'])} · {tr('no answer')}"
            else:
                right = f"{when(entry['time'])} · {tr('missed' if kind == 'missed' else 'declined')}"
            right_w = d.textlength(right, font=font(10))
            d.text((WIDTH - 10, y + 9), right, font=font(10), anchor="rm",
                   fill=COLORS["red"] if kind == "missed" else COLORS["dim"])
            d.text((26, y + 9), fit_text(d, main, font(12, True), WIDTH - 46 - right_w), font=font(12, True),
                   fill=COLORS["red"] if kind == "missed" else COLORS["text"], anchor="lm")
        self.list.draw_scrollbar(d, len(history), rows, y0, BOTTOM)


# ---------------------------------------------------------------------- #
class SettingsPage(Page):
    title = "Settings"
    ROWS = ["lang", "caller_name", "dnd", "auto_open", "sms_open", "volume", "service", "account"]
    ROW_H = 18
    VERSION = "0.4.0"

    def __init__(self, app):
        super().__init__(app)
        self.cursor = 0
        self.list = ScrollList()   # 7 lignes à l'écran : la liste défile

    def header(self):
        return f"{tr(self.title)} · v{self.VERSION}"

    def hints(self):
        if self.ROWS[self.cursor] == "volume":
            return f"{tr('- + volume')}  {tr('← → pages')}"
        return f"{tr('↑↓ choose  ↵ change')}  {tr('← → pages')}"

    def on_key(self, actions, names, char):
        row, st = self.ROWS[self.cursor], self.app.state or {}
        if "up" in actions:
            self.cursor = max(0, self.cursor - 1)
        elif "down" in actions:
            self.cursor = min(len(self.ROWS) - 1, self.cursor + 1)
        elif "vol_down" in actions or "vol_up" in actions:
            self.app.command("volume", delta=10 if "vol_up" in actions else -10)
        elif "enter" in actions:
            if row == "lang":
                self.app.set_language(LANGS[(LANGS.index(self.app.lang) + 1) % len(LANGS)])
            elif row == "dnd":
                self.app.command("dnd", on=not st.get("dnd"))
            elif row in ("auto_open", "sms_open"):
                self.app.set_setting(row, not self.app.settings.get(row, True))
            elif row == "caller_name":
                self.app.editor.open_caller_name(st.get("caller_name", ""))
            elif row == "account":
                self.app.account.open()
            elif row == "service":
                self.app.flash(tr("Restarting…"))
                if self.app.service_ok:
                    self.app.command("restart")
                else:
                    subprocess.run(["systemctl", "--user", "restart", "cardphone"], capture_output=True)
        else:
            return False
        return True

    def render(self, img, d, t):
        st, app = self.app.state or {}, self.app
        y0 = TOP + 5
        rows = (BOTTOM - y0) // self.ROW_H
        self.list.selected = self.cursor
        for slot, i in enumerate(self.list.visible(len(self.ROWS), rows)):
            row = self.ROWS[i]
            y = y0 + slot * self.ROW_H
            if i == self.cursor:
                d.rounded_rectangle((4, y, WIDTH - 4, y + self.ROW_H - 3), radius=4, fill=COLORS["select"])
            cy = y + (self.ROW_H - 3) // 2
            color = COLORS["text"]
            if row == "lang":
                label, value = tr("Language"), LANG_NAMES[app.lang]
            elif row == "caller_name":
                label, value = tr("Caller name"), st.get("caller_name") or "—"
            elif row == "dnd":
                on = bool(st.get("dnd"))
                label, value = tr("Do not disturb"), tr("On" if on else "Off")
                color = COLORS["orange"] if on else COLORS["text"]
            elif row == "auto_open":
                label, value = tr("Open call screen on ring"), tr("On" if app.settings.get("auto_open", True) else "Off")
            elif row == "sms_open":
                label, value = tr("Open new texts"), tr("On" if app.settings.get("sms_open", True) else "Off")
            elif row == "volume":
                label = tr("Volume")
                vol = st.get("volume")
                value = f"{vol} %" if vol is not None else "—"
                if vol is not None:
                    bx = WIDTH - 130
                    d.rounded_rectangle((bx, cy - 3, bx + 60, cy + 3), radius=3, fill=COLORS["bar_bg"])
                    d.rounded_rectangle((bx, cy - 3, bx + max(6, round(60 * min(vol, 100) / 100)), cy + 3),
                                        radius=3, fill=COLORS["accent"])
            elif row == "service":
                label = tr("Service")
                if app.service_ok:
                    status = tr("Connected") if st.get("registered") else tr("Not connected")
                    value = f"{status} · ↵ {tr('restart')}"
                    color = COLORS["green"] if st.get("registered") else COLORS["orange"]
                else:
                    value, color = f"{tr('Service stopped')} · ↵ {tr('start')}", COLORS["red"]
            else:
                label = tr("SIP account")
                value = st.get("aor", "").replace("sip:", "") or f"↵ {tr('add')}"
                color = COLORS["dim"] if st.get("aor") else COLORS["orange"]
            d.text((12, cy), label, font=font(11), fill=COLORS["dim"], anchor="lm")
            label_w = d.textlength(label, font=font(11))
            d.text((WIDTH - 12, cy), fit_text(d, value, font(11, True), WIDTH - 40 - label_w),
                   font=font(11, True), fill=color, anchor="rm")
        self.list.draw_scrollbar(d, len(self.ROWS), rows, y0, BOTTOM)


# ---------------------------------------------------------------------- #
class NameEditor:
    """Fiche contact : donner un nom à un numéro (Entrée enregistre, Esc annule, vide = retirer).
    Sert aussi au « Nom affiché » des Réglages (open_caller_name) : le nom que voient les gens
    qu'on appelle. Le service l'écrit dans le compte SIP et relance baresip."""

    def __init__(self, app):
        self.app = app
        self.active = False
        self.kind = "contact"   # contact | caller
        self.number = ""
        self.text = ""

    def open_caller_name(self, current):
        self.kind, self.number, self.text, self.active = "caller", "", current or "", True

    def title(self):
        return tr("Caller name") if self.kind == "caller" else tr("Contact")

    def open(self, number, suggestion=""):
        if not number_key(number):
            return
        self.kind, self.number, self.active = "contact", number, True
        # Nom actuel du contact, sinon le nom envoyé par voip.ms (s'il ressemble à un nom)
        current = self.app.contacts.name_for(number)
        if not current and suggestion and not re.fullmatch(r"[\d\s()+\-.]+", suggestion) \
                and suggestion.lower() not in ("anonymous", "unknown"):
            current = suggestion.title()
        self.text = current

    def on_key(self, actions, names, char):
        if "enter" in actions:
            if self.kind == "caller":
                self._save_caller_name()
            else:
                existed = bool(self.app.contacts.name_for(self.number))
                self.app.contacts.set(self.number, self.text)
                if self.text.strip():
                    self.app.flash(tr("Contact saved"))
                elif existed:
                    self.app.flash(tr("Contact removed"))
            self.active = False
        elif "KEY_ESC" in names:
            self.active = False
        elif "erase" in actions:
            self.text = self.text[:-1]
        elif char and self.kind == "caller":
            if caller_name_ok(self.text + char):   # 15 caractères, sans accents ni guillemets
                self.text += char
        elif char and len(self.text) < 32:
            self.text += char

    def _save_caller_name(self):
        name = " ".join(self.text.split())
        reply = self.app.command("caller_name", name=name)   # une erreur s'affiche toute seule
        if not reply.get("ok"):
            return
        if reply.get("later"):
            self.app.flash(tr("Name changes after the call"))
        elif name:
            self.app.flash(tr("Caller name: {name}").format(name=name))
        else:
            self.app.flash(tr("Caller name removed"))

    def hints(self):
        empty = tr("empty = none") if self.kind == "caller" else tr("empty = remove")
        return f"↵ {tr('save')}  Esc {tr('cancel')}  ({empty})"

    def render(self, img, d, t):
        if self.kind == "caller":
            d.text((12, 36), tr("Caller name"), font=font(12, True), fill=COLORS["accent"], anchor="lm")
            d.text((12, 56), tr("What people you call see."), font=font(11), fill=COLORS["dim"], anchor="lm")
        else:
            d.text((12, 36), tr("Contact name"), font=font(12, True), fill=COLORS["accent"], anchor="lm")
            number = pretty_number(self.number)
            where = region_of(self.number)
            d.text((12, 56), fit_text(d, number + (f" · {where}" if where else ""), font(11), WIDTH - 24),
                   font=font(11), fill=COLORS["dim"], anchor="lm")
        d.rounded_rectangle((10, 74, WIDTH - 10, 100), radius=6, fill=COLORS["panel"], outline=COLORS["accent"])
        shown = self.text
        while shown and d.textlength(shown, font=font(15, True)) > WIDTH - 44:
            shown = shown[1:]  # on garde la fin visible pendant la frappe
        d.text((20, 87), shown, font=font(15, True), fill=COLORS["text"], anchor="lm")
        if int(t * 2) % 2 == 0:
            cx = 20 + d.textlength(shown, font=font(15, True)) + 2
            d.rectangle((cx, 79, cx + 1, 95), fill=COLORS["accent"])
        if not self.text:
            d.text((32, 87), tr("Type a name"), font=font(12), fill=COLORS["dim"], anchor="lm")
        if self.kind == "caller":
            full = len(self.text) >= CALLER_NAME_MAX
            d.text((WIDTH - 12, 116), f"{len(self.text)}/{CALLER_NAME_MAX}", font=font(10, True), anchor="rm",
                   fill=COLORS["orange"] if full else COLORS["dim"])
            d.text((12, 116), tr("Shift for capitals. No accents."), font=font(10), fill=COLORS["dim"], anchor="lm")
            d.text((12, 130), fit_text(d, tr("Some phones never show the name."), font(10), WIDTH - 24),
                   font=font(10), fill=COLORS["dim"], anchor="lm")
            return
        d.text((12, 116), tr("Shift for capitals."), font=font(10), fill=COLORS["dim"], anchor="lm")
        d.text((12, 130), tr("The name shows when this number calls."), font=font(10), fill=COLORS["dim"], anchor="lm")


# ---------------------------------------------------------------------- #
class CallView:
    """L'écran d'appel : par-dessus tout le reste tant qu'un appel existe."""

    def __init__(self, app):
        self.app = app
        self.dismissed = None   # appel terminé déjà fermé par une touche

    @staticmethod
    def _key(call):
        return (call.get("id"), call.get("started"))

    def showing(self, call):
        return bool(call) and not (call["state"] == "ended" and self.dismissed == self._key(call))

    def on_key(self, actions, names, char, call):
        state, incoming = call["state"], call["direction"] == "in"
        if state == "ended":
            self.dismissed = self._key(call)
        elif incoming and state == "ringing" and "enter" in actions:
            self.app.command("accept")
        elif "esc" in actions or "erase" in actions:
            self.app.command("hangup")
        elif "mute" in actions and state == "active":
            self.app.command("mute")
        elif actions & {"up", "vol_up"}:
            self.app.command("volume", delta=10)
        elif actions & {"down", "vol_down"}:
            self.app.command("volume", delta=-10)
        return True  # l'écran d'appel garde toutes les touches

    def hints(self, call):
        if call["state"] == "ended":
            return tr("any key: close")
        if call["state"] == "active":
            return f"{tr('M mic')}  {tr('↑↓ volume')}"
        return tr("↑↓ volume")

    def render(self, img, d, t, call):
        st = self.app.state or {}
        state, incoming = call["state"], call["direction"] == "in"
        if state == "ringing" and incoming:
            label, color = tr("Incoming call"), COLORS["accent"] if int(t * 2) % 2 else COLORS["gold"]
        elif state == "calling":
            label, color = tr("Calling…"), COLORS["accent"]
        elif state == "ringing":
            label, color = tr("Ringing…"), COLORS["accent"]
        elif state == "active":
            label, color = tr("In call"), COLORS["green"]
        elif call.get("answered"):
            label, color = tr("Call ended"), COLORS["dim"]
        elif incoming:
            label, color = (tr("Declined"), COLORS["dim"]) if call.get("declined") else (tr("Missed call"), COLORS["red"])
        else:
            label, color = tr("no answer").capitalize(), COLORS["dim"]

        d.text((WIDTH // 2, 36), label, font=font(12, True), fill=color, anchor="mm")
        # Anneaux qui « sonnent » autour d'un point, à gauche du texte, pendant la sonnerie
        if state in ("ringing", "calling"):
            x = WIDTH // 2 - d.textlength(label, font=font(12, True)) / 2 - 16
            phase = (t * 1.5) % 1
            dot(d, x, 36, color, 3)
            for k in range(2):
                r = 4 + ((phase + k / 2) % 1) * 7
                d.ellipse((x - r, 36 - r, x + r, 36 + r), outline=COLORS["bar_bg"])

        # Qui appelle : contact / nom voip.ms / numéro, puis numéro et région
        main, number = caller_lines(call, self.app.contacts)
        where = region_of(call.get("peer", ""))
        sub = " · ".join(part for part in (number, where) if part)
        d.text((WIDTH // 2, 61), fit_text(d, main, font(22, True), WIDTH - 20), font=font(22, True),
               fill=COLORS["text"], anchor="mm")
        if sub:
            d.text((WIDTH // 2, 84), fit_text(d, sub, font(12), WIDTH - 20), font=font(12),
                   fill=COLORS["dim"], anchor="mm")

        if state == "active" and call.get("answered"):
            d.text((WIDTH // 2, 106), format_duration(time.time() - call["answered"]), font=font(18, "mono"),
                   fill=COLORS["green"], anchor="mm")
        elif state == "ended" and call.get("answered") and call.get("ended"):
            d.text((WIDTH // 2, 106), format_duration(call["ended"] - call["answered"]), font=font(16, "mono"),
                   fill=COLORS["dim"], anchor="mm")
        elif state != "ended":
            # Déjà vu ? (l'historique ne contient pas encore cet appel)
            seen = caller_history(self.app.history, call.get("peer", ""))
            if seen:
                d.text((WIDTH // 2, 104), fit_text(d, seen, font(11), WIDTH - 20), font=font(11),
                       fill=COLORS["accent"] if seen == tr("New number") else COLORS["dim"], anchor="mm")

        if state == "ringing" and incoming:
            button(d, (14, 124, 152, 148), f"↵ {tr('Answer')}", COLORS["green_dark"])
            button(d, (168, 124, 306, 148), f"Esc {tr('Decline')}", COLORS["red_dark"])
        elif state != "ended":
            button(d, (95, 124, 225, 148), f"Esc {tr('Hang up')}", COLORS["red_dark"])
            if state == "active":
                muted = st.get("muted")
                d.text((10, 136), tr("Mic off") if muted else tr("Mic on"), font=font(10, True), anchor="lm",
                       fill=COLORS["red"] if muted else COLORS["dim"])
            if st.get("volume") is not None:
                d.text((WIDTH - 10, 136), f"{tr('Volume')} {st['volume']} %", font=font(10), anchor="rm",
                       fill=COLORS["dim"])
