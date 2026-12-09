"""
L'écran « Compte SIP » : brancher CardPhone sur son numéro sans terminal.

Trois champs à remplir au clavier du Cardputer : le serveur, l'utilisateur (le sous-compte
voip.ms) et le mot de passe. Entrée passe au champ suivant, puis enregistre. Le service
(daemon.py, commande account_set) écrit le compte dans ~/.baresip/accounts (lisible par toi
seul) et relance baresip ; l'écran montre ensuite si le serveur accepte la connexion.

Le mot de passe s'affiche en points (le dernier caractère tapé reste visible une seconde,
comme sur un téléphone). L'appli ne le relit jamais : laissé vide, le service garde l'actuel.
"""

import time

from common import (PASSWORD_MAX, SERVER_MAX, USER_MAX, normalize_server, password_char_ok, server_ok,
                    sip_user_ok)
from i18n import tr
from ui import COLORS, WIDTH, dot, fit_text, font

FIELDS = ("server", "user", "password")
WAIT_BEFORE_TRUST = 2.0   # s : juste après l'enregistrement, l'ancien état « connecté » traîne encore
GIVE_UP = 25.0            # s sans réponse du serveur : on le dit


class AccountEditor:
    def __init__(self, app):
        self.app = app
        self.active = False
        self.values = {"server": "", "user": "", "password": ""}
        self.field = 0
        self.has_password = False   # un mot de passe est déjà enregistré (champ vide = le garder)
        self.saved_at = None        # heure de l'enregistrement : on montre alors l'état de la connexion
        self.later = False          # enregistré pendant un appel : branché après l'appel
        self.reveal_until = 0.0

    # ------------------------------------------------------------------ ouvrir / fermer
    def open(self):
        reply = self.app.command("account_get", quiet=True)
        self.values = {"server": reply.get("server", "") if reply.get("ok") else "",
                       "user": reply.get("user", "") if reply.get("ok") else "", "password": ""}
        self.has_password = bool(reply.get("has_password"))
        self.field = 0 if not self.values["server"] else 1 if not self.values["user"] else 2
        self.saved_at, self.later, self.active = None, False, True

    def close(self):
        self.values["password"] = ""
        self.active = False

    def title(self):
        return tr("SIP account")

    # ------------------------------------------------------------------ état après l'enregistrement
    def status(self):
        """(genre, couleur, titre, détail) : later | stopped | ok | fail | timeout | wait."""
        st, elapsed = self.app.state or {}, time.time() - (self.saved_at or time.time())
        if self.later:
            return "later", COLORS["gold"], tr("Saved"), tr("It connects after the call.")
        if not self.app.service_ok:
            return "stopped", COLORS["red"], tr("Service stopped"), \
                tr("Start it in Settings, or: systemctl --user start cardphone")
        if elapsed >= WAIT_BEFORE_TRUST:
            if st.get("registered"):
                return "ok", COLORS["green"], tr("Connected"), st.get("aor", "").replace("sip:", "")
            if st.get("reg_error") and st.get("service") in ("running", "error"):
                return "fail", COLORS["red"], tr("Refused by the server"), st["reg_error"]
            if elapsed > GIVE_UP:
                return "timeout", COLORS["orange"], tr("No answer from the server"), \
                    tr("Check the server name and the Wi-Fi.")
        return "wait", COLORS["gold"], tr("Connecting…"), f"{self.values['user']}@{self.values['server']}"

    # ------------------------------------------------------------------ touches
    def on_key(self, actions, names, char):
        if self.saved_at is not None:   # écran de résultat
            if "enter" in actions and self.status()[0] in ("fail", "timeout"):
                self.saved_at, self.field = None, 2   # on corrige (souvent le mot de passe)
            elif actions & {"enter", "esc"}:
                self.close()
            return
        name = FIELDS[self.field]
        if "KEY_ESC" in names:
            self.close()
        elif "enter" in actions:
            if self.field < len(FIELDS) - 1:
                self.field += 1
            else:
                self.save()
        elif names & {"KEY_UP"}:
            self.field = (self.field - 1) % len(FIELDS)
        elif names & {"KEY_DOWN", "KEY_TAB"}:
            self.field = (self.field + 1) % len(FIELDS)
        elif "erase" in actions:
            self.values[name] = self.values[name][:-1]
        elif char and char != " ":
            text = self.values[name]
            if name == "server" and len(text) < SERVER_MAX and (char.isalnum() or char in ".-:"):
                self.values[name] = text + char.lower()
            elif name == "user" and len(text) < USER_MAX and sip_user_ok(char):
                self.values[name] = text + char
            elif name == "password" and len(text) < PASSWORD_MAX and password_char_ok(char):
                self.values[name] = text + char
                self.reveal_until = time.time() + 1.0

    def save(self):
        server, user = normalize_server(self.values["server"]), self.values["user"]
        if not server_ok(server):
            self.field = 0
            return self.app.flash(tr("invalid server"))
        if not sip_user_ok(user):
            self.field = 1
            return self.app.flash(tr("invalid username"))
        if not self.values["password"] and not self.has_password:
            return self.app.flash(tr("password required"))
        reply = self.app.command("account_set", server=server, user=user, password=self.values["password"])
        if not reply.get("ok"):
            return   # l'erreur s'affiche toute seule (app.command)
        self.values.update(server=server, password="")
        self.has_password = True
        self.saved_at, self.later = time.time(), bool(reply.get("later"))

    def hints(self):
        if self.saved_at is not None:
            if self.status()[0] in ("fail", "timeout"):
                return f"↵ {tr('fix')}  Esc {tr('close')}"
            return f"↵ {tr('close')}"
        last = self.field == len(FIELDS) - 1
        return f"↵ {tr('save') if last else tr('next')}  ↑↓ {tr('field')}  Esc {tr('cancel')}"

    # ------------------------------------------------------------------ dessin
    def _shown(self, name, t):
        text = self.values[name]
        if name != "password":
            return text
        if time.time() < self.reveal_until and text:
            return "•" * (len(text) - 1) + text[-1]
        return "•" * len(text)

    def _placeholder(self, name):
        if name == "server":
            return tr("e.g. montreal1.voip.ms")
        if name == "user":
            return tr("e.g. 123456_zero")
        return tr("(unchanged)") if self.has_password else tr("required")

    def render(self, img, d, t):
        labels = {"server": tr("Server"), "user": tr("Username"), "password": tr("Password")}
        box_x = 104
        for i, name in enumerate(FIELDS):
            y = 27 + i * 25
            focused = i == self.field and self.saved_at is None
            d.text((12, y + 11), labels[name], font=font(11), anchor="lm",
                   fill=COLORS["accent"] if focused else COLORS["dim"])
            d.rounded_rectangle((box_x, y, WIDTH - 10, y + 22), radius=5, fill=COLORS["panel"],
                                outline=COLORS["accent"] if focused else COLORS["bar_bg"])
            shown = self._shown(name, t)
            fnt = font(12, "mono") if name == "password" else font(12, True)
            while shown and d.textlength(shown, font=fnt) > WIDTH - box_x - 28:
                shown = shown[1:]   # on garde la fin visible pendant la frappe
            if shown:
                d.text((box_x + 8, y + 11), shown, font=fnt, fill=COLORS["text"], anchor="lm")
            else:
                d.text((box_x + 14, y + 11), self._placeholder(name), font=font(11), fill=COLORS["dim"],
                       anchor="lm")   # un peu à droite : le curseur clignote devant
            if focused and int(t * 2) % 2 == 0:
                cx = box_x + 8 + d.textlength(shown, font=fnt) + 1
                d.rectangle((cx, y + 4, cx + 1, y + 18), fill=COLORS["accent"])

        if self.saved_at is not None:
            kind, color, label, detail = self.status()
            if kind == "wait":
                color = COLORS["accent"] if int(t * 2) % 2 else COLORS["gold"]
            dot(d, 16, 112, color)
            d.text((26, 112), label, font=font(13, True), fill=COLORS["text"], anchor="lm")
            d.text((12, 130), fit_text(d, detail, font(10), WIDTH - 24), font=font(10), fill=COLORS["dim"],
                   anchor="lm")
            if kind == "fail":
                d.text((12, 144), fit_text(d, tr("Check the username and password."), font(10), WIDTH - 24),
                       font=font(10), fill=COLORS["dim"], anchor="lm")
            return

        help_lines = {
            "server": (tr("voip.ms: « montreal1 » is enough."), tr("Pick the server closest to you.")),
            "user": (tr("voip.ms: your sub-account (Sub Accounts)."), tr("Shift for capitals.")),
            "password": (tr("The sub-account password. No ; < > \" or spaces."),
                         tr("Leave empty to keep the current one.") if self.has_password
                         else tr("It stays on the Cardputer, readable by you only.")),
        }[FIELDS[self.field]]
        for k, line in enumerate(help_lines):
            d.text((12, 114 + k * 15), fit_text(d, line, font(10), WIDTH - 24), font=font(10),
                   fill=COLORS["dim"], anchor="lm")
