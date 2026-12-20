"""
Petits utilitaires système pour le Cardputer Zero.

- Mettre en pause / relancer le lanceur M5Stack (APPLaunch), qui sinon redessine
  sa barre d'état par-dessus notre appli.
- Lire l'heure et la batterie, pour les afficher nous-mêmes.

Les signaux Unix, c'est comme des messages envoyés à un programme :
    SIGSTOP = « fige-toi » (le programme ne fait plus rien, mais reste en mémoire)
    SIGCONT = « reprends où tu en étais »
C'est ce que fait Ctrl+Z dans un terminal, puis la commande « fg ».
"""

import os
import signal
import time
from pathlib import Path

LAUNCHER_MARKER = b"APPLaunch"  # dans le nom du programme du lanceur : M5CardputerZero-APPLaunch


def is_launcher(cmdline):
    """Le lanceur, c'est le programme dont le *nom* contient « APPLaunch »
    (/usr/share/APPLaunch/bin/M5CardputerZero-APPLaunch). On ne regarde que le nom du programme,
    pas son dossier ni ses arguments : les applis installées par paquet vivent aussi dans
    /usr/share/APPLaunch/, à commencer par le service de CardPhone
    (python3 /usr/share/APPLaunch/lib/cardphone/daemon.py), qu'il ne faut surtout pas figer."""
    program = cmdline.split(b"\0", 1)[0]
    return LAUNCHER_MARKER in program.rsplit(b"/", 1)[-1]


def find_launcher_pids():
    """Cherche les processus du lanceur dans /proc (un dossier par processus)."""
    pids = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes()
        except OSError:
            continue  # processus disparu entre-temps, ou pas le droit de lire
        if is_launcher(cmdline):
            pids.append(int(entry.name))
    return pids


class LauncherPause:
    """À utiliser avec « with » : le lanceur est figé dans le bloc, puis relancé.

        with LauncherPause():
            ...  # le lanceur ne dessine plus rien ici

    Le « with » garantit la relance même en cas d'erreur (comme try/finally en PHP).
    Si l'appli est tuée brutalement (kill -9), relance le lanceur à la main :
        pkill -CONT -f APPLaunch
    """

    def __init__(self):
        self.pids = []

    def __enter__(self):
        for pid in find_launcher_pids():
            try:
                os.kill(pid, signal.SIGSTOP)
                self.pids.append(pid)
            except OSError:
                pass  # processus d'un autre utilisateur : on ne peut pas le figer
        return self

    def __exit__(self, *exc):
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGCONT)
            except OSError:
                pass
        return False  # on ne cache pas les erreurs


def battery_status():
    """Retourne (pourcentage, en_charge) ou (None, False) si pas de batterie trouvée.

    Linux expose la batterie dans /sys/class/power_supply/<nom>/
    (sur le Zero, c'est la puce bq27220 vue dans la config de démarrage).
    """
    for supply in sorted(Path("/sys/class/power_supply").glob("*")):
        try:
            if (supply / "type").read_text().strip() != "Battery":
                continue
            capacity = int((supply / "capacity").read_text())
            charging = (supply / "status").read_text().strip() == "Charging"
            return capacity, charging
        except (OSError, ValueError):
            continue
    return None, False


def status_info():
    percent, charging = battery_status()
    return {"time": time.strftime("%H:%M"), "battery": percent, "charging": charging}
