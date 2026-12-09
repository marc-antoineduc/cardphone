"""
Carnet de contacts du Cardputer : ~/.config/cardphone/contacts.json

    {"5145550199": "Maman", "4185550147": "Garage Tremblay"}

La clé est le numéro « normalisé » (common.number_key) : le même contact est reconnu
que l'appel arrive en 15145550199, 5145550199 ou (514) 555-0199.
"""

from common import CONFIG, number_key, read_json, write_json

CONTACTS_PATH = CONFIG / "contacts.json"


class Contacts:
    def __init__(self, path=CONTACTS_PATH):
        self.path = path
        self.names = read_json(path, {})

    def name_for(self, number):
        key = number_key(number)
        return self.names.get(key, "") if key else ""

    def set(self, number, name):
        """Enregistre (ou retire, si le nom est vide) le contact de ce numéro."""
        key = number_key(number)
        if not key:
            return
        name = name.strip()
        if name:
            self.names[key] = name
        else:
            self.names.pop(key, None)
        try:
            write_json(self.path, self.names)
        except OSError:
            pass

    def sorted(self):
        """[(numéro, nom)] par ordre alphabétique (sans tenir compte des majuscules)."""
        return sorted(self.names.items(), key=lambda item: item[1].casefold())
