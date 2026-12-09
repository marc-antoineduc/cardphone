"""
Région d'un numéro : « Montreal, QC », « Ontario », « Numéro sans frais », « France »...

Les données viennent de regions.json (fabriqué par tools/build_regions.py à partir de la
bibliothèque phonenumbers de Google). Pour l'Amérique du Nord, on cherche le plus long
préfixe connu : 1-514-987 (ville) avant 1-514 (province). Tout se fait sans Internet.
"""

import json
import re
from pathlib import Path

from common import number_key, peer_user
from i18n import get_language, tr

DATA_PATH = Path(__file__).resolve().parent / "regions.json"
TOLL_FREE = {"800", "833", "844", "855", "866", "877", "888"}

# Le français des noms canadiens les plus courants (la base n'existe qu'en anglais)
FR = {
    "Quebec": "Québec", "Montreal": "Montréal", "Quebec City": "Québec", "British Columbia": "Colombie-Britannique",
    "New Brunswick": "Nouveau-Brunswick", "Nova Scotia": "Nouvelle-Écosse",
    "Newfoundland and Labrador": "Terre-Neuve-et-Labrador", "Prince Edward Island": "Île-du-Prince-Édouard",
    "Northwest Territories": "Territoires du Nord-Ouest", "Nova Scotia/Prince Edward Island":
    "Nouvelle-Écosse / Î.-P.-É.", "Trois-Rivieres": "Trois-Rivières", "Levis": "Lévis",
    "Saint-Jerome": "Saint-Jérôme", "Riviere-du-Loup": "Rivière-du-Loup", "Rimouski": "Rimouski",
    "Saint-Jean-sur-Richelieu": "Saint-Jean-sur-Richelieu", "Sept-Iles": "Sept-Îles", "Val-d'Or": "Val-d'Or",
    "Montmagny": "Montmagny", "Becancour": "Bécancour", "Saint-Hyacinthe": "Saint-Hyacinthe",
    "California": "Californie", "Florida": "Floride", "Louisiana": "Louisiane", "Pennsylvania": "Pennsylvanie",
    "Virginia": "Virginie", "North Carolina": "Caroline du Nord", "South Carolina": "Caroline du Sud",
    "Georgia": "Géorgie", "New Mexico": "Nouveau-Mexique", "Hawaii": "Hawaï", "Alaska": "Alaska",
}

# Provinces, territoires et États (codes de 2 lettres) : voip.ms envoie parfois « CHICOUTIMI QC »
# à la place du nom de l'appelant. Ce n'est pas une personne, c'est la ville du numéro.
PLACE_CODES = set(
    "AB BC MB NB NL NS NT NU ON PE QC SK YT "
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ "
    "NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
_PLACE = re.compile(r"^([A-Z][A-Z .'\-]*?)\s*,?\s+([A-Z]{2})$")

_data = None
_cache = {}


def place_from_name(name):
    """« CHICOUTIMI QC » -> « Chicoutimi, QC » (« Montréal, QC » en français) ; "" si c'est un vrai nom."""
    match = _PLACE.match((name or "").strip())
    if not match or match.group(2) not in PLACE_CODES:
        return ""
    city = "-".join(part.capitalize() for part in match.group(1).title().split("-"))
    text = f"{city}, {match.group(2)}"
    return _french(text) if get_language() == "fr" else text


def _load():
    global _data
    if _data is None:
        try:
            _data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _data = {"names": [], "nanp": {}, "countries": {}}
    return _data


def _french(text):
    """« Montreal, QC » -> « Montréal, QC » ; « Quebec » -> « Québec »."""
    city, _, state = text.partition(", ")
    city = FR.get(city, city)
    return f"{city}, {state}" if state else city


def region_of(number):
    """Région du numéro (chiffres, ou adresse sip:...), ou "" si inconnue."""
    lang = get_language()
    key = (number, lang)
    if key not in _cache:
        _cache[key] = _lookup(number, lang)
    return _cache[key]


def _lookup(number, lang):
    user = peer_user(number)
    digits = number_key(number)
    if not digits:
        return ""
    data = _load()
    international = (user.startswith("+") and not user.startswith("+1")) or digits.startswith("011")
    if len(digits) == 10 and not international:
        if digits[:3] in TOLL_FREE:
            return tr("Toll-free number")
        full = "1" + digits
        for size in (7, 6, 5, 4):
            index = data["nanp"].get(full[:size])
            if index is not None:
                text = data["names"][index]
                return _french(text) if lang == "fr" else text
        return ""
    # International : 011 33 6... ou +33 6... -> on cherche l'indicatif du pays (1 à 3 chiffres)
    intl = digits[3:] if digits.startswith("011") else digits
    for size in (1, 2, 3):
        country = data["countries"].get(intl[:size])
        if country:
            return country.get(lang) or country.get("en", "")
    return ""
