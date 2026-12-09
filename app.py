#!/usr/bin/env python3
"""
CardPhone — l'appli téléphone du Cardputer Zero.

Utilisation (sur le Zero) :
    python3 app.py            # depuis le lanceur : Téléphone, Textos, Contacts, Historique, Réglages
    python3 app.py --call     # ouvert par le service à la sonnerie : écran d'appel, puis se ferme
    python3 app.py --sms 5145550199   # ouvert par le service à l'arrivée d'un texto : la conversation
    python3 app.py --keys     # affiche le nom des touches pressées (débogage)
Sur le PC :
    python app.py --preview DOSSIER [--lang fr]   # images PNG de chaque écran, données d'exemple

L'appli ne parle pas à baresip : elle demande au service (daemon.py) par une socket Unix.
Le service doit donc tourner :  systemctl status 'cardphone@*'  (paquet)
                                ou systemctl --user status cardphone  (développement)

Touches : ← → pages · chiffres : composer · Entrée : appeler / répondre ·
Esc : raccrocher / refuser (ou quitter hors appel) · M : micro · ↑ ↓ : volume pendant l'appel ·
T : écrire un texto au numéro choisi.
"""

import argparse
import json
import os
import select
import signal
import sys
import time
from pathlib import Path

import i18n
from common import (HISTORY_PATH, MESSAGES_PATH, SETTINGS_PATH, UI_LOCK, conversation_key, number_key,
                    pretty_number, read_json, send_command, write_json)
from i18n import tr
from keys import SHIFT_KEYS, actions_of, char_of
from account_page import AccountEditor
from contacts import Contacts
from pages import CallView, ContactsPage, HistoryPage, NameEditor, PhonePage, SettingsPage
from sms_pages import ConversationView, MessagesPage, can_text, conversations
from ui import COLORS, HEIGHT, WIDTH, fit_text, font, frame, new_screen

SMS_IDLE_CLOSE = 90   # mode --sms : on rend l'écran au lanceur après 90 s sans toucher au clavier


class App:
    def __init__(self, call_mode=False, sms_mode=False):
        self.settings = read_json(SETTINGS_PATH, {})
        self.lang = i18n.detect_language(self.settings.get("lang"))
        i18n.set_language(self.lang)
        self.call_mode = call_mode
        self.sms_mode = sms_mode    # ouverte pour un texto : se ferme avec la conversation
        self.state = None           # ce que raconte le service (voir daemon.py, PhoneService.state)
        self.service_ok = False
        self.history = []           # du plus récent au plus ancien
        self._history_rev = None
        self.messages = []          # textos, du plus ancien au plus récent (voir sms_pages.py)
        self._sms_rev = None
        self._conversations = (None, [])
        self.contacts = Contacts()
        self.pages = [PhonePage(self), MessagesPage(self), ContactsPage(self), HistoryPage(self),
                      SettingsPage(self)]
        self.titles = [p.title for p in self.pages]
        self.page = 0
        self.call_view = CallView(self)
        self.editor = NameEditor(self)  # fiche contact (touche A)
        self.account = AccountEditor(self)  # écran « Compte SIP » (Réglages, ou Téléphone sans compte)
        self.conversation = ConversationView(self)
        self.toast = None           # (texte, heure de fin) : petit message en bas
        self._had_call = False

    # ------------------------------------------------------------------ le service
    def poll(self):
        reply = send_command("state", timeout=1.0)
        if reply.get("ok"):
            self.state, self.service_ok = reply["state"], True
            if self.state.get("history_rev") != self._history_rev:
                self._history_rev = self.state.get("history_rev")
                self.load_history()
            if self.state.get("sms_rev") != self._sms_rev:
                first = self._sms_rev is None
                self._sms_rev = self.state.get("sms_rev")
                self.load_messages(notify=not first)
        else:
            self.state, self.service_ok = None, False
            if self._history_rev is None:
                self._history_rev = -1
                self.load_history()
            if self._sms_rev is None:
                self._sms_rev = -1
                self.load_messages()
        if self.call:
            self._had_call = True

    def load_history(self):
        self.history = list(reversed(read_json(HISTORY_PATH, [])))

    @staticmethod
    def _message_id(m):
        return m.get("id") or f"{m.get('time')}-{m.get('direction')}"

    def load_messages(self, notify=False):
        """Relit les textos ; avec notify, prévient des nouveaux reçus et des envois ratés."""
        before = {self._message_id(m): m.get("status") for m in self.messages}
        self.messages = read_json(MESSAGES_PATH, [])
        if not notify:
            return
        for m in self.messages:
            mid = self._message_id(m)
            if mid not in before:
                if m.get("direction") == "in":
                    self.on_text_received(m)
            elif m.get("status") == "failed" and before[mid] != "failed":
                self.flash(f"{tr('Text not sent')} · {m.get('error', '')}", 5)

    def on_text_received(self, m):
        key = conversation_key(m.get("peer"))
        if self.conversation.active and self.conversation.key == key:
            if not self.conversation.unread_until_key:
                send_command("sms_read", timeout=1.0, peer=key)  # on le lit déjà à l'écran
            self.conversation.scroll = 0
            return
        name = self.contacts.name_for(key) or pretty_number(key)
        text = " ".join(m.get("text", "").split())
        self.flash(tr("Text from {name}: {text}").format(name=name, text=text), 5)

    def conversations(self):
        if self._conversations[0] is not self.messages:
            self._conversations = (self.messages, conversations(self.messages))
        return self._conversations[1]

    def open_conversation(self, number):
        """Touche T (Téléphone, Contacts, Historique) : écrire un texto à ce numéro."""
        key = number_key(number)
        if can_text(key):
            self.conversation.open(key)
        else:
            self.flash(tr("Texts go to 10-digit numbers only"))

    @property
    def call(self):
        return (self.state or {}).get("call")

    def command(self, cmd, quiet=False, **args):
        reply = send_command(cmd, **args)
        if not reply.get("ok") and not quiet:
            self.flash(tr(str(reply.get("error") or "error")))
        elif "volume" in reply and reply["volume"] is not None:
            self.flash(f"{tr('Volume')} {reply['volume']} %")
        self.poll()
        return reply

    def flash(self, text, seconds=2.5):
        self.toast = (text, time.time() + seconds)

    # ------------------------------------------------------------------ réglages
    def set_setting(self, key, value):
        self.settings = read_json(SETTINGS_PATH, {})  # le service y écrit aussi (dnd)
        self.settings[key] = value
        try:
            write_json(SETTINGS_PATH, self.settings)
        except OSError:
            pass

    def set_language(self, lang):
        self.lang = lang
        i18n.set_language(lang)
        self.set_setting("lang", lang)

    # ------------------------------------------------------------------ écran
    def goto(self, index):
        self.page = index % len(self.pages)
        self.pages[self.page].on_show()

    def showing_call(self):
        call = self.call
        return bool(call) and (self.call_mode or self.call_view.showing(call))

    def animating(self):
        call = self.call
        return bool(call and call["state"] != "ended") or bool(self.toast) or self.editor.active or self.account.active or \
            self.conversation.active or (self.page == 0 and bool(self.pages[0].number))

    def render(self, status, t=None):
        t = t or time.time()
        img, d = new_screen()
        if self.showing_call():
            call = self.call
            frame(d, [], 0, status, self.call_view.hints(call), title=tr("Call"), highlight=True)
            self.call_view.render(img, d, t, call)
        elif self.account.active:
            frame(d, [], 0, status, self.account.hints(), title=self.account.title(), highlight=True)
            self.account.render(img, d, t)
        elif self.editor.active:
            frame(d, [], 0, status, self.editor.hints(), title=self.editor.title(), highlight=True)
            self.editor.render(img, d, t)
        elif self.conversation.active:
            frame(d, [], 0, status, self.conversation.hints(), title=self.conversation.title(d), highlight=True)
            self.conversation.render(img, d, t)
        else:
            page = self.pages[self.page]
            frame(d, self.titles, self.page, status, page.hints(), title=page.header())
            page.render(img, d, t)
        if self.toast:
            if time.time() < self.toast[1]:
                # Dans une conversation, plus haut : la zone d'écriture reste visible
                y = 98 if self.conversation.active and not self.showing_call() else HEIGHT - 44
                text = fit_text(d, self.toast[0], font(11, True), WIDTH - 40)
                w = d.textlength(text, font=font(11, True)) + 20
                d.rounded_rectangle(((WIDTH - w) / 2, y, (WIDTH + w) / 2, y + 20),
                                    radius=10, fill=COLORS["bar_bg"], outline=COLORS["accent"])
                d.text((WIDTH / 2, y + 10), text, font=font(11, True), fill=COLORS["text"], anchor="mm")
            else:
                self.toast = None
        return img

    def handle_key(self, names, shift):
        """Retourne False pour quitter l'appli."""
        actions, char = actions_of(names), char_of(names, shift)
        if self.showing_call():
            self.call_view.on_key(actions, names, char, self.call)
            return True
        if self.account.active:  # l'écran du compte aussi (on y tape du texte)
            self.account.on_key(actions, names, char)
            return True
        if self.editor.active:   # la fiche contact garde toutes les touches (lettres comprises)
            self.editor.on_key(actions, names, char)
            return True
        if self.conversation.active:  # la conversation aussi
            self.conversation.on_key(actions, names, char)
            return not (self.sms_mode and not self.conversation.active)
        page = self.pages[self.page]
        if page.on_key(actions, names, char):
            return True
        if "quit" in actions:
            return False
        if "right" in actions:
            self.goto(self.page + 1)
        elif "left" in actions:
            self.goto(self.page - 1)
        return True

    def should_close(self, started):
        """Mode --call : on se ferme quand l'appel est fini (ou s'il n'y en a pas)."""
        call = self.call
        if call is None:
            return self._had_call or time.time() - started > 3
        if call["state"] == "ended":
            dismissed = self.call_view.dismissed == CallView._key(call)
            return dismissed or time.time() - (call.get("ended") or time.time()) > 2.5
        return False


# ---------------------------------------------------------------------- #
def acquire_ui_lock():
    """Un seul écran CardPhone à la fois. Le service regarde ce verrou avant d'en ouvrir un."""
    import fcntl
    UI_LOCK.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(UI_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


def run_app(call_mode=False, sms_key=None, pause_launcher=True):
    from system import LauncherPause

    lock = acquire_ui_lock()
    if lock is None:
        print("CardPhone is already open.")
        return
    if not pause_launcher:
        return _run_app(call_mode, sms_key)
    with LauncherPause():  # le lanceur M5Stack ne dessine plus par-dessus nous
        _run_app(call_mode, sms_key)


def _run_app(call_mode, sms_key=None):
    from display import Framebuffer
    from keys import key_names, open_keyboard
    from system import status_info

    screen = Framebuffer("/dev/fb0")
    keyboard = open_keyboard()
    try:
        keyboard.grab()  # les touches sont pour nous seuls, pas pour le lanceur
        grabbed = True
    except OSError:
        grabbed = False
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    app = App(call_mode, sms_mode=bool(sms_key))
    app.poll()
    if sms_key:
        app.page = 1  # Textos
        app.conversation.open(sms_key, mark_read=False)
    elif not call_mode:
        app.goto(0)
    started = last_key = time.time()
    shift = False
    last_draw = last_poll = 0.0
    last_state = None
    try:
        while True:
            now = time.time()
            if now - last_poll >= 0.3:
                app.poll()
                last_poll = now
                snapshot = json.dumps(app.state, sort_keys=True)
                if snapshot != last_state:  # quelque chose a changé : on redessine tout de suite
                    last_state, last_draw = snapshot, 0
            if call_mode and app.should_close(started):
                return
            if sms_key and not app.call and now - last_key > SMS_IDLE_CLOSE:
                return  # personne n'a touché au texto : on rend l'écran au lanceur
            interval = 0.25 if app.animating() else 1.0
            if now - last_draw >= interval:
                screen.show(app.render(status_info()))
                last_draw = now

            ready, _, _ = select.select([keyboard.fd], [], [], 0.1)
            if not ready:
                continue
            for event in keyboard.read():
                if event.type != 1:  # EV_KEY seulement
                    continue
                names = key_names(event)
                if names & SHIFT_KEYS:
                    shift = event.value != 0
                    continue
                if event.value == 0:  # touche relâchée
                    continue
                last_key = time.time()
                if not app.handle_key(names, shift):
                    return
                last_draw = 0
    except KeyboardInterrupt:
        pass
    finally:
        if grabbed:
            keyboard.ungrab()
        screen.close()


def run_keys():
    from keys import key_names, open_keyboard
    keyboard = open_keyboard()
    print(f"Keyboard: {keyboard.name} ({keyboard.path}). Press keys, Ctrl+C to stop.")
    for event in keyboard.read_loop():
        if event.type == 1 and event.value == 1:
            print(sorted(key_names(event)))


# ---------------------------------------------------------------------- #
def run_preview(folder, lang="en"):
    """Sur PC : une image par écran, avec des données d'exemple.
    DOSSIER/xxx.png (taille réelle 320x170) et DOSSIER/x2/xxx.png (agrandies 2x)."""
    folder = Path(folder)
    (folder / "x2").mkdir(parents=True, exist_ok=True)
    app = App()
    app.lang = lang
    i18n.set_language(lang)
    app.service_ok = True
    app.command = lambda *args, **kw: {"ok": True}  # aperçu : pas de service à qui parler
    now = time.time()
    status = {"time": "14:32", "battery": 87, "charging": False}
    base = {"service": "running", "registered": True, "reg_error": "", "dnd": False, "muted": False,
            "aor": "sip:123456_zero@montreal1.voip.ms", "call": None, "volume": 80,
            "history_rev": 1, "missed": 0, "sms_rev": 1, "unread_sms": 0, "caller_name": "Cardputer"}
    app.history = [
        {"time": now - 600, "direction": "in", "peer": "sip:15145550199@montreal1.voip.ms",
         "name": "TREMBLAY MARIE", "answered": True, "duration": 133},
        {"time": now - 3600, "direction": "in", "peer": "sip:anonymous@anonymous.invalid",
         "name": "Anonymous", "answered": False, "duration": 0},
        {"time": now - 5400, "direction": "out", "peer": "4185550147", "name": "", "answered": True,
         "duration": 412},
        {"time": now - 90000, "direction": "in", "peer": "sip:4505550123@montreal1.voip.ms",
         "name": "4505550123", "answered": False, "declined": True, "duration": 0},
        {"time": now - 95000, "direction": "out", "peer": "18005550100", "name": "", "answered": False,
         "duration": 0},
        {"time": now - 300000, "direction": "in", "peer": "sip:5145550111@montreal1.voip.ms",
         "name": "PHARMACIE", "answered": True, "duration": 47},
        {"time": now - 400000, "direction": "in", "peer": "sip:8195550177@montreal1.voip.ms",
         "name": "", "answered": False, "duration": 0},
        {"time": now - 500000, "direction": "in", "peer": "sip:5145550199@montreal1.voip.ms",
         "name": "TREMBLAY MARIE", "answered": True, "duration": 3725},
    ]

    def call(**kw):
        c = {"id": "x", "direction": "in", "peer": "sip:15145550199@montreal1.voip.ms",
             "name": "TREMBLAY MARIE", "state": "ringing", "started": now - 5, "answered": None,
             "ended": None, "reason": ""}
        c.update(kw)
        return c

    def save(name, state=None, page=0, t=now):
        app.state = dict(base, **(state or {}))
        app.page = page
        img = app.render(status, t)
        img.save(folder / f"{name}.png")
        img.resize((WIDTH * 2, HEIGHT * 2)).save(folder / "x2" / f"{name}.png")

    # Contacts d'exemple, dans le dossier d'aperçu (on ne touche pas aux vrais contacts)
    app.contacts = Contacts(folder / "preview-contacts.json")
    app.contacts.names = {"4185550147": "Garage Tremblay", "5145550111": "Pharmacie Jean-Coutu",
                          "8195550177": "Maman", "4505550123": "Bureau", "6135550188": "Julie"}
    phone, messages, contacts, history, settings = range(5)

    # Textos d'exemple
    def sms(ago, direction, peer, text, **kw):
        m = {"id": f"p{ago}", "time": now - ago, "direction": direction, "peer": peer, "text": text,
             "read": direction == "out"}
        m.update(kw)
        return m
    app.messages = [
        sms(400000, "in", "sip:5145550111@montreal1.voip.ms", "Votre ordonnance est prête. Pharmacie Jean-Coutu",
            read=True),
        sms(200000, "out", "4185550147", "Est-ce que l'auto est prête ?", status="sent"),
        sms(190000, "in", "sip:4185550147@montreal1.voip.ms", "Oui, vous pouvez passer après 15 h.", read=True),
        sms(100000, "in", "sip:15149870000@montreal1.voip.ms", "Rappel : rendez-vous demain à 9 h 30. "
            "Répondez OUI pour confirmer ou appelez-nous au 514 987-0000.", read=True),
        sms(5000, "out", "8195550177", "Je suis en route, j'arrive vers 18 h", status="sent"),
        sms(4000, "in", "sip:8195550177@montreal1.voip.ms", "Parfait ! Le souper sera prêt.", read=True),
        sms(3500, "out", "8195550177", "Super, j'apporte le dessert", status="sent"),
        sms(900, "in", "sip:8195550177@montreal1.voip.ms", "Peux-tu acheter du pain en passant ?"),
        sms(600, "in", "sip:8195550177@montreal1.voip.ms", "Et du lait 🙂 merci !"),
        sms(300, "out", "6135550188", "On se voit samedi ?", status="failed", error="403 Forbidden"),
        sms(60, "out", "6135550188", "Test", status="sending"),
    ]
    sms_state = {"unread_sms": 2}

    save("1_phone", sms_state)
    app.pages[phone].number = "5149870000"
    save("2_phone_typing", t=now - now % 1)
    app.pages[phone].number = ""
    save("3_phone_missed_dnd", {"missed": 2, "dnd": True})
    save("4_phone_connecting", {"registered": False})
    save("5_phone_no_account", {"service": "no_account", "registered": False, "aor": ""})
    app.service_ok = False
    save("6_phone_service_stopped")
    app.service_ok = True
    save("7_history", page=history)
    save("7c_messages", sms_state, page=messages)
    app.conversation.open("8195550177")
    save("7d_conversation", sms_state, page=messages, t=now - now % 1)
    app.conversation.text = "Oui, je passe au marché. Autre chose ?"
    save("7e_conversation_typing", sms_state, page=messages, t=now - now % 1)
    app.conversation.text = "x" * 170
    save("7f_conversation_long", sms_state, page=messages, t=now - now % 1)
    app.conversation.text = ""
    app.conversation.scroll = 60
    save("7g_conversation_scrolled", sms_state, page=messages, t=now - now % 1)
    app.conversation.close()
    app.conversation.open("6135550188")
    save("7h_conversation_failed", page=messages, t=now - now % 1)
    app.conversation.close()
    app.conversation.open("5149870000")
    app.conversation.close()
    app.conversation.open("4505550123")
    save("7i_conversation_empty", page=messages, t=now - now % 1)
    app.conversation.close()
    app.conversation.open(None)
    app.conversation.number = "819555017"
    save("7j_new_text", page=messages, t=now - now % 1)
    app.conversation.active = False
    app.messages_backup, app.messages = app.messages, []
    save("7k_messages_empty", page=messages)
    app.messages = app.messages_backup
    app.flash(tr("Text from {name}: {text}").format(name="Maman", text="Peux-tu acheter du pain en passant ?"))
    save("7l_text_toast", page=history)
    app.toast = None
    app.pages[contacts].list.selected = 2
    save("7b_contacts", page=contacts)
    app.pages[settings].cursor = 3
    save("8_settings", page=settings)
    app.pages[settings].cursor = 7
    save("8b_settings_scrolled", page=settings)
    app.pages[settings].cursor = 1
    app.editor.open_caller_name("Super Tapoche")
    save("8c_caller_name", page=settings, t=now - now % 1)
    app.editor.text = ""
    save("8d_caller_name_empty", page=settings, t=now - now % 1)
    app.editor.active = False
    app.flash(tr("Caller name: {name}").format(name="Super Tapoche"))
    save("8e_caller_name_saved", {"caller_name": "Super Tapoche"}, page=settings)
    app.toast = None
    save("8l_settings_caller_name", {"caller_name": "Super Tapoche"}, page=settings)   # capture du store

    # Écran « Compte SIP » (mot de passe d'exemple, jamais un vrai)
    acc = app.account
    acc.active, acc.saved_at, acc.later, acc.has_password = True, None, False, False
    acc.values, acc.field = {"server": "", "user": "", "password": ""}, 0
    save("8f_account_new", {"service": "no_account", "registered": False, "aor": ""}, page=phone,
         t=now - now % 1)
    acc.values, acc.field = {"server": "montreal1.voip.ms", "user": "123456_zero", "password": "exemple12"}, 2
    save("8g_account_typing", {"service": "no_account", "registered": False, "aor": ""}, page=phone,
         t=now - now % 1)
    acc.values["password"], acc.has_password = "", True
    save("8h_account_edit", page=settings, t=now - now % 1 + 0.6)
    acc.saved_at = time.time() - 1
    save("8i_account_connecting", {"registered": False}, page=settings, t=now - now % 1)
    acc.saved_at = time.time() - 5
    save("8j_account_connected", page=settings)
    save("8k_account_refused", {"registered": False, "reg_error": "401 Unauthorized"}, page=settings)
    acc.close()
    save("9_call_incoming", {"call": call()})
    save("9b_call_incoming_contact", {"call": call(peer="sip:8195550177@montreal1.voip.ms", name="")})
    save("9c_call_incoming_new", {"call": call(peer="sip:15149870000@montreal1.voip.ms", name="")})
    save("10_call_incoming_private", {"call": call(peer="sip:anonymous@anonymous.invalid", name="Anonymous")})
    save("11_call_active", {"call": call(state="active", answered=now - 83), "muted": True})
    save("12_call_outgoing", {"call": call(direction="out", state="ringing", peer="4185550147", name="")})
    save("13_call_ended", {"call": call(state="ended", answered=now - 140, ended=now - 7)})
    save("14_call_missed", {"call": call(state="ended", ended=now - 1)})
    app.editor.open("15149870000")
    app.editor.text = "Dentiste Dr Roy"
    save("14b_contact_editor", t=now - now % 1)
    app.editor.active = False
    app.flash(tr("Contact saved"))
    save("15_toast", page=history)
    print(f"Previews saved in {folder.resolve()}")


def main():
    parser = argparse.ArgumentParser(description="CardPhone — phone app for CardputerZero")
    parser.add_argument("--call", action="store_true", help="show the call screen, close when the call ends")
    parser.add_argument("--sms", metavar="NUMBER", help="open this text conversation, close with it")
    parser.add_argument("--preview", metavar="FOLDER", help="save PNG previews instead of using the screen")
    parser.add_argument("--lang", choices=i18n.LANGS, default="en", help="preview language")
    parser.add_argument("--keys", action="store_true", help="print key names")
    parser.add_argument("--no-pause", action="store_true", help="do not pause the M5Stack launcher")
    args = parser.parse_args()
    if args.keys:
        return run_keys()
    if args.preview:
        return run_preview(args.preview, args.lang)
    run_app(call_mode=args.call, sms_key=args.sms, pause_launcher=not args.no_pause)


if __name__ == "__main__":
    main()
