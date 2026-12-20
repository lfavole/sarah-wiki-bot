#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
setup_common_css.py
Vérifie et met à jour de manière sûre (sans écrasement aveugle) les blocs CSS
dans MediaWiki:Common.css sur le Wiki local et Fandom.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from userscripts.client import MediaWikiClient

ODOMETER_START = "/* === SARAH_LIVE_ODOMETER_START === */"
ODOMETER_END = "/* === SARAH_LIVE_ODOMETER_END === */"

ODOMETER_CSS = f"""{ODOMETER_START}
/* Compteurs animés accessibles et adaptatifs (largeur de chiffres variable) */
.sarah-sr-only {{
    position: absolute !important;
    width: 1px !important;
    height: 1px !important;
    padding: 0 !important;
    margin: -1px !important;
    overflow: hidden !important;
    clip: rect(0, 0, 0, 0) !important;
    clip-path: inset(50%) !important;
    white-space: nowrap !important;
    border: 0 !important;
    user-select: none !important;
}}
.sarah-odometer {{
    display: inline;
    font-variant-numeric: tabular-nums;
}}
.sarah-odometer-visual {{
    display: inline;
    white-space: nowrap;
}}
.sarah-odometer-prefix,
.sarah-odometer-suffix,
.sarah-odometer-sep,
.sarah-odometer-static {{
    display: inline;
    white-space: pre;
}}
.sarah-odometer-slot {{
    display: inline-block;
    position: relative;
    vertical-align: baseline;
    line-height: inherit;
}}
.sarah-odometer-sizer {{
    display: block;
    visibility: hidden;
    line-height: inherit;
    user-select: none;
}}
.sarah-odometer-mask {{
    position: absolute;
    top: 0;
    bottom: 0;
    left: -0.15em;
    right: -0.15em;
    overflow: hidden;
    display: block;
}}
.sarah-odometer-track {{
    display: block;
    height: 100%;
    will-change: transform;
}}
.sarah-odometer-track.is-animating {{
    user-select: none;
}}
.sarah-odometer-num {{
    display: block;
    width: 100%;
    height: 100%;
    line-height: inherit;
    text-align: center;
}}
@media (prefers-reduced-motion: reduce) {{
    .sarah-odometer-track {{
        transition: none !important;
    }}
}}
{ODOMETER_END}"""


def upsert_odometer_block(css_text: str) -> str:
    if not css_text:
        return ODOMETER_CSS + "\n"
    pattern = re.compile(
        re.escape(ODOMETER_START) + r".*?" + re.escape(ODOMETER_END),
        re.DOTALL,
    )
    if pattern.search(css_text):
        return pattern.sub(lambda _m: ODOMETER_CSS, css_text, count=1).rstrip() + "\n"
    return css_text.rstrip() + "\n\n" + ODOMETER_CSS + "\n"


def main():
    client = MediaWikiClient(dual_sync=True)
    if not client.login():
        print("Erreur de connexion.")
        sys.exit(1)

    ok_fandom = client.fandom.safe_update_page(
        "MediaWiki:Common.css",
        lambda cur, _st: upsert_odometer_block(cur),
        summary="Ajout des styles CSS accessibles pour l'animation de chiffres défilants (largeur variable + reduced-motion)",
    )
    print("Fandom MediaWiki:Common.css :", ok_fandom)

    fandom_common = client.fandom.get_article_wikitext("MediaWiki:Common.css") or ""
    fandom_theme = client.fandom.get_article_wikitext("MediaWiki:Fandomdesktop.css") or ""
    if not fandom_common:
        print("MediaWiki:Common.css introuvable sur Fandom.")
        sys.exit(1)

    # Sur Local, Common.css doit contenir la base de mise en page + les surcharges thème Fandom
    if fandom_theme and "Thème FandomDesktop" in fandom_theme:
        target_local = fandom_common.rstrip() + "\n\n" + fandom_theme.strip() + "\n"
    else:
        target_local = fandom_common

    target_local = upsert_odometer_block(target_local)

    def _merge_local(current_css: str, _st: dict) -> str:
        # Ne jamais remplacer la base de mise en page par le seul thème
        if ".accueil-hero {" in target_local and ".infobox-chanson {" in target_local:
            return target_local
        return upsert_odometer_block(current_css)

    ok_local = client.local.safe_update_page(
        "MediaWiki:Common.css",
        _merge_local,
        summary="Synchronisation sûre de MediaWiki:Common.css (mise en page complète + thème Fandom + odomètre accessible)",
    )
    print("Local MediaWiki:Common.css :", ok_local)

    if not (ok_fandom and ok_local):
        sys.exit(1)


if __name__ == "__main__":
    main()
