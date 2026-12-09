#!/usr/bin/env python3
"""
Service de CardPhone : il tourne en arrière-plan dès l'allumage (service systemd).

Son travail :
  1. lancer baresip (le logiciel SIP qui parle à voip.ms) et le relancer s'il s'arrête
     ou si l'adresse IP change (clé Wi-Fi branchée ou débranchée) ;
  2. écouter ce que raconte baresip par son port de commande (ctrl_tcp, 127.0.0.1:4444) :
     enregistré chez voip.ms, appel entrant, appel décroché, appel terminé... ;
  3. noter chaque appel dans l'historique (~/.local/share/cardphone/history.json) ;
  4. à la sonnerie, ouvrir l'écran d'appel (app.py --call) si personne n'occupe l'écran ;
  5. ranger les textos reçus (~/.local/share/cardphone/messages.json), envoyer ceux de
     l'appli (sms.py), et ouvrir la conversation à l'arrivée d'un texto (app.py --sms) ;
  6. recevoir les ordres de l'appli (décrocher, raccrocher, composer...) par une socket Unix.

baresip n'accepte qu'UNE connexion de commande à la fois : c'est pour ça que l'appli
passe par ce service au lieu de parler à baresip directement.

Utilisation :  python3 daemon.py        (normalement lancé par systemd : cardphone.service)
Journal :      journalctl --user -u cardphone -f
"""

import errno
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from common import (BARESIP_DIR, CACHE, HISTORY_PATH, MESSAGES_PATH, SETTINGS_PATH, SOCKET_PATH,
                    UI_LOCK, account_caller_name, caller_name_ok, conversation_key, dialable,
                    normalize_server, number_key, password_ok, read_json, server_ok, sip_user_ok,
                    with_account, with_caller_name, write_json)
from sms import read_account, send_sms

APP_DIR = Path(__file__).resolve().parent
CTRL_PORT = 4444
KEYBOARDS = ["/dev/input/cardputer-zero-internal", "/dev/input/by-path/platform-3f804000.i2c-event"]
EVIOCGRAB = 0x40044590      # ioctl Linux : « je garde ce clavier pour moi seul »
HISTORY_MAX = 300
MESSAGES_MAX = 1000
SMS_MAX = 480               # caractères par texto envoyé (3 SMS) ; voip.ms en accepte plus
SMS_OPEN_WINDOW = 30        # secondes pendant lesquelles on essaie d'ouvrir la conversation
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def log(*parts):
    print(time.strftime("%H:%M:%S"), *parts, file=sys.stderr, flush=True)


def run(cmd, timeout=5):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return out.stdout if out.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def local_ips():
    """Adresses IPv4 de l'appareil, ex. {"wlan0 192.168.1.50", "wlan1 192.168.1.51"}."""
    out = run(["ip", "-4", "-o", "addr", "show", "scope", "global"]) or ""
    found = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) > 3:
            found.add(f"{parts[1]} {parts[3].split('/')[0]}")
    return found


def keyboard_grabbed():
    """Une autre appli garde-t-elle le clavier ? (alors elle occupe l'écran : on attend)"""
    for path in KEYBOARDS:
        if not os.path.exists(path):
            continue
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError:
            return False
        try:
            fcntl.ioctl(fd, EVIOCGRAB, 1)
            fcntl.ioctl(fd, EVIOCGRAB, 0)
            return False
        except OSError as error:
            return error.errno == errno.EBUSY
        finally:
            os.close(fd)
    return False


def ui_running():
    """L'appli tient un verrou sur UI_LOCK tant qu'elle est ouverte."""
    try:
        fd = os.open(UI_LOCK, os.O_RDWR | os.O_CREAT, 0o600)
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


def wpctl_volume():
    """Volume du haut-parleur (0-150 %), lu dans PipeWire."""
    out = run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]) or ""
    match = re.search(r"Volume:\s*([0-9.]+)", out)
    return round(float(match.group(1)) * 100) if match else None


# ---------------------------------------------------------------------- #
# Configuration de baresip
# ---------------------------------------------------------------------- #
def has_account():
    path = BARESIP_DIR / "accounts"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    return any("<sip:" in l and not l.lstrip().startswith("#") for l in lines)


def read_caller_name():
    """Le nom affiché chez les gens qu'on appelle, lu devant le compte dans ~/.baresip/accounts."""
    try:
        return account_caller_name((BARESIP_DIR / "accounts").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""


def write_accounts(text, backup=False):
    """Réécrit ~/.baresip/accounts d'un coup, lisible par toi seul (il contient le mot de passe).
    Avec backup, l'ancien fichier est d'abord copié dans accounts.bak (lui aussi en 600)."""
    BARESIP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = BARESIP_DIR / "accounts"
    files = [(path, text)]
    if backup and path.exists():
        files.insert(0, (BARESIP_DIR / "accounts.bak", path.read_text(encoding="utf-8", errors="replace")))
    for target, content in files:
        tmp = target.with_name(f".{target.name}.cardphone-tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp, target)


def write_caller_name(name):
    """Change ce nom dans ~/.baresip/accounts. Retourne True si le fichier a changé."""
    text = (BARESIP_DIR / "accounts").read_text(encoding="utf-8")
    new = with_caller_name(text, name)
    if new == text:
        return False
    write_accounts(new)
    return True


def write_account(user, server, password):
    """Met ce compte à la place du compte actif (nom affiché gardé). Retourne True si changé."""
    path = BARESIP_DIR / "accounts"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new = with_account(text, user, server, password, account_caller_name(text))
    if new == text:
        return False
    write_accounts(new, backup=bool(text))
    return True


def ensure_config():
    """Vérifie que ~/.baresip/config contient ce dont CardPhone a besoin :
    le module de commande (ctrl_tcp) sur 127.0.0.1 seulement, et un seul appel à la fois."""
    path = BARESIP_DIR / "config"
    if not path.exists():
        log("Pas de ~/.baresip/config : baresip le crée au premier lancement.")
        subprocess.run(["baresip", "-f", str(BARESIP_DIR), "-t", "1"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    text = path.read_text(encoding="utf-8", errors="replace")
    original = text

    def set_line(key, value, comment):
        nonlocal text
        line = f"{key}\t\t{value}\t# {comment}"
        pattern = re.compile(rf"^#?\s*{re.escape(key)}\s.*$", re.M)
        if re.search(rf"^{re.escape(key)}\s+{re.escape(value)}(\s|$)", text, re.M):
            return
        text = pattern.sub(line, text, count=1) if pattern.search(text) else text + "\n" + line + "\n"

    for module in ("menu.so", "ctrl_tcp.so"):
        if not re.search(rf"^module_app\s+{re.escape(module)}", text, re.M):
            text = re.sub(rf"^#\s*module_app\s+{re.escape(module)}.*$", "", text, flags=re.M)
            text += f"\nmodule_app\t\t{module}\t# CardPhone\n"
    # Le codec G.722 (son HD entre comptes SIP) : le compte le demande, la config neuve l'a en commentaire.
    module_path = re.search(r"^module_path\s+(\S+)", text, re.M)
    if (module_path and (Path(module_path.group(1)) / "g722.so").exists()
            and not re.search(r"^module\s+g722\.so", text, re.M)):
        line = "module\t\t\tg722.so\t# CardPhone : son HD entre comptes SIP"
        pattern = re.compile(r"^#\s*module\s+g722\.so.*$", re.M)
        text = pattern.sub(line, text, count=1) if pattern.search(text) else text + "\n" + line + "\n"
    set_line("ctrl_tcp_listen", f"127.0.0.1:{CTRL_PORT}", "CardPhone : commande locale seulement")
    set_line("call_max_calls", "1", "CardPhone : un appel a la fois (les suivants entendent occupe)")
    if text != original:
        (BARESIP_DIR / "config.cardphone-backup").write_text(original, encoding="utf-8")
        path.write_text(text, encoding="utf-8")
        log("~/.baresip/config mis à jour (copie : config.cardphone-backup).")


# ---------------------------------------------------------------------- #
# Le port de commande de baresip (ctrl_tcp)
# ---------------------------------------------------------------------- #
class BaresipControl:
    """Messages en « netstring » : longueur, deux-points, JSON, virgule.  Ex. 18:{"command":"help"},

    baresip envoie deux sortes de messages :
      - des réponses à nos commandes : {"response": true, "ok": true, "data": "...", "token": "c1"}
      - des événements : {"event": true, "type": "CALL_INCOMING", "peeruri": "sip:...", ...}
    """

    def __init__(self, on_event, on_message):
        self.on_event = on_event
        self.on_message = on_message
        self.sock = None
        self.connected = False
        self._lock = threading.Lock()
        self._waiting = {}
        self._token = 0

    def connect(self, timeout=15):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                sock = socket.create_connection(("127.0.0.1", CTRL_PORT), timeout=2)
            except OSError:
                time.sleep(0.5)
                continue
            sock.settimeout(None)
            self.sock, self.connected = sock, True
            threading.Thread(target=self._reader, args=(sock,), daemon=True).start()
            return True
        return False

    def close(self):
        self.connected = False
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def _reader(self, sock):
        buf = b""
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while True:
                    colon = buf.find(b":")
                    if colon < 0:
                        break
                    size = buf[:colon]
                    if not size.isdigit():
                        buf = b""   # on a perdu le fil : on repart de zéro
                        break
                    end = colon + 1 + int(size)
                    if len(buf) < end + 1:
                        break       # message pas encore complet
                    body, buf = buf[colon + 1:end], buf[end + 1:]
                    try:
                        self._dispatch(json.loads(body))
                    except ValueError:
                        continue
        except OSError:
            pass
        finally:
            if sock is self.sock:
                self.connected = False
            for waiter in list(self._waiting.values()):
                waiter[0].set()

    def _dispatch(self, msg):
        if msg.get("response"):
            waiter = self._waiting.pop(msg.get("token"), None)
            if waiter:
                waiter[1] = msg
                waiter[0].set()
            return
        try:
            if msg.get("event") and msg.get("type") not in ("MESSAGE", "MESSAGE_RECEIVED"):
                self.on_event(msg)
            else:
                # Un texto (message SIP) : on ne connaît pas encore sa forme exacte dans baresip 1.1.0
                self.on_message(msg)
        except Exception as error:  # un bug ici ne doit pas couper l'écoute
            log("Erreur en traitant le message de baresip", msg.get("type"), error)

    def command(self, cmd, params=None, timeout=4.0):
        """Envoie une commande baresip (ex. "accept", "dial", "5145551234"). Retourne (ok, texte)."""
        if not self.connected:
            return False, "baresip not connected"
        with self._lock:
            self._token += 1
            token = f"c{self._token}"
            waiter = [threading.Event(), None]
            self._waiting[token] = waiter
            body = json.dumps({"command": cmd, "params": params, "token": token}).encode()
            try:
                self.sock.sendall(b"%d:%s," % (len(body), body))
            except OSError as error:
                self._waiting.pop(token, None)
                return False, str(error)
        if not waiter[0].wait(timeout) or waiter[1] is None:
            self._waiting.pop(token, None)
            return False, "no answer from baresip"
        return bool(waiter[1].get("ok")), ANSI.sub("", waiter[1].get("data") or "")


# ---------------------------------------------------------------------- #
# Le service
# ---------------------------------------------------------------------- #
class PhoneService:
    def __init__(self):
        self.lock = threading.RLock()
        self.settings = read_json(SETTINGS_PATH, {})
        self.ctl = BaresipControl(self.on_event, self.on_message)
        self.proc = None
        self.ui_proc = None
        self.spawned_for = None
        self.restart_wanted = False
        self.ips = local_ips()
        self.stopping = False
        self.msg_lock = threading.Lock()   # messages.json : plusieurs fils y écrivent
        self.sms_pending = None            # (conversation, heure) : texto reçu à montrer
        history = read_json(HISTORY_PATH, [])
        self.state = {
            "service": "starting",      # starting | running | no_account | error
            "registered": False,
            "reg_error": "",
            "aor": "",
            "call": None,
            "dnd": bool(self.settings.get("dnd", False)),
            "muted": False,
            "volume": wpctl_volume(),
            "history_rev": 0,
            "missed": sum(1 for h in history if h.get("direction") == "in"
                          and not h.get("answered") and not h.get("seen")),
            "ips": sorted(self.ips),
            "sms_rev": 0,
            "unread_sms": 0,
            "caller_name": read_caller_name(),   # nom affiché chez les gens qu'on appelle
        }
        # Un envoi coupé par un redémarrage du service ne finira jamais : on le marque raté.
        def interrupted(messages):
            for m in messages:
                if m.get("status") == "sending":
                    m.update(status="failed", error="interrupted")
        self._change_messages(interrupted)

    # ------------------------------------------------------------------ baresip
    def start_baresip(self):
        self.stop_baresip()
        if not has_account():
            self.state.update(service="no_account", registered=False, reg_error="no account")
            return
        try:
            ensure_config()
        except (OSError, subprocess.SubprocessError) as error:
            log("Configuration de baresip impossible :", error)
        CACHE.mkdir(parents=True, exist_ok=True)
        logfile = open(CACHE / "baresip.log", "w")
        log("Démarrage de baresip. Adresses :", ", ".join(sorted(self.ips)) or "aucune")
        # stdbuf -oL : baresip écrit chaque ligne de son journal tout de suite (sinon par paquets de 4 Ko)
        cmd = ["baresip", "-f", str(BARESIP_DIR)]
        if shutil.which("stdbuf"):
            cmd = ["stdbuf", "-oL", "-eL"] + cmd
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=logfile,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        logfile.close()
        if not self.ctl.connect(timeout=15):
            log("baresip ne répond pas sur le port de commande.")
            self.state.update(service="error", reg_error="baresip control port unreachable")
            return
        with self.lock:
            self.state.update(service="running", registered=False, reg_error="",
                              caller_name=read_caller_name())
        if self.state["dnd"]:
            self.ctl.command("dnd", "yes")
        self.refresh_registration()

    def stop_baresip(self):
        self.ctl.close()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def refresh_registration(self):
        """Demande à baresip où il en est (au cas où un événement nous aurait échappé)."""
        ok, data = self.ctl.command("reginfo")
        if not ok:
            return
        line = next((l for l in data.splitlines() if "sip:" in l), "")
        aor = re.search(r"sip:\S+", line)
        with self.lock:
            if aor:
                self.state["aor"] = aor.group(0)
            self.state["registered"] = " OK " in f" {line} "
            if self.state["registered"]:
                self.state["reg_error"] = ""

    # ------------------------------------------------------------------ événements baresip
    def on_event(self, msg):
        kind = msg.get("type", "")
        peer, name = msg.get("peeruri", ""), msg.get("peerdisplayname", "")
        call_id, direction = msg.get("id"), msg.get("direction", "")
        log("Événement", kind, peer or msg.get("param", ""))
        with self.lock:
            call = self.state["call"]
            if kind == "REGISTER_OK":
                self.state.update(registered=True, reg_error="", aor=msg.get("accountaor", self.state["aor"]))
            elif kind == "REGISTER_FAIL":
                self.state.update(registered=False, reg_error=msg.get("param", "") or "registration failed")
            elif kind == "UNREGISTERING":
                self.state["registered"] = False
            elif kind == "CALL_INCOMING":
                if call and call["state"] != "ended":
                    return  # déjà en appel (normalement impossible : call_max_calls 1)
                self.state["call"] = self._new_call(call_id, "in", peer, name, "ringing")
            elif kind in ("CALL_OUTGOING", "CALL_RINGING", "CALL_PROGRESS"):
                if call and call["direction"] == "out" and call["state"] != "ended":
                    call["id"] = call_id or call["id"]
                    if kind != "CALL_OUTGOING":
                        call["state"] = "ringing"
            elif kind == "CALL_ESTABLISHED":
                if not call or call["state"] == "ended":
                    call = self.state["call"] = self._new_call(call_id, direction[:3] == "out" and "out" or "in",
                                                               peer, name, "active")
                call.update(state="active", answered=time.time())
            elif kind == "CALL_CLOSED":
                if call and call["state"] != "ended":
                    call.update(state="ended", ended=time.time(), reason=msg.get("param", ""))
                    self._add_history(call)
                    if self.state["muted"]:
                        self._set_mute(False)

    # ------------------------------------------------------------------ textos (messages SIP)
    def on_message(self, msg):
        """Un texto reçu : baresip transmet le MESSAGE SIP de voip.ms, par exemple
        {"message": true, "from": "sip:5145550199@montreal1.voip.ms", "ctype": "text/plain", "body": "..."}.
        On le range dans messages.json. Le texte n'est jamais écrit dans le journal."""
        ctype = str(msg.get("ctype") or "text/plain").lower()
        text = next((msg[k] for k in ("body", "text", "param")
                     if isinstance(msg.get(k), str) and msg.get(k)), "")
        peer = msg.get("from") or msg.get("peeruri") or msg.get("peer") or ""
        if not ctype.startswith("text/plain") or not text:
            log("Message SIP ignoré :", ctype, "sans texte" if not text else "")
            return
        key = conversation_key(peer)
        log("Texto reçu de", key, f"({len(text)} caractères)")
        entry = {"id": uuid.uuid4().hex[:12], "time": time.time(), "direction": "in", "peer": peer,
                 "text": text, "read": False}
        self._change_messages(lambda messages: messages.append(entry))
        with self.lock:
            self.sms_pending = (key, time.time())

    def _change_messages(self, change):
        """Lit messages.json, le modifie avec change(liste), le réécrit, et prévient l'appli
        (sms_rev change). Retourne ce que change() retourne."""
        with self.msg_lock:
            messages = read_json(MESSAGES_PATH, [])
            result = change(messages)
            messages = messages[-MESSAGES_MAX:]
            try:
                write_json(MESSAGES_PATH, messages)
            except OSError as error:
                log("Messages impossibles à écrire :", error)
            unread = sum(1 for m in messages if m.get("direction") == "in" and not m.get("read"))
        with self.lock:
            self.state["sms_rev"] += 1
            self.state["unread_sms"] = unread
        return result

    def _send_sms(self, msg_id, to, text):
        """Dans un fil à part : l'envoi attend la réponse de voip.ms (jusqu'à ~20 s)."""
        log("Envoi d'un texto à", to, f"({len(text)} caractères)")
        result = send_sms(to, text)
        log("Texto", "envoyé" if result["ok"] else "non envoyé :", result.get("code") or "", result["reason"])

        def update(messages):
            for m in messages:
                if m.get("id") == msg_id:
                    m["status"] = "sent" if result["ok"] else "failed"
                    if not result["ok"]:
                        m["error"] = f"{result.get('code') or ''} {result['reason']}".strip()
        self._change_messages(update)

    @staticmethod
    def _new_call(call_id, direction, peer, name, state):
        return {"id": call_id, "direction": direction, "peer": peer, "name": name, "state": state,
                "started": time.time(), "answered": None, "ended": None, "reason": ""}

    def _add_history(self, call):
        answered = bool(call.get("answered"))
        entry = {
            "time": call["started"], "direction": call["direction"], "peer": call["peer"],
            "name": call["name"], "answered": answered,
            "duration": round(call["ended"] - call["answered"]) if answered else 0,
            "reason": call.get("reason", ""), "declined": bool(call.get("declined")),
            "seen": answered or call["direction"] == "out" or bool(call.get("declined")),
        }
        history = read_json(HISTORY_PATH, [])
        history.append(entry)
        try:
            write_json(HISTORY_PATH, history[-HISTORY_MAX:])
        except OSError as error:
            log("Historique impossible à écrire :", error)
        self.state["history_rev"] += 1
        if not entry["seen"]:
            self.state["missed"] += 1

    # ------------------------------------------------------------------ ordres de l'appli
    def handle(self, request):
        cmd = request.get("cmd")
        if cmd == "state":
            with self.lock:
                return {"ok": True, "state": json.loads(json.dumps(self.state))}
        if cmd == "accept":
            return self._reply(*self.ctl.command("accept"))
        if cmd == "hangup":
            with self.lock:
                call = self.state["call"]
                if call and call["direction"] == "in" and call["state"] == "ringing":
                    call["declined"] = True  # refusé exprès : ce n'est pas un appel « manqué »
            ok, data = self.ctl.command("hangup")
            with self.lock:  # appel sortant annulé avant que baresip ne l'ait créé
                call = self.state["call"]
                if call and call["direction"] == "out" and call["state"] == "calling" and not ok:
                    call.update(state="ended", ended=time.time(), reason="cancelled")
                    self._add_history(call)
            return self._reply(ok, data)
        if cmd == "dial":
            number = dialable(request.get("number"))
            if not number:
                return {"ok": False, "error": "empty number"}
            with self.lock:
                call = self.state["call"]
                if call and call["state"] != "ended":
                    return {"ok": False, "error": "already in a call"}
                self.state["call"] = self._new_call(None, "out", number, "", "calling")
            ok, data = self.ctl.command("dial", number)
            if not ok:
                with self.lock:
                    self.state["call"].update(state="ended", ended=time.time(), reason=data)
                    self._add_history(self.state["call"])
            return self._reply(ok, data)
        if cmd == "dnd":
            on = bool(request.get("on"))
            ok, data = self.ctl.command("dnd", "yes" if on else "no")
            with self.lock:
                self.state["dnd"] = on
            self.settings["dnd"] = on
            write_json(SETTINGS_PATH, dict(read_json(SETTINGS_PATH, {}), dnd=on))
            return {"ok": True}
        if cmd == "mute":
            with self.lock:
                self._set_mute(not self.state["muted"])
                return {"ok": True, "muted": self.state["muted"]}
        if cmd == "volume":
            current = wpctl_volume() or 0
            target = max(0, min(100, current + int(request.get("delta", 0))))
            run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{target}%"])
            with self.lock:
                self.state["volume"] = wpctl_volume()
                return {"ok": True, "volume": self.state["volume"]}
        if cmd == "seen":
            history = read_json(HISTORY_PATH, [])
            for entry in history:
                entry["seen"] = True
            write_json(HISTORY_PATH, history)
            with self.lock:
                self.state["missed"] = 0
                self.state["history_rev"] += 1
            return {"ok": True}
        if cmd == "sms_send":
            to, text = number_key(request.get("to", "")), (request.get("text") or "").strip()
            if len(to) != 10 or to[0] in "01":  # voip.ms : numéros à 10 chiffres (Canada, États-Unis)
                return {"ok": False, "error": "invalid number"}
            if not text:
                return {"ok": False, "error": "empty message"}
            if len(text) > SMS_MAX:
                return {"ok": False, "error": "message too long"}
            entry = {"id": uuid.uuid4().hex[:12], "time": time.time(), "direction": "out", "peer": to,
                     "text": text, "read": True, "status": "sending"}
            replace = request.get("replace")  # renvoi : le texto raté laisse sa place au nouvel essai

            def add(messages):
                if replace:
                    messages[:] = [m for m in messages
                                   if not (m.get("id") == replace and m.get("status") == "failed")]
                messages.append(entry)
            self._change_messages(add)
            threading.Thread(target=self._send_sms, args=(entry["id"], to, text), daemon=True).start()
            return {"ok": True, "id": entry["id"]}
        if cmd == "sms_read":
            key = request.get("peer", "")

            def mark(messages):
                for m in messages:
                    if conversation_key(m.get("peer")) == key:
                        m["read"] = True
            self._change_messages(mark)
            return {"ok": True}
        if cmd == "sms_delete":
            key = request.get("peer", "")
            if not key:
                return {"ok": False, "error": "empty number"}
            self._change_messages(lambda messages: messages.__setitem__(
                slice(None), [m for m in messages if conversation_key(m.get("peer")) != key]))
            return {"ok": True}
        if cmd == "caller_name":
            # Nom affiché chez les gens qu'on appelle : baresip le lit au démarrage, donc on le
            # relance (après l'appel en cours, s'il y en a un : la boucle principale attend).
            name = " ".join(str(request.get("name") or "").split())
            if not caller_name_ok(name):
                return {"ok": False, "error": "invalid name"}
            try:
                changed = write_caller_name(name)
            except (OSError, ValueError) as error:
                log("Nom affiché impossible à écrire :", error)
                return {"ok": False, "error": "account not writable"}
            with self.lock:
                self.state["caller_name"] = name
                busy = self.in_call()
            if changed:
                log("Nom affiché :", repr(name) if name else "aucun", "(relance de baresip)")
                self.restart_wanted = True
            return {"ok": True, "later": changed and busy}
        if cmd == "account_get":
            # Pour pré-remplir l'écran « Compte SIP ». Le mot de passe ne sort jamais du service :
            # on dit seulement s'il y en a un.
            account = read_account() or {}
            return {"ok": True, "user": account.get("user", ""), "server": account.get("server", ""),
                    "has_password": bool(account.get("password"))}
        if cmd == "account_set":
            server = normalize_server(request.get("server"))
            user = "".join(str(request.get("user") or "").split())
            password = str(request.get("password") or "")
            if not server_ok(server):
                return {"ok": False, "error": "invalid server"}
            if not sip_user_ok(user):
                return {"ok": False, "error": "invalid username"}
            if not password:   # champ laissé vide : on garde le mot de passe actuel
                password = (read_account() or {}).get("password") or ""
                if not password:
                    return {"ok": False, "error": "password required"}
            if not password_ok(password):
                return {"ok": False, "error": "invalid password"}
            try:
                write_account(user, server, password)
            except OSError as error:
                log("Compte SIP impossible à écrire :", error)
                return {"ok": False, "error": "account not writable"}
            del password
            with self.lock:
                busy = self.in_call()
                self.state["aor"] = f"sip:{user}@{server}"
                if not busy:
                    self.state.update(registered=False, reg_error="")
            log(f"Compte SIP : {user}@{server} (relance de baresip)")
            self.restart_wanted = True   # la boucle principale attend la fin de l'appel en cours
            return {"ok": True, "later": busy}
        if cmd == "restart":
            self.restart_wanted = True
            return {"ok": True}
        return {"ok": False, "error": f"unknown command {cmd!r}"}

    @staticmethod
    def _reply(ok, data):
        return {"ok": ok, "data": data} if ok else {"ok": False, "error": data}

    def _set_mute(self, muted):
        """Coupe/rétablit le micro dans PipeWire (baresip 1.1.0 n'a pas de commande pour ça)."""
        run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "1" if muted else "0"])
        self.state["muted"] = muted

    # ------------------------------------------------------------------ ouvrir l'écran d'appel
    def maybe_open_ui(self):
        with self.lock:
            call = self.state["call"]
            if not call or call["direction"] != "in" or call["state"] != "ringing":
                return
            if self.spawned_for == call["id"] or not self.settings_value("auto_open", True):
                return
            call_id = call["id"]
        if ui_running():           # l'appli est déjà ouverte : elle affiche l'appel elle-même
            self.spawned_for = call_id
            return
        if keyboard_grabbed():     # une autre appli occupe l'écran : on réessaie dans 0,5 s
            return
        log("Ouverture de l'écran d'appel.")
        self._spawn_ui("--call")
        self.spawned_for = call_id

    def maybe_open_sms(self):
        """Texto reçu : on ouvre sa conversation, si l'écran est libre (lanceur affiché)."""
        with self.lock:
            pending = self.sms_pending
            if not pending:
                return
            key, received = pending
            if (time.time() - received > SMS_OPEN_WINDOW or self.state["dnd"] or self.in_call()
                    or not self.settings_value("sms_open", True)):
                self.sms_pending = None
                return
        if ui_running():           # l'appli ouverte affiche elle-même le nouveau texto
            self.sms_pending = None
            return
        if keyboard_grabbed():     # une autre appli occupe l'écran : on réessaie
            return
        self.sms_pending = None
        log("Ouverture de la conversation.")
        self._spawn_ui("--sms", key)

    def _spawn_ui(self, *args):
        CACHE.mkdir(parents=True, exist_ok=True)
        with open(CACHE / "app.log", "a") as logfile:
            self.ui_proc = subprocess.Popen([sys.executable, str(APP_DIR / "app.py"), *args],
                                            cwd=APP_DIR, stdin=subprocess.DEVNULL, stdout=logfile,
                                            stderr=subprocess.STDOUT, start_new_session=True)

    def settings_value(self, key, default):
        return read_json(SETTINGS_PATH, {}).get(key, default)

    # ------------------------------------------------------------------ boucle principale
    def serve(self):
        server = start_socket_server(self)
        signal.signal(signal.SIGTERM, lambda *_: self.shutdown(server))
        # Un baresip resté d'avant (lancé à la main dans le terminal ?) garderait le port 5060.
        if subprocess.run(["pgrep", "-x", "baresip"], capture_output=True).returncode == 0:
            log("Un baresip tourne déjà : on l'arrête, c'est le service qui s'en occupe.")
            subprocess.run(["pkill", "-x", "baresip"])
            time.sleep(1)
        self.start_baresip()
        last_net = last_reg = time.time()
        failures = 0
        while not self.stopping:
            time.sleep(0.5)
            now = time.time()
            busy = self.in_call()

            # baresip arrêté ou muet : on le relance (en espaçant si ça échoue en boucle)
            dead = self.proc is None or self.proc.poll() is not None or not self.ctl.connected
            if self.state["service"] == "no_account":
                dead = has_account()
            if (dead or self.restart_wanted) and not busy:
                if self.restart_wanted or now - getattr(self, "_last_start", 0) > min(60, 3 * 2 ** failures):
                    failures = 0 if self.restart_wanted else failures + 1
                    self.restart_wanted = False
                    self._last_start = now
                    self.start_baresip()
                    if self.ctl.connected:
                        failures = 0

            # Réseau : nouvelle adresse (clé Wi-Fi branchée/débranchée) -> baresip doit se relier
            if now - last_net > 5:
                last_net = now
                ips = local_ips()
                if ips != self.ips:
                    log("Réseau changé :", ", ".join(sorted(ips)) or "aucune adresse")
                    self.ips = ips
                    with self.lock:
                        self.state["ips"] = sorted(ips)
                    if not busy:
                        self.restart_wanted = True

            if now - last_reg > 30 and self.ctl.connected:
                last_reg = now
                self.refresh_registration()
                with self.lock:
                    self.state["volume"] = wpctl_volume()

            self.maybe_open_ui()
            self.maybe_open_sms()

            # Un appel terminé reste affiché 4 s (« Appel terminé »), puis disparaît.
            with self.lock:
                call = self.state["call"]
                if call and call["state"] == "ended" and now - (call["ended"] or now) > 4:
                    self.state["call"] = None
                # Appel sortant resté « en cours » sans réponse de baresip : on abandonne.
                if call and call["state"] == "calling" and now - call["started"] > 60:
                    call.update(state="ended", ended=now, reason="no answer")

    def in_call(self):
        call = self.state["call"]
        return bool(call and call["state"] != "ended")

    def shutdown(self, server):
        self.stopping = True
        log("Arrêt du service.")
        self.stop_baresip()
        server.shutdown()
        try:
            SOCKET_PATH.unlink()
        except OSError:
            pass
        sys.exit(0)


def start_socket_server(service):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                request = json.loads(self.rfile.readline() or b"{}")
                reply = service.handle(request)
            except Exception as error:
                reply = {"ok": False, "error": str(error)}
            self.wfile.write((json.dumps(reply, ensure_ascii=False) + "\n").encode())

    class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

    try:
        SOCKET_PATH.unlink()
    except OSError:
        pass
    server = Server(str(SOCKET_PATH), Handler)
    os.chmod(SOCKET_PATH, 0o600)  # seul l'utilisateur peut donner des ordres au téléphone
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def wait_for_user_session(timeout=180):
    """Installé par le paquet, le service est un service *système* qui tourne sous ton
    utilisateur (cardphone@<toi>.service) : il ne reçoit pas XDG_RUNTIME_DIR, le dossier de ta
    session (/run/user/<uid>) où vivent PipeWire (le son) et la socket de CardPhone.
    On le retrouve, et au démarrage on attend que la session et PipeWire soient prêts."""
    if os.environ.get("XDG_RUNTIME_DIR"):
        return                       # service utilisateur (installation de développement)
    run_dir = Path(f"/run/user/{os.getuid()}")
    os.environ["XDG_RUNTIME_DIR"] = str(run_dir)   # pour baresip (son) et wpctl (volume)
    deadline = time.time() + timeout
    while time.time() < deadline and not (run_dir / "pipewire-0").exists():
        time.sleep(1)
    if not run_dir.is_dir():
        log(f"Pas de session pour l'utilisateur ({run_dir}) : le service va réessayer.")
        sys.exit(1)                  # systemd relance le service (Restart=always)


def main():
    if "--status" in sys.argv:  # petit outil : python3 daemon.py --status
        from common import send_command
        print(json.dumps(send_command("state"), indent=2, ensure_ascii=False))
        return
    wait_for_user_session()
    PhoneService().serve()


if __name__ == "__main__":
    main()
