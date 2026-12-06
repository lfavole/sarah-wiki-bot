#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
create_missing_songs.py - Détecte et crée automatiquement les pages de chansons manquantes ou nouvellement publiées sur YouTube.
Inclut d'office les marqueurs automatiques pour les futures mises à jour périodiques.
"""

import json
import re
import os
import sys
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from client import MediaWikiClient

SARAH_VIDEOS_FILE = os.path.join(os.path.dirname(__file__), "..", "sarah_videos.json")

def clean_title(raw_title: str) -> str:
    """Nettoie le titre YouTube pour créer le titre d'article wiki canonique."""
    title = raw_title
    # Retirer les suffixes standards
    title = re.sub(r'\s*\(\s*SARA\'?H\s+COVER\s*\)', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*\|\s*SARA\'?H\s+COVER', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*\[\s*CLIP\s+OFFICIEL\s*\]', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*\(\s*CLIP\s+OFFICIEL\s*\)', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*\|\s*CLIP\s+OFFICIEL', '', title, flags=re.IGNORECASE)
    title = re.sub(r'\s*\(PAROLES\s*\/\s*LYRICS\)', '', title, flags=re.IGNORECASE)
    title = title.strip()

    # Si tout est en majuscules, convertir en casse de titre
    if title.isupper() and len(title) > 3:
        title = title.title()
    return title

def generate_song_wikitext(title: str, video_id: str, views_formatted: str, publish_date: str = "") -> str:
    """Génère le wikitext initial d'une chanson avec ses marqueurs automatiques."""
    yt_url = f"https://www.youtube.com/watch?v={video_id}"
    ytm_url = f"https://music.youtube.com/watch?v={video_id}"
    
    return f"""{{{{Infobox Chanson
| title = {title}
| original_title = 
| original_artist = 
| artist = [[Sara'h]]
| release_date = {publish_date}
| type = [[:Catégorie:Reprise|Reprise]]
| adaptation = [[Sara'h]], [[Nico Staf]]
| youtube_views = <!-- AUTO_VIEWS_START -->👁️ {views_formatted} vues<!-- AUTO_VIEWS_END -->
| youtube_clip = [{yt_url} ▶ Regarder le clip]
| youtube_music = [{ytm_url} ▶ Écouter sur YouTube Music]
}}}}

'''{title}''' est une reprise interprétée par [[Sara'h]], publiée sur sa chaîne YouTube officielle.

== Vidéo officielle ==
* [{{{yt_url}}} Voir le clip sur la chaîne officielle de Sara'h]

== Crédits et production ==
* Interprète : [[Sara'h]]
* Adaptation et arrangements : [[Nico Staf]], [[Sara'h]]

[[Catégorie:Chanson de Sara'h]]
[[Catégorie:Reprise]]
"""

def main():
    if not os.path.exists(SARAH_VIDEOS_FILE):
        print(f"Fichier vidéo non trouvé : {SARAH_VIDEOS_FILE}")
        return

    with open(SARAH_VIDEOS_FILE, "r", encoding="utf-8") as f:
        videos = json.load(f)

    client = MediaWikiClient()
    if not client.login():
        print("Échec de connexion au wiki.")
        return

    print(f"Analyse de {len(videos)} vidéos pour repérage de pages manquantes...")
    created = 0

    for v in videos:
        raw_title = v.get("title", "")
        vid = v.get("videoId", "")
        if not vid or not raw_title:
            continue

        wiki_title = clean_title(raw_title)
        existing_state = client.get_page_state(wiki_title)
        if not existing_state["exists"]:
            # Création atomique uniquement si la page n'existe toujours pas (create_only=True)
            meta_parts = v.get("meta", [{}])[0].get("metadataParts", [])
            views_txt = meta_parts[0].get("text", {}).get("content", "0") if meta_parts else "0"
            date_txt = meta_parts[1].get("text", {}).get("content", "") if len(meta_parts) > 1 else ""

            wikitext = generate_song_wikitext(wiki_title, vid, views_txt, date_txt)
            print(f"+ Création de la page manquante : '{wiki_title}'...")
            ok_l = client.local.create_or_edit_page(wiki_title, wikitext, summary=f"Création automatique nouvelle chanson : {wiki_title}", create_only=True)
            ok_f = client.fandom.create_or_edit_page(wiki_title, wikitext, summary=f"Création automatique nouvelle chanson : {wiki_title}", create_only=True) if client.dual_sync else True
            if ok_l and ok_f:
                created += 1
            time.sleep(0.1)

    print(f"✓ Analyse terminée. {created} nouvelles pages créées.")

if __name__ == "__main__":
    main()
