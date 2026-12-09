"""
Traductions. Le code est écrit en anglais, et tr() donne la langue choisie :

    tr("Incoming call")  ->  "Appel entrant" (fr)

Langues : en (anglais), fr (français). La langue se choisit dans la page Réglages ;
elle est enregistrée dans ~/.config/cardphone/settings.json. Au premier lancement,
on suit la variable LANG du système.

Un texte absent d'une langue reste en anglais : l'appli ne plante jamais pour ça.
"""

import os

LANGS = ["en", "fr"]
LANG_NAMES = {"en": "English", "fr": "Français"}

# anglais -> {langue: traduction}
T = {
    # Pages
    "Phone": {"fr": "Téléphone"},
    "History": {"fr": "Historique"},
    "Settings": {"fr": "Réglages"},
    "Call": {"fr": "Appel"},
    # Bas d'écran
    "← → pages": {},
    "Esc quit": {"fr": "Esc quitter"},
    "0-9 dial  ↵ call": {"fr": "0-9 composer  ↵ appeler"},
    "⌫ erase  Esc clear": {"fr": "⌫ effacer  Esc vider"},
    "↑↓ choose  ↵ call back": {"fr": "↑↓ choisir  ↵ rappeler"},
    "↑↓ choose  ↵ change": {"fr": "↑↓ choisir  ↵ changer"},
    "- + volume": {"fr": "- + volume"},
    # Téléphone
    "Connected": {"fr": "Connecté"},
    "Connecting…": {"fr": "Connexion…"},
    "Not connected": {"fr": "Non connecté"},
    "Service stopped": {"fr": "Service arrêté"},
    "No SIP account": {"fr": "Aucun compte SIP"},
    "Press ↵ to add your SIP account.": {"fr": "Appuie sur ↵ pour ajouter ton compte SIP."},
    "add account": {"fr": "ajouter le compte"},
    "Start it in Settings, or: systemctl --user start cardphone": {
        "fr": "Démarre-le dans Réglages, ou : systemctl --user start cardphone"},
    "Do not disturb": {"fr": "Ne pas déranger"},
    "Number to call": {"fr": "Numéro à appeler"},
    "Type a number": {"fr": "Tape un numéro"},
    "missed call": {"fr": "appel manqué"},
    "missed calls": {"fr": "appels manqués"},
    "Last call": {"fr": "Dernier appel"},
    "No calls yet": {"fr": "Aucun appel pour l'instant"},
    "Volume": {},
    # Historique
    "missed": {"fr": "manqué"},
    "declined": {"fr": "refusé"},
    "no answer": {"fr": "sans réponse"},
    "Yesterday": {"fr": "Hier"},
    "Private number": {"fr": "Numéro masqué"},
    "Can't call back a private number": {"fr": "Impossible de rappeler un numéro masqué"},
    # Appel
    "Incoming call": {"fr": "Appel entrant"},
    "Calling…": {"fr": "Appel en cours…"},
    "Ringing…": {"fr": "Ça sonne…"},
    "In call": {"fr": "En communication"},
    "Call ended": {"fr": "Appel terminé"},
    "Missed call": {"fr": "Appel manqué"},
    "Declined": {"fr": "Refusé"},
    "Answer": {"fr": "Répondre"},
    "Decline": {"fr": "Refuser"},
    "Hang up": {"fr": "Raccrocher"},
    "Mic off": {"fr": "Micro coupé"},
    "Mic on": {"fr": "Micro ouvert"},
    "M mic": {"fr": "M micro"},
    "↑↓ volume": {},
    "any key: close": {"fr": "une touche : fermer"},
    # Réglages
    "Language": {"fr": "Langue"},
    "Open call screen on ring": {"fr": "Écran d'appel à la sonnerie"},
    "Service": {},
    "restart": {"fr": "redémarrer"},
    "start": {"fr": "démarrer"},
    "Account": {"fr": "Compte"},
    "On": {"fr": "Oui"},
    "Off": {"fr": "Non"},
    "Restarting…": {"fr": "Redémarrage…"},
    # Contacts, région, historique de l'appelant
    "Contacts": {},
    "Contact": {},
    "call": {"fr": "appeler"},
    "contact": {},
    "clear": {"fr": "vider"},
    "rename": {"fr": "renommer"},
    "delete": {"fr": "supprimer"},
    "call back": {"fr": "rappeler"},
    "save": {"fr": "enregistrer"},
    "cancel": {"fr": "annuler"},
    "empty = remove": {"fr": "vide = retirer"},
    "Contact name": {"fr": "Nom du contact"},
    "Type a name": {"fr": "Tape un nom"},
    "Shift for capitals.": {"fr": "Maj pour les majuscules."},
    "The name shows when this number calls.": {"fr": "Le nom s'affichera quand ce numéro appellera."},
    "Contact saved": {"fr": "Contact enregistré"},
    "Contact removed": {"fr": "Contact retiré"},
    "⌫ again to delete {name}": {"fr": "⌫ encore pour supprimer {name}"},
    "No contacts yet": {"fr": "Aucun contact pour l'instant"},
    "Press A on a call in History,": {"fr": "Appuie sur A sur un appel de l'historique,"},
    "or after typing a number.": {"fr": "ou après avoir tapé un numéro."},
    "New number": {"fr": "Nouveau numéro"},
    "1 previous call": {"fr": "1 appel avant"},
    "{n} previous calls": {"fr": "{n} appels avant"},
    "last": {"fr": "dernier"},
    "Toll-free number": {"fr": "Numéro sans frais"},
    # Textos
    "Messages": {"fr": "Textos"},
    "unread": {"fr": "non lus"},
    "open": {"fr": "ouvrir"},
    "new": {"fr": "nouveau"},
    "new text": {"fr": "nouveau texto"},
    "text": {"fr": "texto"},
    "New text": {"fr": "Nouveau texto"},
    "No texts yet": {"fr": "Aucun texto pour l'instant"},
    "Press N to write one,": {"fr": "Appuie sur N pour en écrire un,"},
    "or T on a contact or a call.": {"fr": "ou sur T sur un contact ou un appel."},
    "You: ": {"fr": "Toi : "},
    "Not sent": {"fr": "Non envoyé"},
    "not sent": {"fr": "non envoyé"},
    "sending…": {"fr": "envoi…"},
    "Conversation deleted": {"fr": "Conversation supprimée"},
    "To": {"fr": "À"},
    "0-9 number": {"fr": "0-9 numéro"},
    "↑↓ contacts": {},
    "next": {"fr": "suivant"},
    "send": {"fr": "envoyer"},
    "send again": {"fr": "renvoyer"},
    "close": {"fr": "fermer"},
    "Type to write": {"fr": "Tape pour écrire"},
    "↑↓ scroll": {"fr": "↑↓ défiler"},
    "Type the number, or ↑↓ for a contact.": {"fr": "Tape le numéro, ou ↑↓ pour choisir un contact."},
    "Texts go to 10-digit numbers only": {"fr": "Textos seulement aux numéros à 10 chiffres"},
    "No messages yet": {"fr": "Aucun texto avec ce numéro"},
    "Write a text": {"fr": "Écris un texto"},
    "Can't reply to this sender": {"fr": "Impossible de répondre à cet expéditeur"},
    "Text from {name}: {text}": {"fr": "Texto de {name} : {text}"},
    "Text not sent": {"fr": "Texto non envoyé"},
    "1 new text": {"fr": "1 nouveau texto"},
    "{n} new texts": {"fr": "{n} nouveaux textos"},
    "Open new texts": {"fr": "Ouvrir les nouveaux textos"},
    "invalid number": {"fr": "numéro invalide"},
    "empty message": {"fr": "texto vide"},
    "message too long": {"fr": "texto trop long"},
    "interrupted": {"fr": "interrompu"},
    # Nom affiché chez les gens qu'on appelle
    "Caller name": {"fr": "Nom affiché"},
    "What people you call see.": {"fr": "Ce que voient les gens que tu appelles."},
    "Shift for capitals. No accents.": {"fr": "Maj pour les majuscules. Sans accents."},
    "Some phones never show the name.": {"fr": "Certains téléphones n'affichent jamais le nom."},
    "empty = none": {"fr": "vide = aucun"},
    "Caller name: {name}": {"fr": "Nom affiché : {name}"},
    "Caller name removed": {"fr": "Nom affiché retiré"},
    "Name changes after the call": {"fr": "Le nom changera après l'appel"},
    "invalid name": {"fr": "nom invalide"},
    "account not writable": {"fr": "compte SIP impossible à modifier"},
    # Compte SIP (account_page.py)
    "SIP account": {"fr": "Compte SIP"},
    "Server": {"fr": "Serveur"},
    "Username": {"fr": "Utilisateur"},
    "Password": {"fr": "Mot de passe"},
    "add": {"fr": "ajouter"},
    "field": {"fr": "champ"},
    "fix": {"fr": "corriger"},
    "required": {"fr": "obligatoire"},
    "(unchanged)": {"fr": "(inchangé)"},
    "e.g. montreal1.voip.ms": {"fr": "ex. montreal1.voip.ms"},
    "e.g. 123456_zero": {"fr": "ex. 123456_zero"},
    "voip.ms: « montreal1 » is enough.": {"fr": "voip.ms : « montreal1 » suffit."},
    "Pick the server closest to you.": {"fr": "Choisis le serveur le plus proche de toi."},
    "voip.ms: your sub-account (Sub Accounts).": {"fr": "voip.ms : ton sous-compte (Sub Accounts)."},
    "The sub-account password. No ; < > \" or spaces.": {
        "fr": "Le mot de passe du sous-compte. Sans ; < > \" ni espace."},
    "Leave empty to keep the current one.": {"fr": "Laisse vide pour garder l'actuel."},
    "It stays on the Cardputer, readable by you only.": {
        "fr": "Il reste sur le Cardputer, lisible par toi seul."},
    "Saved": {"fr": "Enregistré"},
    "It connects after the call.": {"fr": "La connexion se fera après l'appel."},
    "Refused by the server": {"fr": "Refusé par le serveur"},
    "Check the username and password.": {"fr": "Vérifie l'utilisateur et le mot de passe."},
    "No answer from the server": {"fr": "Pas de réponse du serveur"},
    "Check the server name and the Wi-Fi.": {"fr": "Vérifie le nom du serveur et le Wi-Fi."},
    "invalid server": {"fr": "serveur invalide"},
    "invalid username": {"fr": "utilisateur invalide"},
    "invalid password": {"fr": "mot de passe invalide"},
    "password required": {"fr": "mot de passe obligatoire"},
    "no account": {"fr": "aucun compte"},
    # Erreurs du service
    "no service": {"fr": "service injoignable"},
    "already in a call": {"fr": "déjà en communication"},
    "empty number": {"fr": "numéro vide"},
    "baresip not connected": {"fr": "baresip non connecté"},
}

_lang = None


def detect_language(saved=None):
    if saved in LANGS:
        return saved
    return "fr" if os.environ.get("LANG", "").lower().startswith("fr") else "en"


def set_language(lang):
    global _lang
    _lang = lang if lang in LANGS else "en"


def get_language():
    return _lang or detect_language()


def tr(text):
    """Traduit un texte de l'interface (clé anglaise)."""
    lang = get_language()
    if lang == "en":
        return text
    return T.get(text, {}).get(lang, text)
