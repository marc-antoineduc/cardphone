"""
Clavier du Cardputer Zero (evdev) : trouver le périphérique, nommer les touches,
et transformer une touche en caractère (pour composer un numéro).

Les flèches du Cardputer se font avec Fn + ; , . /  : selon le système, on reçoit
KEY_UP... ou directement KEY_SEMICOLON... On accepte donc les deux.
"""

import sys
from pathlib import Path

KEYBOARD_PATHS = ["/dev/input/cardputer-zero-internal", "/dev/input/by-path/platform-3f804000.i2c-event"]

ACTIONS = {
    "up": {"KEY_UP", "KEY_SEMICOLON"},
    "down": {"KEY_DOWN", "KEY_DOT"},
    "left": {"KEY_LEFT", "KEY_COMMA"},
    "right": {"KEY_RIGHT", "KEY_SLASH", "KEY_TAB"},
    "enter": {"KEY_ENTER", "KEY_KPENTER"},
    "esc": {"KEY_ESC"},
    "quit": {"KEY_ESC", "KEY_Q"},
    "erase": {"KEY_BACKSPACE", "KEY_DELETE"},
    "mute": {"KEY_M"},
    "vol_down": {"KEY_MINUS"},
    "vol_up": {"KEY_EQUAL"},
}
SHIFT_KEYS = {"KEY_LEFTSHIFT", "KEY_RIGHTSHIFT"}

# Caractères (normal, avec Maj) : chiffres pour composer, lettres pour le nom des contacts
CHARS = {f"KEY_{c.upper()}": (c, c.upper()) for c in "abcdefghijklmnopqrstuvwxyz"}
CHARS.update({f"KEY_{d}": (d, s) for d, s in zip("1234567890", "!@#$%^&*()")})
CHARS.update({
    "KEY_EQUAL": ("=", "+"), "KEY_DOT": (".", ">"), "KEY_COMMA": (",", "<"), "KEY_MINUS": ("-", "_"),
    "KEY_SLASH": ("/", "?"), "KEY_SEMICOLON": (";", ":"), "KEY_APOSTROPHE": ("'", '"'), "KEY_SPACE": (" ", " "),
})


def actions_of(names):
    """Ensemble des actions correspondant aux noms d'une touche."""
    return {action for action, keys in ACTIONS.items() if names & keys}


def char_of(names, shift):
    for name in names:
        if name in CHARS:
            return CHARS[name][1 if shift else 0]
    return None


def open_keyboard():
    import evdev
    for path in KEYBOARD_PATHS:
        if Path(path).exists():
            return evdev.InputDevice(path)
    for path in evdev.list_devices():  # plan B : chercher par nom
        device = evdev.InputDevice(path)
        if "tca8418" in device.name:
            return device
    sys.exit("Cardputer Zero keyboard not found.")


def key_names(event):
    """Un code de touche peut avoir plusieurs noms dans evdev : on retourne toujours un ensemble."""
    from evdev import ecodes
    names = ecodes.KEY.get(event.code, f"CODE_{event.code}")
    return set(names) if isinstance(names, (list, tuple)) else {names}
