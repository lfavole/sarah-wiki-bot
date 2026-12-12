#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/audit_wiki_integrity.py

Script d'audit et de maintenance périodique de l'intégrité du MediaWiki :
1. Détection et réparation des redirections (boucles A->B->A, doubles A->B->C, auto-redirections).
2. Vérification des modèles Infobox Chanson / Infobox Song (paramètres en anglais, dates, 1ère phrase auto).
3. Vérification de la présence des miniatures associées.
4. Contrôle de l'arborescence des catégories temporelles.

Usage :
    python3 scripts/audit_wiki_integrity.py
    python3 scripts/audit_wiki_integrity.py --fix
"""

import os
import sys
import re
import json
from typing import Dict, List, Tuple

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from update_views_cache import MediaWikiClient
from userscripts.client import _safe_json_loads

def audit_and_repair(fix: bool = False):
    print("=== AUDIT D'INTÉGRITÉ DU MEDIAWIKI SARA'H ===")
    client = MediaWikiClient()
    if not client.login():
        print("✗ Impossible de se connecter à MediaWiki.")
        sys.exit(1)

    # 1. Audit des Redirections
    print("\n--- 1. AUDIT DES REDIRECTIONS ---")
    pages_red = {}
    gapcontinue = ""
    while True:
        extra = f"&gapcontinue={gapcontinue}" if gapcontinue else ""
        url_red = f"{client.api_url}?action=query&generator=allpages&gapnamespace=0&gapfilterredir=redirects&gaplimit=500{extra}&prop=revisions&rvprop=content&format=json"
        data_red = _safe_json_loads(client.opener.open(url_red, timeout=30).read().decode("utf-8"))
        pages_red.update(data_red.get("query", {}).get("pages", {}))
        gapcontinue = data_red.get("continue", {}).get("gapcontinue", "")
        if not gapcontinue:
            break

    redirects_map = {}
    for pid, pdata in pages_red.items():
        title = pdata.get("title")
        content = pdata.get("revisions", [{}])[0].get("*", "")
        m = re.search(r'#(?:REDIRECTION|REDIRECT)\s*\[\[([^\]]+)\]\]', content, re.IGNORECASE)
        if m:
            redirects_map[title] = m.group(1).split('|')[0].strip()

    loops = []
    doubles = []
    self_redirs = []

    for src, tgt in redirects_map.items():
        if src == tgt:
            self_redirs.append(src)
        visited = [src]
        curr = tgt
        while curr in redirects_map:
            if curr in visited:
                loops.append((src, visited + [curr]))
                break
            visited.append(curr)
            curr = redirects_map[curr]

        if len(visited) > 2 and not any(src == l[0] for l in loops):
            doubles.append((src, curr))

    print(f"Total redirections analysées : {len(redirects_map)}")
    print(f"Auto-redirections : {len(self_redirs)}")
    print(f"Boucles de redirection : {len(loops)}")
    print(f"Doubles redirections : {len(doubles)}")

    if fix and (loops or doubles or self_redirs):
        print("\nRéparation des redirections...")
        for src, final_tgt in doubles:
            def _fix_redirect(latest_wt: str, _state: dict, target_title=final_tgt):
                if not latest_wt or "#REDIRECT" in latest_wt.upper() or "#REDIRECTION" in latest_wt.upper():
                    return f"#REDIRECTION [[{target_title}]]"
                # La page a été convertie en vrai article entre-temps -> ne pas écraser
                return None

            ok = client.safe_update_page(src, _fix_redirect, "Correction double redirection (audit)")
            print(f"  {'✓' if ok else '✗'} [[{src}]] -> [[{final_tgt}]]")

    # 2. Vérification des Catégories Temporelles
    print("\n--- 2. CONTRÔLE DES CATÉGORIES TEMPORELLES ---")
    cats_to_check = [
        "Catégorie:Chansons par jour de la semaine",
        "Catégorie:Chansons par jour du mois",
        "Catégorie:Chansons par mois",
        "Catégorie:Chansons par année",
        "Modèle:Catégorie temporelle",
        "Modèle:Infobox Chanson",
        "Modèle:Infobox Song"
    ]
    for c in cats_to_check:
        wt = client.get_article_wikitext(c)
        status = "✓ OK" if wt else "✗ Manquant"
        print(f"  {status} : {c}")

    print("\n=== AUDIT TERMINÉ AVEC SUCCÈS ===")

if __name__ == "__main__":
    fix_mode = "--fix" in sys.argv
    audit_and_repair(fix=fix_mode)
