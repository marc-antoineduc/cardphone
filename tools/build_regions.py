#!/usr/bin/env python3
"""
Fabrique regions.json : la région d'un numéro, en petit, à partir de la bibliothèque
phonenumbers de Google (paquet Debian python3-phonenumbers).

Pourquoi ne pas utiliser phonenumbers directement dans l'appli ? Sa base complète prend
plus de 3 s à charger et ~100 Mo de mémoire sur le Zero (352 Mo en tout). On n'en garde
que l'Amérique du Nord (indicatif 1 : ~32 000 préfixes, ex. 1514987 -> « Montreal, QC »)
et le nom des pays pour les autres indicatifs : quelques centaines de Ko, chargés en 0,1 s.

    python3 tools/build_regions.py regions.json     (sur le Zero, ou tout Linux avec phonenumbers)
"""

import json
import sys

import phonenumbers
from phonenumbers.geodata import GEOCODE_DATA
from phonenumbers.geodata.locale import LOCALE_DATA


def country_name(region, lang):
    names = LOCALE_DATA.get(region, {})
    name, seen = names.get(lang) or names.get("aa", ""), set()
    while name.startswith("*") and name not in seen:  # « *aa » = même nom que la langue aa
        seen.add(name)
        name = names.get(name[1:], "")
    return name


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "regions.json"
    names, index, prefixes = [], {}, {}
    for prefix, descr in GEOCODE_DATA.items():
        if not prefix.startswith("1") or "en" not in descr:
            continue
        text = descr["en"]
        if text not in index:
            index[text] = len(names)
            names.append(text)
        prefixes[prefix] = index[text]
    countries = {}
    for code, regions in phonenumbers.COUNTRY_CODE_TO_REGION_CODE.items():
        region = next((r for r in regions if r != "001"), None)
        if code == 1 or not region:
            continue
        countries[str(code)] = {"en": country_name(region, "en"), "fr": country_name(region, "fr")}
    data = {"source": f"phonenumbers {phonenumbers.__version__}", "names": names,
            "nanp": prefixes, "countries": countries}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{out}: {len(prefixes)} préfixes nord-américains, {len(names)} noms, {len(countries)} pays")


if __name__ == "__main__":
    main()
