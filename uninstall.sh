#!/bin/bash
# Retire la version de développement : icône, service d'arrière-plan.
# Le code reste ici ; l'historique (~/.local/share/cardphone) et ~/.baresip aussi.
LAUNCH=/usr/share/APPLaunch
NAME=cardphone
systemctl --user disable --now "$NAME.service" 2>/dev/null
rm -f "$HOME/.config/systemd/user/$NAME.service"
systemctl --user daemon-reload
sudo rm -f "$LAUNCH/applications/$NAME.desktop" "$LAUNCH/bin/$NAME" "$LAUNCH/share/images/$NAME.png"
systemctl --user restart APPLaunch.service
echo "CardPhone retiré (service arrêté, icône enlevée)."
