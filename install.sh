#!/bin/bash
# Pendant le développement : installe CardPhone en lançant le code de CE dossier (~/cardphone).
#   - l'icône « CardPhone » sur l'écran d'accueil (lance app.py) ;
#   - le service qui reçoit les appels en arrière-plan (cardphone.service, démarre avec l'appareil).
# deploy.cmd suffit ensuite pour les mises à jour (puis : systemctl --user restart cardphone).
# Pour la version store, utilise plutôt packaging/build_deb.sh.
#
# Utilisation (sans sudo devant) :  bash install.sh

set -e
LAUNCH=/usr/share/APPLaunch
NAME=cardphone
APP_DIR="$(cd "$(dirname "$0")" && pwd)"

if [ "$(id -u)" -eq 0 ]; then
  echo "Lance ce script sans sudo : bash install.sh"; exit 1
fi
[ -f "$APP_DIR/app.py" ] || { echo "app.py introuvable dans $APP_DIR"; exit 1; }
command -v baresip >/dev/null || {
  echo "baresip n'est pas installé :  sudo apt install --no-install-recommends baresip-core"; exit 1; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "1/5  Script de lancement"
cat > "$TMP/$NAME" <<EOS
#!/bin/sh
mkdir -p "\$HOME/.cache/$NAME"
cd "$APP_DIR" || exit 1
exec /usr/bin/python3 app.py "\$@" >> "\$HOME/.cache/$NAME/app.log" 2>&1
EOS
sudo install -m 755 "$TMP/$NAME" "$LAUNCH/bin/$NAME"

echo "2/5  Icône"
python3 "$APP_DIR/make_icon.py" "$TMP/$NAME.png" 64 "$LAUNCH/share/images/m5cardputerzero-compass.png"
sudo install -m 644 "$TMP/$NAME.png" "$LAUNCH/share/images/$NAME.png"

echo "3/5  Fiche .desktop"
cat > "$TMP/$NAME.desktop" <<EOS
[Desktop Entry]
Type=Application
Name=CardPhone
Comment=Phone calls over voip.ms
Exec=$LAUNCH/bin/$NAME
Icon=share/images/$NAME.png
Terminal=false
Categories=Utility;Network;
StartupNotify=false
EOS
sudo install -m 644 "$TMP/$NAME.desktop" "$LAUNCH/applications/$NAME.desktop"

echo "4/5  Service d'arrière-plan (reçoit les appels)"
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/$NAME.service" <<EOS
[Unit]
Description=CardPhone : baresip + appels entrants
After=pipewire-pulse.service network-online.target
Wants=pipewire-pulse.service

[Service]
ExecStart=/usr/bin/python3 $APP_DIR/daemon.py
WorkingDirectory=$APP_DIR
Environment=PYTHONUNBUFFERED=1
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
EOS
systemctl --user daemon-reload
systemctl --user enable "$NAME.service" >/dev/null
systemctl --user restart "$NAME.service"

echo "5/5  Redémarrage du lanceur"
systemctl --user restart APPLaunch.service

echo
echo "C'est fait ! L'icône « CardPhone » est sur l'écran d'accueil, et le service tourne :"
systemctl --user --no-pager --lines=0 status "$NAME.service" | head -3
echo "Journal du service :  journalctl --user -u $NAME -f"
echo "Journal de l'appli :  cat ~/.cache/$NAME/app.log"
