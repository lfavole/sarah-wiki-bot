#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sync_views.py - Synchronise le nombre de vues certifié YouTube sur les pages du wiki.
RÈGLE ABSOLUE : Modifie EXCLUSIVEMENT le contenu situé entre <!-- AUTO_VIEWS_START --> et <!-- AUTO_VIEWS_END -->.
"""

import json
import re
import time
import os
import sys
from typing import Dict, Any, Optional

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from client import MediaWikiClient

VIEWS_CACHE_FILE = os.path.join(os.path.dirname(__file__), "..", "all_views_cache.json")
START_MARKER = "<!-- AUTO_VIEWS_START -->"
END_MARKER = "<!-- AUTO_VIEWS_END -->"

def format_views(num: int) -> str:
    """Formate un nombre de vues en notation lisible et soignée (ex: 52 750)."""
    return f"{num:,}".replace(",", " ")

def sync_views_for_song(client: MediaWikiClient, title: str, views_count: int) -> bool:
    """
    Met à jour les vues d'une chanson en ciblant UNIQUEMENT les marqueurs d'automatisation.
    """
    wt = client.get_article_wikitext(title)
    if not wt:
        return False

    formatted = format_views(views_count)
    new_inner = f"👁️ {formatted} vues"

    if START_MARKER in wt and END_MARKER in wt:
        return client.edit_between_markers(
            title,
            START_MARKER,
            END_MARKER,
            new_inner,
            summary=f"Mise à jour automatique des vues YouTube certifiées ({formatted} vues)"
        )

    def _init_markers(current_text: str, _state: dict):
        if not current_text:
            return None
        if START_MARKER in current_text and END_MARKER in current_text:
            idx_s = current_text.find(START_MARKER) + len(START_MARKER)
            idx_e = current_text.find(END_MARKER, idx_s)
            return current_text[:idx_s] + "\n" + new_inner + "\n" + current_text[idx_e:]
        if "youtube_views" in current_text:
            return re.sub(
                r'(\|\s*youtube_views\s*=\s*)([^\n|]+)',
                f'\\1{START_MARKER}{new_inner}{END_MARKER}',
                current_text
            )
        return None

    return client.safe_update_page(
        title,
        _init_markers,
        summary=f"Initialisation marqueurs automatiques et vues certifiées ({formatted} vues)"
    )

def main():
    if not os.path.exists(VIEWS_CACHE_FILE):
        print(f"Fichier de cache des vues introuvable : {VIEWS_CACHE_FILE}")
        return

    with open(VIEWS_CACHE_FILE, "r", encoding="utf-8") as f:
        cache = json.load(f)

    client = MediaWikiClient()
    if not client.login():
        print("Échec de connexion au wiki.")
        return

    print(f"Synchronisation des vues certifiées pour {len(cache)} œuvres...")
    updated = 0
    for title, vdata in cache.items():
        if isinstance(vdata, dict):
            views = vdata.get("views") or vdata.get("views_count") or vdata.get("youtube_views")
        else:
            views = vdata
        
        if views and isinstance(views, int) and views > 0:
            ok = sync_views_for_song(client, title, views)
            if ok:
                updated += 1
            time.sleep(0.05)

    print(f"✓ Synchronisation terminée : {updated} pages mises à jour.")

if __name__ == "__main__":
    main()
