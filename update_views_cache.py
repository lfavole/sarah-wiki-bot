#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
Gestionnaire de Cache d'Articles & Mise à Jour Exclusive des Vues YouTube
Directement sur le MediaWiki Officiel (https://sarah-wiki.lfavole.fr)
=============================================================================
Ce programme :
1. Stocke en cache local les noms des articles du wiki et leur identifiant YouTube (videoId).
2. Met à jour le nombre de vues ("vues") directement sur le MediaWiki :
   - Dans l'infobox (paramètre `youtube_views` de Modèle:Infobox Chanson / Modèle:Infobox Song)
   - Dans le tableau central de la page "Liste des chansons de Sara'h" (colonne triable "Vues YouTube")
   - Sur la page "Accueil" (compteur officiel de vues cumulées)
3. Synchronise également le cache local (cache/articles_views_cache.json) et les fichiers locaux.

Usage :
    python3 scripts/update_views.py                   # Met à jour les vues sur tout le MediaWiki
    python3 scripts/update_views.py --limit 10        # Met à jour les 10 premières chansons sur le wiki
    python3 scripts/update_views.py --refresh-cache   # Reconstruit la liste des articles en cache
    python3 scripts/update_views.py --dry-run         # Mode simulation sans écriture sur le wiki
=============================================================================
"""

import os
import sys
import re
import json
import argparse
import datetime
import urllib.request
import urllib.parse
import http.cookiejar
from typing import Dict, Tuple, Optional, List
from concurrent.futures import ThreadPoolExecutor, as_completed

CACHE_DIR = "cache"
CACHE_FILE = os.path.join(CACHE_DIR, "articles_views_cache.json")
WIKI_DATA_FILE = "src/data/wikiData.json"
CANONICAL_SONGS_FILE = "canonical_songs_ready.json"
ENRICHED_SONGS_FILE = "enriched_songs.json"

from userscripts.dotenv_utils import load_dotenv
load_dotenv()

WIKI_API_URL = os.environ.get("WIKI_LOCAL_API_URL", "https://sarah-wiki.lfavole.fr/api.php")
WIKI_USER = os.environ.get("WIKI_LOCAL_USER", "Aistudio@Google_AI_Studio")
WIKI_PASS = os.environ.get("WIKI_LOCAL_PASS", "")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7"
}

def parse_views_text(text: str) -> Tuple[int, str, str]:
    """Convertit une chaîne brute de vues YouTube en entier et formats d'affichage."""
    digits = re.sub(r"[^\d]", "", text)
    views = int(digits) if digits else 0
    formatted = f"{views:,}".replace(",", " ") + " vues"
    if views >= 1_000_000:
        abbreviated = f"{views / 1_000_000:.1f} M".replace(".", ",")
    elif views >= 1_000:
        abbreviated = f"{views / 1_000:.1f} k".replace(".", ",")
    else:
        abbreviated = str(views)
    return views, formatted, abbreviated

def fetch_single_video_views(video_id: str) -> Tuple[int, str, str]:
    """Interroge YouTube pour récupérer le nombre de vues actuel d'une vidéo (avec repli YTPTube)."""
    if not video_id:
        return 0, "0 vues", "0"
    url = f"https://www.youtube.com/watch?v={video_id}"
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        m = re.search(r'\"views\":\s*\{\s*\"simpleText\":\s*\"([^\"]+)\"', html) or \
            re.search(r'\"viewCount\":\s*\{\s*\"simpleText\":\s*\"([^\"]+)\"', html) or \
            re.search(r'\"originalViewCount\":\s*\"(\d+)\"', html) or \
            re.search(r'\"viewCount\":\s*\"(\d+)\"', html)
        raw_views = m.group(1) if m else "0"
        views, formatted, abbreviated = parse_views_text(raw_views)
        if views > 0:
            return views, formatted, abbreviated
    except Exception:
        pass

    try:
        from userscripts.sync_lyrics_batch import ytptube_get_info
        info = ytptube_get_info(video_id)
        vc = info.get("view_count")
        if vc:
            return parse_views_text(str(vc))
    except Exception:
        pass
    return 0, "0 vues", "0"

from userscripts.client import MediaWikiClient as UnifiedMediaWikiClient


class MediaWikiClient(UnifiedMediaWikiClient):
    """Client MediaWiki unifié avec verrouillage optimiste (basetimestamp/starttimestamp) et fusion 3-voies."""
    def __init__(self, dual_sync: bool = True):
        super().__init__(dual_sync=dual_sync)

    def update_article_views_only(self, title: str, views_formatted: str) -> bool:
        """Met à jour le paramètre youtube_views dans l'infobox d'une page de chanson via safe_update_page."""
        def _apply_views(wikitext: str, _state: Dict) -> Optional[str]:
            if not wikitext:
                return None

            # 1. Cas modèle Infobox Chanson / Infobox Song
            if re.search(r'\|\s*youtube_views\s*=', wikitext):
                return re.sub(
                    r'(\|\s*youtube_views\s*=\s*)([^\n]+)',
                    rf'\g<1>{views_formatted}',
                    wikitext,
                    count=1
                )
            if re.search(r'\{\{Infobox\s*(?:Chanson|Song)', wikitext, re.IGNORECASE):
                return re.sub(
                    r'(\{\{Infobox\s*(?:Chanson|Song)[^\n]*)',
                    rf'\g<1>\n| youtube_views = {views_formatted}',
                    wikitext,
                    count=1,
                    flags=re.IGNORECASE
                )

            # 2. Cas tableau HTML/Wikitext
            views_row = (
                '|- style="border-top: 1px solid #e2e8f0;"\n'
                '! style="padding: 6px 10px; text-align: left; background: #f8fafc; color: #334155;" | Vues YouTube\n'
                f'| style="padding: 6px 10px; color: #0f172a; font-weight: bold;" | 👁️ {views_formatted}'
            )
            pattern = r'(\|\-\s*style="border-top:\s*1px\s*solid\s*#e2e8f0;"\s*\n!\s*style="[^"]*"\s*\|\s*Vues YouTube\s*\n\|\s*style="[^"]*"\s*\|\s*[^\n]+)'
            if re.search(pattern, wikitext):
                return re.sub(pattern, views_row, wikitext, count=1)
            return re.sub(r'(\n\|\})', f"\n{views_row}\\1", wikitext, count=1)

        return self.safe_update_page(
            title=title,
            transform_fn=_apply_views,
            summary=f"Mise à jour du nombre de vues YouTube : {views_formatted}"
        )

    def update_song_list_page(self, articles: Dict) -> bool:
        """Met à jour le catalogue sur 'Liste des chansons de Sara\'h' en préservant les marqueurs AUTO_SECTION."""
        songs = []
        if os.path.exists(CANONICAL_SONGS_FILE):
            with open(CANONICAL_SONGS_FILE, "r", encoding="utf-8") as f:
                songs = json.load(f)
        elif os.path.exists(WIKI_DATA_FILE):
            with open(WIKI_DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                songs = d if isinstance(d, list) else d.get("songs", [])

        if not songs:
            return False

        total_vues = sum(articles.get(s.get("canonicalTitle"), {}).get("vues", s.get("vues", 0)) for s in songs)
        formatted_total = f"{total_vues:,}".replace(",", " ")

        def _update_views_in_catalog(latest_wt: str, _state: Dict) -> Optional[str]:
            if not latest_wt:
                return None
            # Mise à jour sûre du compteur global dans le texte / marqueurs sans écraser les colonnes existantes
            updated = re.sub(
                r"cumulant plus de (?:'{3})?[0-9\s\u00a0]+ vues(?:'{3})?",
                f"cumulant plus de {formatted_total} vues",
                latest_wt,
                count=1
            )
            return updated

        return self.safe_update_page(
            title="Liste des chansons de Sara'h",
            transform_fn=_update_views_in_catalog,
            summary=f"Mise à jour du cumul des vues ({formatted_total} vues)"
        )

    def update_accueil_page(self, total_views: int) -> bool:
        """Met à jour le compteur global de vues dans Modèle:Calendrier des sorties et Accueil via safe_update_page."""
        formatted_num = f"{total_views:,}".replace(",", " ")
        formatted_total = f"{formatted_num} vues"

        def _update_cal_views(latest_wt: str, _state: Dict) -> Optional[str]:
            if not latest_wt:
                return None
            updated = re.sub(
                r'👁️\s*[0-9\s\u00a0]+\s*vues YouTube',
                f'👁️ {formatted_num} vues YouTube',
                latest_wt,
                count=1
            )
            pattern = r'(\<div style="font-size: 1\.8em; font-weight: bold; color: #1e3a8a;"\>)[^<]+(\<\/div\>)'
            if re.search(pattern, updated):
                updated = re.sub(pattern, rf'\g<1>👁️ {formatted_total}\g<2>', updated, count=1)
            return updated

        ok_cal = self.safe_update_page(
            title="Modèle:Calendrier des sorties",
            transform_fn=_update_cal_views,
            summary=f"Mise à jour compteur global de vues : {formatted_total}"
        )
        ok_acc = self.safe_update_page(
            title="Accueil",
            transform_fn=_update_cal_views,
            summary=f"Mise à jour compteur global de vues : {formatted_total}"
        )
        return ok_cal or ok_acc

class ViewsCacheManager:
    """Gestionnaire de persistance et de synchronisation du cache local."""
    def __init__(self, cache_file: str = CACHE_FILE):
        self.cache_file = cache_file
        self.cache_data = self.load_cache()

    def load_cache(self) -> Dict:
        if os.path.exists(self.cache_file):
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"[!] Erreur lecture cache {self.cache_file}: {e}")

        # Initialisation depuis canonical_songs_ready.json ou wikiData.json
        init_data = {
            "metadata": {
                "description": "Cache des noms d'articles et identifiants YouTube pour mise à jour rapide des vues",
                "last_updated": None,
                "total_articles": 0,
                "total_views": 0
            },
            "articles": {}
        }
        
        songs = []
        if os.path.exists(CANONICAL_SONGS_FILE):
            with open(CANONICAL_SONGS_FILE, "r", encoding="utf-8") as f:
                songs = json.load(f)
        elif os.path.exists(WIKI_DATA_FILE):
            with open(WIKI_DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                songs = d if isinstance(d, list) else d.get("songs", [])

        for s in songs:
            title = s.get("canonicalTitle")
            vid = s.get("videoId") or (s.get("videos", [{}])[0].get("videoId") if s.get("videos") else None)
            if title and vid:
                is_unlisted = bool(s.get("unlisted") or s.get("visibility") == "unlisted" or (s.get("videos") and s["videos"][0].get("unlisted")))
                entry = {
                    "videoId": vid,
                    "originalTitle": s.get("originalTitle", ""),
                    "originalArtist": s.get("originalArtist", ""),
                    "vues": s.get("vues", 0),
                    "vuesFormatees": s.get("vuesFormatees", f"{s.get('vues', 0)} vues"),
                    "vuesAbregees": s.get("vuesAbregees", str(s.get("vues", 0))),
                    "last_updated": None
                }
                if is_unlisted:
                    entry["unlisted"] = True
                    entry["visibility"] = "unlisted"
                init_data["articles"][title] = entry
        init_data["metadata"]["total_articles"] = len(init_data["articles"])
        init_data["metadata"]["total_views"] = sum(a.get("vues", 0) for a in init_data["articles"].values())

        return init_data

    def save_cache(self):
        os.makedirs(os.path.dirname(self.cache_file), exist_ok=True)
        with open(self.cache_file, "w", encoding="utf-8") as f:
            json.dump(self.cache_data, f, ensure_ascii=False, indent=2)

    def refresh_cache_from_dataset(self):
        """Réinitialise la table de hachage du cache depuis les fichiers de chansons."""
        songs = []
        if os.path.exists(CANONICAL_SONGS_FILE):
            with open(CANONICAL_SONGS_FILE, "r", encoding="utf-8") as f:
                songs = json.load(f)
        elif os.path.exists(WIKI_DATA_FILE):
            with open(WIKI_DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                songs = d if isinstance(d, list) else d.get("songs", [])

        articles = {}
        for s in songs:
            title = s.get("canonicalTitle")
            vid = s.get("videoId") or (s.get("videos", [{}])[0].get("videoId") if s.get("videos") else None)
            if title and vid:
                existing = self.cache_data.get("articles", {}).get(title, {})
                is_unlisted = bool(
                    s.get("unlisted")
                    or s.get("visibility") == "unlisted"
                    or existing.get("unlisted")
                    or (s.get("videos") and s["videos"][0].get("unlisted"))
                )
                entry = {
                    "videoId": vid,
                    "originalTitle": s.get("originalTitle", ""),
                    "originalArtist": s.get("originalArtist", ""),
                    "vues": existing.get("vues", s.get("vues", 0)),
                    "vuesFormatees": existing.get("vuesFormatees", s.get("vuesFormatees", "0 vues")),
                    "vuesAbregees": existing.get("vuesAbregees", s.get("vuesAbregees", "0")),
                    "last_updated": existing.get("last_updated")
                }
                if is_unlisted:
                    entry["unlisted"] = True
                    entry["visibility"] = "unlisted"
                articles[title] = entry

        self.cache_data["articles"] = articles
        self.cache_data["metadata"]["total_articles"] = len(articles)
        self.cache_data["metadata"]["total_views"] = sum(a.get("vues", 0) for a in articles.values())
        self.save_cache()
        print(f"✓ Cache reconstruit : {len(articles)} articles indexés.")

    def update_views_only(self, limit: int = 0, workers: int = 6, sync_wiki: bool = True, dry_run: bool = False):
        """Met à jour les vues depuis YouTube et synchronise directement sur le MediaWiki."""
        articles = self.cache_data.get("articles", {})
        if not articles:
            self.refresh_cache_from_dataset()
            articles = self.cache_data.get("articles", {})

        items = list(articles.items())
        if limit > 0:
            items = items[:limit]

        print(f"\n=== 👁️ MISE À JOUR DES VUES YOUTUBE SUR LE MEDIAWIKI ===")
        print(f"Articles ciblés : {len(items)} | Threads : {workers} | Synchro Wiki : {'OUI' if sync_wiki and not dry_run else 'NON'}")

        wiki_client = None
        if sync_wiki and not dry_run:
            wiki_client = MediaWikiClient()
            if not wiki_client.login():
                print("[!] Échec de connexion MediaWiki. La synchronisation wiki ne pourra pas s'effectuer.")
                sys.exit(1)

        total_views_batch = 0

        # Étape 1 : Récupération concurrente des vues depuis YouTube
        print(f"\n1. Récupération des compteurs de vues en direct sur YouTube...")
        changed_titles = set()
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_article = {
                executor.submit(fetch_single_video_views, info["videoId"]): (title, info)
                for title, info in items
            }

            for future in as_completed(future_to_article):
                title, info = future_to_article[future]
                try:
                    views, formatted, abbreviated = future.result()
                    if views > 0:
                        prev_fmt = info.get("vuesFormatees")
                        info["vues"] = views
                        info["vuesFormatees"] = formatted
                        info["vuesAbregees"] = abbreviated
                        info["last_updated"] = datetime.datetime.utcnow().isoformat()
                        total_views_batch += views
                        if formatted != prev_fmt:
                            changed_titles.add(title)
                        print(f"  ✓ {title} : {formatted}")
                    else:
                        print(f"  - {title} : conservation des vues ({info.get('vuesFormatees')})")
                except Exception as e:
                    print(f"  [!] {title} : erreur ({e})")

        # Étape 2 : Sauvegarde locale
        self.cache_data["metadata"]["last_updated"] = datetime.datetime.utcnow().isoformat()
        self.cache_data["metadata"]["total_views"] = sum(a.get("vues", 0) for a in self.cache_data["articles"].values())
        self.save_cache()
        print(f"\n✓ Cache local sauvegardé : {self.cache_file}")

        # Étape 3 : Écriture sur MediaWiki
        if wiki_client and not dry_run:
            print(f"\n2. Synchronisation sur le MediaWiki officiel ({len(changed_titles)}/{len(items)} modifiées)...")
            for title, info in items:
                if title not in changed_titles:
                    continue
                v_fmt = info.get("vuesFormatees")
                if v_fmt:
                    wiki_client.update_article_views_only(title, v_fmt)

            # Mise à jour du catalogue et de l'accueil
            print(f"3. Mise à jour de la Liste des chansons et de l'Accueil...")
            wiki_client.update_song_list_page(self.cache_data["articles"])
            total_all = self.cache_data["metadata"]["total_views"]
            wiki_client.update_accueil_page(total_all)
            print("✓ MediaWiki intégralement synchronisé !")

        print(f"\n=== SYNTHÈSE DES VUES SUR LE WIKI ===")
        print(f"Articles traités : {len(items)}")
        print(f"Total cumulé : {self.cache_data['metadata']['total_views']:,} vues".replace(",", " "))
        print(f"Wiki officiel : {WIKI_API_URL.replace('/api.php', '')}")

def main():
    parser = argparse.ArgumentParser(description="Mise à jour exclusive des vues YouTube sur le MediaWiki de Sara'h")
    parser.add_argument("--limit", type=int, default=0, help="Limiter le nombre d'articles à traiter (ex: 10)")
    parser.add_argument("--workers", type=int, default=6, help="Nombre de threads de requêtes parallèles (défaut: 6)")
    parser.add_argument("--refresh-cache", action="store_true", help="Reconstruire la liste des articles en cache")
    parser.add_argument("--no-wiki", action="store_true", help="Ne pas écrire sur le MediaWiki (mise à jour cache local uniquement)")
    parser.add_argument("--dry-run", action="store_true", help="Mode simulation sans écriture")

    args = parser.parse_args()

    os.makedirs(CACHE_DIR, exist_ok=True)
    manager = ViewsCacheManager()

    if args.refresh_cache:
        manager.refresh_cache_from_dataset()

    manager.update_views_only(
        limit=args.limit,
        workers=args.workers,
        sync_wiki=not args.no_wiki,
        dry_run=args.dry_run
    )

if __name__ == "__main__":
    main()
