"""
Ce que le service (daemon.py) et l'appli (app.py) partagent : les chemins des fichiers,
la lecture/écriture JSON, et le petit « téléphone » entre les deux (une socket Unix).

Une socket Unix, c'est comme une connexion réseau, mais entre deux programmes du même
appareil, à travers un fichier spécial ($XDG_RUNTIME_DIR/cardphone.sock). L'appli y envoie
une ligne JSON ({"cmd": "accept"}) et le service répond par une ligne JSON.

Ce module n'utilise que la bibliothèque standard : le service reste léger en mémoire.
"""

import json
import os
import re
import socket
import tempfile
import time
from pathlib import Path


def _runtime_dir():
    if os.environ.get("XDG_RUNTIME_DIR"):
        return Path(os.environ["XDG_RUNTIME_DIR"])
    if hasattr(os, "getuid"):
        return Path(f"/run/user/{os.getuid()}")
    return Path(tempfile.gettempdir())  # sur le PC (aperçu) : un dossier temporaire


HOME = Path.home()
RUNTIME = _runtime_dir()
SOCKET_PATH = RUNTIME / "cardphone.sock"        # commandes appli -> service
UI_LOCK = RUNTIME / "cardphone-ui.lock"         # tenu par l'appli tant qu'elle est ouverte
CACHE = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "cardphone"
DATA = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local" / "share")) / "cardphone"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "cardphone"
HISTORY_PATH = DATA / "history.json"
MESSAGES_PATH = DATA / "messages.json"           # textos reçus et envoyés
SETTINGS_PATH = CONFIG / "settings.json"
BARESIP_DIR = HOME / ".baresip"                 # config et comptes de baresip (setup_voipms.sh)


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    """Écrit d'un coup : on écrit un fichier temporaire, puis on le renomme.
    Celui qui lit au même moment voit l'ancien ou le nouveau fichier, jamais un morceau."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def send_command(cmd, timeout=3.0, **args):
    """Envoie une commande au service. Retourne sa réponse (dict), ou {"ok": False, ...}."""
    if not hasattr(socket, "AF_UNIX"):
        return {"ok": False, "error": "no service"}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(SOCKET_PATH))
            s.sendall((json.dumps(dict(args, cmd=cmd)) + "\n").encode())
            reply = b""
            while not reply.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                reply += chunk
        return json.loads(reply or b"{}")
    except (OSError, ValueError):
        return {"ok": False, "error": "no service"}


# ---------------------------------------------------------------------- #
# Numéros de téléphone
# ---------------------------------------------------------------------- #
def peer_user(peer):
    """« sip:5145551234@montreal1.voip.ms;user=phone » -> « 5145551234 »."""
    user = (peer or "").strip("<>")
    user = re.sub(r"^sips?:", "", user)
    return user.split("@")[0].split(";")[0]


def is_private(peer, name=""):
    user = peer_user(peer).lower()
    return (not user or "anonymous" in user or user in ("unknown", "restricted", "unavailable")
            or (name or "").lower() in ("anonymous", "unknown"))


def pretty_number(peer):
    """Numéro nord-américain lisible : 15145551234 -> (514) 555-1234. Sinon tel quel."""
    user = peer_user(peer)
    digits = re.sub(r"\D", "", user)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10 and user.lstrip("+").isdigit():
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return user


def number_key(peer):
    """Clé pour reconnaître un numéro quelle que soit sa forme : chiffres seulement, sans le 1
    nord-américain. « sip:15145550199@... », « (514) 555-0199 » -> « 5145550199 ». "" si masqué."""
    if is_private(peer):
        return ""
    digits = re.sub(r"\D", "", peer_user(peer))
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits


def conversation_key(peer):
    """Clé d'une conversation de textos : le numéro (number_key), sinon l'expéditeur tel quel
    (codes courts ou noms, ex. « GOOGLE »)."""
    return number_key(peer) or peer_user(peer)


def dialable(text):
    """Garde ce qui se compose : chiffres, + * #."""
    return re.sub(r"[^0-9+*#]", "", text or "")


# ---------------------------------------------------------------------- #
# Nom affiché chez les gens qu'on appelle
# ---------------------------------------------------------------------- #
# baresip l'envoie devant le compte (From: "Super Tapoche" <sip:...>) et voip.ms le transmet
# (route Value, appels au Canada). Il vient de la ligne du compte dans ~/.baresip/accounts.
CALLER_NAME_MAX = 15        # au-delà, plusieurs opérateurs canadiens coupent le nom
CALLER_NAME_CHAR = re.compile(r"[A-Za-z0-9 .,'&!?+\-]")
_ACCOUNT_LINE = re.compile(r'^(?P<indent>\s*)(?P<name>"[^"]*"|[^<#"]*?)\s*(?P<rest><sip:.*)$')


def caller_name_ok(name):
    """15 caractères au plus : lettres sans accents, chiffres, espaces et . , ' & ! ? + -
    (ni guillemets ni < > : ils casseraient la ligne du compte SIP)."""
    return len(name) <= CALLER_NAME_MAX and all(CALLER_NAME_CHAR.fullmatch(c) for c in name)


def _account_line(lines):
    """Indice de la ligne du compte (la première qui n'est pas un commentaire), sinon None."""
    return next((i for i, line in enumerate(lines)
                 if "<sip:" in line and not line.lstrip().startswith("#")), None)


def account_caller_name(text):
    """Le nom écrit devant le compte : '"Cardputer" <sip:...>;...' -> "Cardputer" ("" sans nom)."""
    lines = text.splitlines()
    i = _account_line(lines)
    match = _ACCOUNT_LINE.match(lines[i]) if i is not None else None
    return match.group("name").strip().strip('"').strip() if match else ""


def with_caller_name(text, name):
    """Le fichier accounts avec ce nom devant le compte ("" = sans nom). Le reste de la ligne
    (mot de passe compris) et les autres lignes restent tels quels."""
    lines = text.splitlines(keepends=True)
    i = _account_line(lines)
    if i is None:
        raise ValueError("no account")
    body = lines[i].rstrip("\r\n")
    match = _ACCOUNT_LINE.match(body)
    if not match:
        raise ValueError("unexpected account line")
    shown = f'"{name}" ' if name else ""
    lines[i] = match.group("indent") + shown + match.group("rest") + lines[i][len(body):]
    return "".join(lines)


# ---------------------------------------------------------------------- #
# Compte SIP (écran « Compte SIP » des Réglages)
# ---------------------------------------------------------------------- #
# baresip lit une ligne par compte :  "Nom" <sip:UTILISATEUR@SERVEUR>;auth_pass=MOT_DE_PASSE;regint=120;...
# Le mot de passe est écrit tel quel : ; < > " et l'espace casseraient la ligne.
ACCOUNT_PARAMS = "regint=120;answermode=manual;audio_codecs=G722/16000/1,PCMU,PCMA"
SERVER_MAX, USER_MAX, PASSWORD_MAX = 64, 40, 64
_SERVER = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:[0-9]{1,5})?")
_USER = re.compile(r"[A-Za-z0-9_.+\-]+")
_PASSWORD_BAD = set(';<>" ')


def normalize_server(text):
    """« Montreal1 » -> « montreal1.voip.ms » (raccourci voip.ms) ; sinon en minuscules, sans espaces."""
    server = "".join(str(text or "").split()).lower()
    if server and "." not in server and ":" not in server:
        server += ".voip.ms"
    return server


def server_ok(server):
    return len(server) <= SERVER_MAX and bool(_SERVER.fullmatch(server))


def sip_user_ok(user):
    return 0 < len(user) <= USER_MAX and bool(_USER.fullmatch(user))


def password_char_ok(char):
    return char.isascii() and char.isprintable() and char not in _PASSWORD_BAD


def password_ok(password):
    return 0 < len(password) <= PASSWORD_MAX and all(password_char_ok(c) for c in password)


def with_account(text, user, server, password, name=""):
    """Le fichier accounts avec ce compte à la place du compte actif (ou ajouté à la fin s'il n'y
    en a pas). Les autres lignes restent telles quelles ; le nom affiché est mis devant."""
    shown = f'"{name}" ' if name else ""
    line = f"{shown}<sip:{user}@{server}>;auth_pass={password};{ACCOUNT_PARAMS}"
    lines = text.splitlines(keepends=True)
    i = _account_line(lines)
    if i is None:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines += ["\n", "# Compte SIP (écrit par CardPhone)\n", line + "\n"]
    else:
        lines[i] = line + (lines[i][len(lines[i].rstrip("\r\n")):] or "\n")
    return "".join(lines)


def format_duration(seconds):
    seconds = int(seconds or 0)
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def now():
    return time.time()
