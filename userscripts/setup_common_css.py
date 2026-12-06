#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
setup_common_css.py
Vérifie et met à jour de manière sûre (sans écrasement aveugle) les blocs CSS
dans MediaWiki:Common.css sur le Wiki local et Fandom.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from userscripts.client import MediaWikiClient


def main():
    client = MediaWikiClient(dual_sync=False)
    if not client.login():
        print("Erreur de connexion.")
        return

    fandom_common = client.fandom.get_article_wikitext("MediaWiki:Common.css") or ""
    fandom_theme = client.fandom.get_article_wikitext("MediaWiki:Fandomdesktop.css") or ""
    if not fandom_common:
        print("MediaWiki:Common.css introuvable sur Fandom.")
        return

    # Sur Local, Common.css doit contenir la base de mise en page + les surcharges thème Fandom
    if fandom_theme and "Thème FandomDesktop" in fandom_theme:
        target_local = fandom_common.rstrip() + "\n\n" + fandom_theme.strip() + "\n"
    else:
        target_local = fandom_common

    def _merge_local(current_css: str, _st: dict) -> str:
        # Ne jamais remplacer la base de mise en page par le seul thème
        if ".accueil-hero {" in target_local and ".infobox-chanson {" in target_local:
            return target_local
        return current_css

    ok = client.local.safe_update_page(
        "MediaWiki:Common.css",
        _merge_local,
        summary="Synchronisation sûre de MediaWiki:Common.css (mise en page complète + thème Fandom)",
    )
    print("Local MediaWiki:Common.css :", ok)


if __name__ == "__main__":
    main()
