#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
update_infobox_template.py
Déploie de façon sûre (verrouillage optimiste + classes CSS) Modèle:Infobox Chanson
depuis userscripts/new_infobox_template.txt et rétablit la redirection Modèle:Infobox Song.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from userscripts.client import MediaWikiClient

TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userscripts", "new_infobox_template.txt")


def main():
    with open(TEMPLATE_PATH, "r", encoding="utf-8") as f:
        infobox_wikitext = f.read().strip()

    client = MediaWikiClient(dual_sync=True)
    if not client.login():
        print("Erreur de login")
        return

    print("Mise à jour sûre de Modèle:Infobox Chanson...")
    ok1 = client.safe_update_page(
        "Modèle:Infobox Chanson",
        lambda _cur, _st: infobox_wikitext,
        summary="Restauration modèle CSS-classes avec support cover, youtube_clip, youtube_music et reupload_link",
    )
    print("Modèle:Infobox Chanson :", ok1)

    print("Restauration de Modèle:Infobox Song -> #REDIRECT [[Modèle:Infobox Chanson]]...")
    ok2 = client.safe_update_page(
        "Modèle:Infobox Song",
        lambda _cur, _st: "#REDIRECT [[Modèle:Infobox Chanson]]",
        summary="Redirection vers [[Modèle:Infobox Chanson]]",
    )
    print("Modèle:Infobox Song :", ok2)


if __name__ == "__main__":
    main()
