#!/bin/bash
# Branche baresip sur ton numéro voip.ms (à lancer sur le Cardputer Zero).
#
# Il te demande le serveur, le nom du sous-compte et son mot de passe.
# Le mot de passe ne s'affiche pas et n'est écrit que dans ~/.baresip/accounts,
# lisible par toi seul. Ensuite, le script teste la connexion à voip.ms.
#
# Plus simple : l'écran Réglages › Compte SIP de CardPhone fait la même chose.
# Depuis le PC :   ssh -t <utilisateur>@<cardputer>.local bash ~/cardphone/setup_voipms.sh
# Sur le Zero :    bash ~/cardphone/setup_voipms.sh

set -u
ACC="$HOME/.baresip/accounts"

if [ ! -f "$ACC" ]; then
    echo "Pas de $ACC : lance d'abord « baresip » une fois pour le créer."
    exit 1
fi
if pgrep -x baresip >/dev/null; then
    echo "baresip tourne déjà (touche q pour le quitter), puis relance ce script."
    exit 1
fi

echo "== Compte voip.ms pour baresip =="
read -rp "Serveur (ex. montreal2.voip.ms) : " SERVER
read -rp "Sous-compte (ex. 123456_zero) : " USER
read -rsp "Mot de passe du sous-compte (invisible) : " PASS; echo

SERVER="${SERVER// /}"; USER="${USER// /}"
if [ -z "$SERVER" ] || [ -z "$USER" ] || [ -z "$PASS" ]; then
    echo "Un champ est vide : rien n'a été changé."; exit 1
fi
case "$SERVER" in
    *.voip.ms) ;;
    *) echo "Le serveur doit finir par .voip.ms (ex. montreal2.voip.ms)."; exit 1 ;;
esac
# Ces caractères casseraient la ligne du compte dans le fichier de baresip.
if [[ "$PASS" =~ [\;\>\<\"\ ] ]]; then
    echo "Le mot de passe contient ; < > \" ou une espace, que baresip ne sait pas lire ici."
    echo "Change-le chez voip.ms (lettres, chiffres et par ex. - _ . ! @ % +), puis relance."
    exit 1
fi

# On garde une copie, on met en commentaire les autres comptes actifs
# (dont le compte local de test) et on remplace l'ancien compte voip.ms s'il y en a un.
cp "$ACC" "$ACC.bak"
TMP="$(mktemp)"
grep -v -e "voip.ms>" -e "^# voip.ms (écrit" "$ACC" | sed -E 's/^(<sip:|"[^"]*" <sip:)/# &/' > "$TMP"
{
    cat "$TMP"
    echo ""
    echo "# voip.ms (écrit par setup_voipms.sh le $(date '+%Y-%m-%d %H:%M'))"
    echo "\"Cardputer\" <sip:${USER}@${SERVER}>;auth_pass=${PASS};regint=120;answermode=manual;audio_codecs=G722/16000/1,PCMU,PCMA"
} > "$ACC"
rm -f "$TMP"
chmod 600 "$ACC" "$ACC.bak"
unset PASS
echo "Compte enregistré pour ${USER}@${SERVER} (copie de l'ancien fichier : accounts.bak)."

echo "Test de connexion à voip.ms (10 s)..."
LOG="$(mktemp)"
baresip -t 10 >"$LOG" 2>&1 </dev/null
if grep -q "200 OK" "$LOG"; then
    echo "OK : le Cardputer est enregistré chez voip.ms."
    echo "Lance « baresip », puis appelle ton numéro : touche a pour décrocher, b pour raccrocher."
elif grep -q -E "401|403" "$LOG"; then
    echo "Refusé par voip.ms (mauvais sous-compte ou mot de passe ?)."
else
    echo "Pas de réponse claire de voip.ms. Dernières lignes :"
fi
grep -E "voip.ms|SIP/2.0|[0-9]{3} [A-Z]" "$LOG" | grep -v -i "auth_pass" | tail -5
rm -f "$LOG"
