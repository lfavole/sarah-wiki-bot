#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
enrich_metadata.py - Enrichit et corrige les titres et artistes originaux via iTunes / MusicBrainz.
Ajoute également les marqueurs de début et de fin pour l'automatisation.
"""

import json
import re
import time
import os
import sys

# Support import relatif et direct
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from client import MediaWikiClient

def update_song_page_metadata(client: MediaWikiClient, title: str, new_ot: str, new_oa: str, is_original: bool) -> bool:
    def _transform(wt: str, _state: dict):
        if not wt:
            print(f"Page introuvable : {title}")
            return None

        # Cas 1 : Infobox standard {{Infobox Chanson ou {{Infobox Song
        if "{{Infobox" in wt:
            if "original_title" in wt:
                wt = re.sub(r'(\|\s*original_title\s*=\s*)([^\n|]*)', lambda m: f'{m.group(1)}{new_ot}', wt)
            elif "titre_original" in wt:
                wt = re.sub(r'(\|\s*titre_original\s*=\s*)([^\n|]*)', lambda m: f'{m.group(1)}{new_ot}', wt)
            else:
                wt = re.sub(r'(\{\{Infobox[^\n]*\n(?:\|\s*title[^\n]*\n)?(?:\|\s*image[^\n]*\n)?)', lambda m: f'{m.group(1)}| original_title = {new_ot}\n', wt, count=1)

            if "original_artist" in wt:
                wt = re.sub(r'(\|\s*original_artist\s*=\s*)([^\n|]*)', lambda m: f'{m.group(1)}{new_oa}', wt)
            elif "artiste_original" in wt:
                wt = re.sub(r'(\|\s*artiste_original\s*=\s*)([^\n|]*)', lambda m: f'{m.group(1)}{new_oa}', wt)
            else:
                wt = re.sub(r'(\|\s*original_title[^\n]*\n)', lambda m: f'{m.group(1)}| original_artist = {new_oa}\n', wt, count=1)

            if "youtube_views" in wt:
                m_v = re.search(r'\|\s*youtube_views\s*=\s*([^\n|]+)', wt)
                if m_v:
                    raw_views = m_v.group(1).strip()
                    clean_views = re.sub(r'<!--\s*AUTO_VIEWS_(?:START|END)\s*-->', '', raw_views).strip()
                    marked_views = f"<!-- AUTO_VIEWS_START -->{clean_views}<!-- AUTO_VIEWS_END -->"
                    wt = re.sub(r'(\|\s*youtube_views\s*=\s*)([^\n|]+)', lambda m: f'{m.group(1)}{marked_views}', wt)

        # Cas 2 : Infobox tableau HTML (chansons archivées comme Boulbi, Celui, etc.)
        elif '{| class="infobox"' in wt:
            if "Titre original" in wt:
                wt = re.sub(r'(![^\n]*Titre original[^\n]*\n\|\s*style=[^\n]*\|\s*)([^\n|]+)', lambda m: f'{m.group(1)}{new_ot}', wt)
            if "Artiste original" in wt:
                wt = re.sub(r'(![^\n]*Artiste original[^\n]*\n\|\s*style=[^\n]*\|\s*)([^\n|]+)', lambda m: f'{m.group(1)}{new_oa}', wt)

        return wt

    return client.safe_update_page(
        title,
        _transform,
        summary=f"Enrichissement métadonnées iTunes/MusicBrainz & pose des marqueurs automatiques ({new_ot} - {new_oa})"
    )

def main():
    mapping_path = os.path.join(os.path.dirname(__file__), "..", "itunes_verified_mapping.json")
    if not os.path.exists(mapping_path):
        mapping_path = "itunes_verified_mapping.json"
    
    with open(mapping_path, "r", encoding="utf-8") as f:
        mapping = json.load(f)

    client = MediaWikiClient()
    if not client.login():
        print("Échec de connexion au wiki.")
        return

    print(f"Démarrage de la mise à jour des métadonnées pour {len(mapping)} chansons...")
    success_count = 0
    updated_count = 0

    for idx, item in enumerate(mapping, 1):
        title = item["title"]
        not_ = item["new_ot"]
        noa_ = item["new_oa"]
        is_orig = item.get("is_original", False)
        old_ot = item.get("old_ot", "")
        old_oa = item.get("old_oa", "")

        changed = (old_ot != not_ or old_oa != noa_)
        if changed:
            print(f"[{idx}/{len(mapping)}] Mise à jour de '{title}' : {not_} / {noa_}...")
        
        ok = update_song_page_metadata(client, title, not_, noa_, is_orig)
        if ok:
            success_count += 1
            if changed:
                updated_count += 1
        time.sleep(0.05)

    print(f"\n✓ Terminé ! {success_count}/{len(mapping)} pages traitées avec succès.")
    print(f"✓ {updated_count} pages avec corrections de métadonnées et marqueurs automatiques enregistrés.")

if __name__ == "__main__":
    main()
