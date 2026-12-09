#!/bin/bash
# Fabrique le paquet .deb de CardPhone pour le store (à lancer sur le Zero,
# ou sur n'importe quel Linux avec dpkg-deb et python3-pil).
#
#     bash packaging/build_deb.sh
#     -> build/cardphone_<version>_arm64.deb
#
# Contenu du paquet (conventions APPLaunch) :
#   /usr/share/APPLaunch/bin/cardphone                   script de lancement de l'appli
#   /usr/share/APPLaunch/lib/cardphone/*.py              le code (appli + service)
#   /usr/share/APPLaunch/applications/cardphone.desktop  la fiche de l'appli
#   /usr/share/APPLaunch/share/images/cardphone.png      l'icône du menu
#   /usr/lib/systemd/system/cardphone@.service           le service qui reçoit les appels
#
# Le service : le store n'accepte que les services *système* qui tournent sous un utilisateur
# normal (User=). cardphone@.service est un modèle : postinst active cardphone@<utilisateur>
# pour l'utilisateur du lanceur (User=%i), et daemon.py retrouve sa session (/run/user/<uid>).
#   État :     systemctl status 'cardphone@*'       Journal :  journalctl -u 'cardphone@*' -f
#
# Avant de tester le paquet sur un Zero où la version de développement est installée,
# retire-la :  bash ~/cardphone/uninstall.sh   (sinon son service passe avant celui du paquet).
# Test :  sudo dpkg -i build/cardphone_*_arm64.deb   (puis sudo apt -f install si une
# dépendance manque). Pour retirer :  sudo dpkg -r cardphone

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

NAME=cardphone
VERSION="$(python3 -c 'import json; print(json.load(open("app-builder.json"))["version"])')"
AUTHOR="$(python3 -c 'import json; a=json.load(open("app-builder.json"))["store"]["author"]; print(a["display_name"], "<" + a["github"] + "@users.noreply.github.com>")')"
LAUNCH=usr/share/APPLaunch
PKG="$ROOT/build/pkg"
OUT="$ROOT/build/${NAME}_${VERSION}_arm64.deb"

rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/$LAUNCH/bin" "$PKG/$LAUNCH/lib/$NAME" "$PKG/usr/lib/systemd/system" \
         "$PKG/$LAUNCH/applications" "$PKG/$LAUNCH/share/images"

echo "1/5  Code"
for f in "$ROOT"/*.py; do
  install -m 644 "$f" "$PKG/$LAUNCH/lib/$NAME/"
done
install -m 755 "$ROOT/setup_voipms.sh" "$PKG/$LAUNCH/lib/$NAME/"
install -m 644 "$ROOT/LICENSE" "$ROOT/regions.json" "$PKG/$LAUNCH/lib/$NAME/"

echo "2/5  Script de lancement + fiche .desktop"
cat > "$PKG/$LAUNCH/bin/$NAME" <<EOF
#!/bin/sh
# Lance CardPhone ; le journal aide à comprendre un plantage depuis le menu.
mkdir -p "\$HOME/.cache/$NAME"
exec /usr/bin/python3 /$LAUNCH/lib/$NAME/app.py "\$@" >> "\$HOME/.cache/$NAME/app.log" 2>&1
EOF
chmod 755 "$PKG/$LAUNCH/bin/$NAME"

cat > "$PKG/$LAUNCH/applications/$NAME.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=CardPhone
Comment=Phone calls over SIP
Exec=/$LAUNCH/bin/$NAME
Icon=share/images/$NAME.png
Terminal=false
Categories=Utility;Network;
StartupNotify=false
EOF

echo "3/5  Service d'arrière-plan (cardphone@<utilisateur>, jamais root)"
cat > "$PKG/usr/lib/systemd/system/$NAME@.service" <<EOF
[Unit]
Description=CardPhone : baresip + appels entrants (utilisateur %i)
After=network-online.target sound.target
Wants=network-online.target

[Service]
User=%i
ExecStart=/usr/bin/python3 /$LAUNCH/lib/$NAME/daemon.py
WorkingDirectory=/$LAUNCH/lib/$NAME
Environment=PYTHONUNBUFFERED=1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

echo "4/5  Icône (même taille que la boussole si elle existe, sinon 64 px)"
python3 "$ROOT/make_icon.py" "$PKG/$LAUNCH/share/images/$NAME.png" 64 \
        /usr/share/APPLaunch/share/images/m5cardputerzero-compass.png
mkdir -p "$ROOT/packaging"
[ -f "$ROOT/packaging/icon.png" ] || python3 "$ROOT/make_icon.py" "$ROOT/packaging/icon.png" 256

echo "5/5  Paquet"
cat > "$PKG/DEBIAN/control" <<EOF
Package: $NAME
Version: $VERSION
Architecture: arm64
Maintainer: $AUTHOR
Depends: python3, python3-pil, python3-numpy, python3-evdev, fonts-dejavu-core, baresip-core, wireplumber, iproute2
Section: comm
Priority: optional
Description: Phone calls over SIP for CardputerZero
 A background service keeps baresip registered to a SIP provider
 (tested with voip.ms). Incoming call screen over the home screen,
 dialer, texts, contacts, call history, caller name and
 do-not-disturb, on the CardputerZero screen and keyboard. The SIP
 account is set up in the app (Settings > SIP account).
EOF

# Pour chaque utilisateur qui fait tourner le lanceur (sinon l'utilisateur 1000) : on active
# son service CardPhone (cardphone@<utilisateur>) et on redémarre son lanceur pour la nouvelle icône.
cat > "$PKG/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
users=""
for uid in $(pgrep -f APPLaunch -d ' ' 2>/dev/null | xargs -r -n1 ps -o uid= -p 2>/dev/null | sort -u); do
  u="$(id -nu "$uid" 2>/dev/null)" && [ "$uid" != 0 ] && users="$users $u"
done
[ -n "$users" ] || users="$(getent passwd 1000 | cut -d: -f1)"
# Version 0.4.0 : le service était un service utilisateur (systemd --user)
systemctl --global disable cardphone.service >/dev/null 2>&1 || true
systemctl daemon-reload >/dev/null 2>&1 || true
for user in $users; do
  uid="$(id -u "$user")"
  as_user() { runuser -u "$user" -- env XDG_RUNTIME_DIR="/run/user/$uid" "$@" >/dev/null 2>&1 || true; }
  as_user systemctl --user stop cardphone.service
  as_user systemctl --user daemon-reload
  systemctl enable "cardphone@$user.service" >/dev/null 2>&1 || true
  systemctl restart "cardphone@$user.service" >/dev/null 2>&1 || true
  as_user systemctl --user restart APPLaunch.service
done
exit 0
EOF
cat > "$PKG/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = remove ] || [ "$1" = purge ]; then
  for unit in $(systemctl list-units --all --plain --no-legend 'cardphone@*.service' 2>/dev/null | awk '{print $1}') \
              $(cd /etc/systemd/system/multi-user.target.wants 2>/dev/null && ls cardphone@*.service 2>/dev/null); do
    systemctl disable --now "$unit" >/dev/null 2>&1 || true
  done
fi
exit 0
EOF
cat > "$PKG/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
systemctl daemon-reload >/dev/null 2>&1 || true
exit 0
EOF
chmod 755 "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/prerm" "$PKG/DEBIAN/postrm"

# Droits propres quel que soit le umask : dossiers 755, fichiers 644, programmes 755
find "$PKG" -type d -exec chmod 755 {} +
find "$PKG" -type f -exec chmod 644 {} +
chmod 755 "$PKG/$LAUNCH/bin/$NAME" "$PKG/$LAUNCH/lib/$NAME/setup_voipms.sh" \
          "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/prerm" "$PKG/DEBIAN/postrm"

mkdir -p "$ROOT/build"
dpkg-deb --root-owner-group --build "$PKG" "$OUT"
echo
echo "Paquet prêt : $OUT"
