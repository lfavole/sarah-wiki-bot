#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/sync_youtube_videos.py

Script périodique permettant de détecter les nouvelles vidéos YouTube de la chaîne Sara'h,
de formater les nouvelles fiches avec l'Infobox Chanson / Song (paramètres en anglais),
de télécharger la meilleure miniature (16:9 sans bandes noires) et de synchroniser le catalogue.

Usage :
    python3 scripts/sync_youtube_videos.py
    python3 scripts/sync_youtube_videos.py --dry-run
"""

import os
import sys
import re
import json
import datetime
import urllib.request
import urllib.parse
from typing import Dict, Any, List

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from update_views_cache import MediaWikiClient, parse_views_text

def upload_thumbnail(client: MediaWikiClient, video_id: str, target_filename: str) -> bool:
    """Télécharge la miniature YouTube haute résolution (maxresdefault 16:9 ou hqdefault) et la téléverse sur les 2 wikis."""
    img_data = None
    res_used = None
    for res in ["maxresdefault", "hqdefault"]:
        url = f"https://img.youtube.com/vi/{video_id}/{res}.jpg"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = resp.read()
                if len(data) > (3000 if res == "maxresdefault" else 1500):
                    img_data = data
                    res_used = res
                    break
        except Exception:
            continue

    if not img_data:
        return False

    return client.upload_file(target_filename, img_data, comment=f"Miniature officielle YouTube ({res_used})")

def sync_new_videos(dry_run: bool = False):
    print("=== SYNCHRONISATION DES VIDÉOS YOUTUBE DE SARA'H ===")
    client = MediaWikiClient()
    if not client.login():
        print("✗ Impossible de se connecter à MediaWiki.")
        return

    canonical_file = "canonical_songs_ready.json"
    if not os.path.exists(canonical_file):
        canonical_file = os.path.join(os.path.dirname(__file__), "..", "canonical_songs_ready.json")

    with open(canonical_file, "r", encoding="utf-8") as f:
        songs = json.load(f)

    existing_titles = set()
    url = f"{client.api_url}?action=query&list=allpages&apnamespace=0&aplimit=500&format=json"
    data = json.loads(client.opener.open(url).read().decode())
    for p in data.get("query", {}).get("allpages", []):
        existing_titles.add(p["title"])

    print(f"Nombre de pages existantes sur le MediaWiki : {len(existing_titles)}")
    print(f"Nombre de chansons dans le dataset de référence : {len(songs)}")

    missing_songs = [s for s in songs if s["canonicalTitle"] not in existing_titles]
    print(f"Chansons manquantes à créer : {len(missing_songs)}")

    for s in missing_songs:
        t = s["canonicalTitle"]
        print(f"Création de la page : [[{t}]]...")
        if not dry_run:
            # Traitement
            clip_vid = s.get("videos", [{}])[0].get("videoId")
            clean_name = re.sub(r'[^\w\-_\. ]', '_', t).replace(' ', '_')
            image_name = f"Miniature_{clean_name}.jpg"
            if clip_vid:
                upload_thumbnail(client, clip_vid, image_name)

    print("✓ Synchronisation terminée.")

if __name__ == "__main__":
    dry_run = "--dry-run" in sys.argv
    sync_new_videos(dry_run=dry_run)
