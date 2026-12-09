"""
Envoi d'un texto (SMS) par voip.ms, sans passer par baresip.

baresip 1.1.0 ne sait envoyer un message qu'au « contact courant ». Ce module envoie donc
lui-même une requête SIP MESSAGE au serveur voip.ms, avec le sous-compte déjà configuré
dans ~/.baresip/accounts (setup_voipms.sh). voip.ms transforme ce MESSAGE en texto.

Comment ça marche, en bref :
  1. on envoie le MESSAGE (UDP, depuis un port libre : baresip garde le 5060) ;
  2. voip.ms répond 401 ou 407 « prouve qui tu es », avec un nombre au hasard (nonce) ;
  3. on renvoie le MESSAGE avec une preuve : un MD5 du nom d'utilisateur, du mot de passe
     et du nonce (« digest »). Le mot de passe lui-même ne voyage jamais ;
  4. voip.ms répond 200/202 (accepté) ou un code d'erreur.

Le mot de passe est lu dans le fichier de comptes et n'est jamais affiché ni journalisé.

Essai à la main, sur le Cardputer :
    python3 sms.py 5145550199 "Bonjour"
"""

import hashlib
import os
import re
import socket
import sys
import time
import uuid

from common import BARESIP_DIR

SIP_PORT = 5060
TIMEOUT = 10.0          # secondes pour obtenir une réponse finale
MAX_LENGTH = 2000       # octets : maximum de voip.ms par SIP (le service s'arrête à 480 caractères)


def read_account(path=None):
    """(utilisateur, serveur, mot de passe) du premier compte actif de baresip, ou None."""
    path = path or (BARESIP_DIR / "accounts")
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        aor = re.search(r"<sip:([^@>]+)@([^;>]+)", line)
        password = re.search(r";auth_pass=([^;]*)", line)
        if aor and password:
            user = re.search(r";auth_user=([^;]*)", line)
            return {
                "user": aor.group(1),
                "server": aor.group(2).split(":")[0],
                "auth_user": user.group(1) if user else aor.group(1),
                "password": password.group(1),
            }
    return None


def _md5(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _token():
    return uuid.uuid4().hex[:16]


def _parse_response(data):
    """(code, raison, en-têtes en minuscules) d'une réponse SIP, ou None si c'est autre chose."""
    try:
        text = data.decode("utf-8", errors="replace")
    except Exception:
        return None
    head = text.split("\r\n\r\n", 1)[0]
    lines = head.split("\r\n")
    status = re.match(r"SIP/2\.0 (\d{3}) ?(.*)", lines[0])
    if not status:
        return None
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            name, value = line.split(":", 1)
            name = name.strip().lower()
            name = {"i": "call-id", "v": "via"}.get(name, name)  # formes courtes
            headers.setdefault(name, value.strip())
    return int(status.group(1)), status.group(2).strip(), headers


def _digest_header(challenge, account, method, uri):
    """Construit la preuve d'identité (RFC 2617) à partir du défi de voip.ms."""
    params = dict(re.findall(r'(\w+)="?([^",]*)"?', challenge))
    realm, nonce = params.get("realm", ""), params.get("nonce", "")
    ha1 = _md5(f"{account['auth_user']}:{realm}:{account['password']}")
    ha2 = _md5(f"{method}:{uri}")
    fields = [f'username="{account["auth_user"]}"', f'realm="{realm}"', f'nonce="{nonce}"',
              f'uri="{uri}"', 'algorithm=MD5']
    qop = params.get("qop", "")
    if "auth" in [q.strip() for q in qop.split(",")]:
        cnonce, nc = _token(), "00000001"
        response = _md5(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}")
        fields += ["qop=auth", f"nc={nc}", f'cnonce="{cnonce}"']
    else:
        response = _md5(f"{ha1}:{nonce}:{ha2}")
    fields.append(f'response="{response}"')
    if "opaque" in params:
        fields.append(f'opaque="{params["opaque"]}"')
    return "Digest " + ", ".join(fields)


def _local_ip(server):
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect((server, SIP_PORT))
        return probe.getsockname()[0]
    finally:
        probe.close()


def send_sms(number, text, account=None, timeout=TIMEOUT):
    """Envoie `text` au numéro `number` (chiffres seulement, ex. 5145550199).

    Retourne {"ok": bool, "code": int|None, "reason": str}. Ne lève pas d'exception réseau."""
    number = re.sub(r"\D", "", str(number))
    if len(number) == 11 and number.startswith("1"):
        number = number[1:]
    if not number:
        return {"ok": False, "code": None, "reason": "numéro vide"}
    if not text.strip():
        return {"ok": False, "code": None, "reason": "message vide"}
    body = text.encode("utf-8")
    if len(body) > MAX_LENGTH:
        return {"ok": False, "code": None, "reason": "message trop long"}
    account = account or read_account()
    if not account:
        return {"ok": False, "code": None, "reason": "aucun compte SIP"}

    server = account["server"]
    try:
        server_addr = (socket.gethostbyname(server), SIP_PORT)
        my_ip = _local_ip(server)
    except OSError as error:
        return {"ok": False, "code": None, "reason": f"réseau : {error}"}

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 0))
    my_port = sock.getsockname()[1]
    uri = f"sip:{number}@{server}"
    call_id = f"{_token()}@{my_ip}"
    from_tag = _token()

    def build(cseq, auth_name=None, auth_value=None):
        lines = [
            f"MESSAGE {uri} SIP/2.0",
            f"Via: SIP/2.0/UDP {my_ip}:{my_port};branch=z9hG4bK{_token()};rport",
            "Max-Forwards: 70",
            f"From: <sip:{account['user']}@{server}>;tag={from_tag}",
            f"To: <{uri}>",
            f"Call-ID: {call_id}",
            f"CSeq: {cseq} MESSAGE",
            "User-Agent: CardPhone",
            "Content-Type: text/plain;charset=UTF-8",
        ]
        if auth_name:
            lines.append(f"{auth_name}: {auth_value}")
        lines.append(f"Content-Length: {len(body)}")
        return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + body

    def transact(packet, cseq):
        """Envoie et réessaie (UDP peut perdre un paquet) jusqu'à une réponse finale."""
        deadline = time.monotonic() + timeout
        resend_every, next_send = 0.5, 0.0
        provisional = False
        while time.monotonic() < deadline:
            now = time.monotonic()
            if not provisional and now >= next_send:
                sock.sendto(packet, server_addr)
                next_send = now + resend_every
                resend_every = min(resend_every * 2, 4.0)
            sock.settimeout(max(0.05, min(next_send, deadline) - time.monotonic()))
            try:
                data, _ = sock.recvfrom(65535)
            except socket.timeout:
                continue
            parsed = _parse_response(data)
            if not parsed:
                continue
            code, reason, headers = parsed
            if headers.get("call-id") != call_id or not headers.get("cseq", "").startswith(f"{cseq} "):
                continue
            if code < 200:
                provisional = True  # « 100 Trying » : voip.ms a reçu, on attend sans renvoyer
                continue
            return code, reason, headers
        return None

    try:
        result = transact(build(1), 1)
        if result and result[0] in (401, 407):
            code, _, headers = result
            challenge = headers.get("www-authenticate" if code == 401 else "proxy-authenticate", "")
            name = "Authorization" if code == 401 else "Proxy-Authorization"
            result = transact(build(2, name, _digest_header(challenge, account, "MESSAGE", uri)), 2)
    except OSError as error:
        return {"ok": False, "code": None, "reason": f"réseau : {error}"}
    finally:
        sock.close()

    if not result:
        return {"ok": False, "code": None, "reason": "pas de réponse de voip.ms"}
    code, reason, headers = result
    detail = headers.get("warning") or headers.get("reason") or ""
    return {"ok": 200 <= code < 300, "code": code,
            "reason": reason + (f" ({detail})" if detail else ""), "headers": headers}


def main():
    args = sys.argv[1:]
    verbose = "-v" in args
    args = [a for a in args if a != "-v"]
    if len(args) != 2:
        print(f"Usage : {os.path.basename(sys.argv[0])} [-v] NUMÉRO \"message\"")
        return 2
    result = send_sms(args[0], args[1])
    print(f"Résultat : {result['code']} {result['reason']}")
    if verbose:  # en-têtes de la réponse de voip.ms (elle ne contient aucun secret)
        for name, value in result.get("headers", {}).items():
            print(f"  {name}: {value}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
