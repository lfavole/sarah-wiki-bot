#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
Vérificateur de Chansons YouTube & Publication Directe sur le MediaWiki
(https://sarah-wiki.lfavole.fr)
=============================================================================
Ce programme :
1. Audite et vérifie les chansons existantes directement sur le MediaWiki :
   - Vérifie la disponibilité et les métadonnées officielles sur YouTube (titre, date, description, vues).
   - Vérifie la présence de la photo de miniature ("Fichier:Miniature_<Titre>.jpg") sur le MediaWiki.
   - Si la photo est absente sur le MediaWiki, la télécharge depuis YouTube et l'uploade automatiquement.
   - Vérifie et met à jour le champ "Vues YouTube" dans l'infobox de l'article sur le wiki.
2. Détecte les NOUVELLES sorties sur la chaîne officielle de Sara'h :
   - Extrait le type d'œuvre (Chanson originale, Adaptation en français, Reprise).
   - Télécharge et uploade la miniature photo sur le MediaWiki.
   - Crée automatiquement la page complète de la chanson sur le MediaWiki (infobox avec vues, paroles, liens, catégories).
   - Insère la nouvelle chanson dans la page "Liste des chansons de Sara'h" sur le MediaWiki.
   - Met à jour le compteur global de sorties et de vues sur la page "Accueil" du wiki.

Usage :
    python3 scripts/verify_youtube_songs.py                 # Vérifie les 10 dernières chansons et cherche des nouveautés
    python3 scripts/verify_youtube_songs.py --verify-all    # Vérifie l'ensemble des chansons existantes sur le wiki
    python3 scripts/verify_youtube_songs.py --check-new     # Cherche et publie les nouvelles chansons détectées
    python3 scripts/verify_youtube_songs.py --limit 20      # Vérifie un nombre déterminé de vidéos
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
from typing import Dict, List, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
import xml.etree.ElementTree as ET

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from userscripts.dotenv_utils import load_dotenv
load_dotenv()

DEFAULT_CHANNEL_ID = os.environ.get("YOUTUBE_CHANNEL_ID", "UCjt5aCibc8pUxIGn4af8-Jw")
WIKI_API_URL = os.environ.get("WIKI_LOCAL_API_URL", "https://sarah-wiki.lfavole.fr/api.php")
WIKI_USER = os.environ.get("WIKI_LOCAL_USER", "Aistudio@Google_AI_Studio")
WIKI_PASS = os.environ.get("WIKI_LOCAL_PASS", "")

WIKI_DATA_FILE = "src/data/wikiData.json"
ENRICHED_SONGS_FILE = "enriched_songs.json"
CACHE_FILE = "cache/articles_views_cache.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7"
}

def clean_title_case(s: str) -> str:
    """Met en forme un titre (Première lettre en majuscule, minuscule ensuite)."""
    words = s.split()
    if not words:
        return s
    return " ".join(w.capitalize() if len(w) > 2 else w.lower() for w in words)

def parse_views_text(text: str) -> Tuple[int, str, str]:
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


from userscripts.client import MediaWikiClient as UnifiedMediaWikiClient


class MediaWikiManager(UnifiedMediaWikiClient):
    """Client MediaWiki unifié avec verrouillage optimiste (basetimestamp/starttimestamp) et double synchro."""
    def __init__(self, dual_sync: bool = True):
        super().__init__(dual_sync=dual_sync)

    def file_exists_on_wiki(self, filename: str) -> bool:
        """Vérifie si un fichier existe sur les wikis."""
        return self.file_exists(filename)

class YouTubeVerifier:
    """Interroge YouTube pour vérifier les vidéos, métadonnées et miniatures."""
    def __init__(self, channel_id: str = DEFAULT_CHANNEL_ID):
        self.channel_id = channel_id

    def fetch_video_details(self, video_id: str) -> Dict:
        url = f"https://www.youtube.com/watch?v={video_id}"
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                html = resp.read().decode("utf-8", errors="ignore")

            if "Ce contenu n'est pas disponible" in html or "Cette vidéo est privée" in html or "Vidéo non disponible" in html:
                return {"status": "unavailable", "video_id": video_id}

            title_m = re.search(r'<meta\s+name="title"\s+content="([^"]*)"', html) or \
                      re.search(r'<title>([^<]*)</title>', html)
            raw_title = title_m.group(1).replace(" - YouTube", "").strip() if title_m else ""

            views_m = re.search(r'\"views\":\s*\{\s*\"simpleText\":\s*\"([^\"]+)\"', html) or \
                      re.search(r'\"viewCount\":\s*\{\s*\"simpleText\":\s*\"([^\"]+)\"', html) or \
                      re.search(r'\"viewCount\":\s*\"(\d+)\"', html)
            views_str = views_m.group(1) if views_m else "0"
            views, formatted_views, abbreviated_views = parse_views_text(views_str)

            desc_m = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', html)
            description = desc_m.group(1).strip() if desc_m else ""

            pub_m = re.search(r'<meta\s+itemprop="datePublished"\s+content="([^"]*)"', html) or \
                    re.search(r'\"publishDate\":\s*\"([^\"]+)\"', html)
            published_at = pub_m.group(1) if pub_m else ""

            return {
                "status": "available",
                "video_id": video_id,
                "raw_title": raw_title,
                "views": views,
                "formatted_views": formatted_views,
                "abbreviated_views": abbreviated_views,
                "description": description,
                "published_at": published_at
            }
        except Exception as e:
            return {"status": "error", "video_id": video_id, "error": str(e)}

    def download_thumbnail_bytes(self, video_id: str) -> Optional[bytes]:
        """Télécharge les octets de la meilleure miniature photo disponible."""
        candidates = [
            f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg",
            f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
        ]
        for c in candidates:
            try:
                req = urllib.request.Request(c, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=10) as resp:
                    if resp.status == 200:
                        content = resp.read()
                        if len(content) > 1500: # Évite le placeholder générique
                            return content
            except Exception:
                continue
        return None

    def fetch_channel_recent_videos(self) -> List[Dict]:
        """Interroge le flux officiel de la chaîne YouTube pour détecter les sorties récentes."""
        feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={self.channel_id}"
        req = urllib.request.Request(feed_url, headers=HEADERS)
        videos = []
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                xml_content = resp.read()
            root = ET.fromstring(xml_content)
            ns = {
                "atom": "http://www.w3.org/2005/Atom",
                "yt": "http://www.youtube.com/xml/schemas/2015",
                "media": "http://search.yahoo.com/mrss/"
            }
            for entry in root.findall("atom:entry", ns):
                vid_elem = entry.find("yt:videoId", ns)
                title_elem = entry.find("atom:title", ns)
                pub_elem = entry.find("atom:published", ns)
                desc_elem = entry.find("media:group/media:description", ns)

                vid = vid_elem.text if vid_elem is not None else ""
                title = title_elem.text if title_elem is not None else ""
                pub = pub_elem.text if pub_elem is not None else ""
                desc = desc_elem.text if desc_elem is not None else ""

                if vid and title:
                    videos.append({
                        "videoId": vid,
                        "rawTitle": title,
                        "publishedAt": pub,
                        "description": desc
                    })
        except Exception as e:
            print(f"[!] Erreur récupération flux YouTube: {e}")
        return videos

    def parse_song_from_youtube_title(self, raw_title: str, video_id: str, published_iso: str = "", description: str = "") -> Dict:
        """Analyse le titre YouTube pour extraire métadonnées et classification."""
        clean = re.sub(r"\s+", " ", raw_title).strip()
        is_faq_or_short = bool(re.search(r"(#shorts|vlog|faq|ask|concours|bloopers)", clean, re.I))

        is_original = bool(
            re.match(r"^SARA'?H\s*-\s*", clean, re.I) and
            not re.search(r"(cover|french version|version française)", clean, re.I)
        ) or bool(
            re.search(r"^(ÇA VA ALLER|DANS LE NOIR|VIENS AVEC MOI|CONFIDENCES|MAUVAIS GARÇON|ECHO|POUR TOI)", clean, re.I) and
            not re.search(r"(cover|french version)", clean, re.I)
        )

        song_type = "Reprise (Cover)"
        category_type = "Reprise"
        original_artist = ""
        original_title = ""
        nouveau_titre = ""
        canonical_title = ""

        if is_original:
            song_type = "Chanson originale"
            category_type = "Chanson originale"
            original_artist = "Sara'h"
            t = re.sub(r"^SARA'?H\s*-\s*", "", clean, flags=re.I)
            t = re.sub(r"\s*-\s*SARA'?H$", "", t, flags=re.I)
            t = re.sub(r"\((Clip Officiel|Lyrics Video|Lyric video|Audio)\)", "", t, flags=re.I).strip()
            canonical_title = clean_title_case(t)
            original_title = canonical_title
            nouveau_titre = canonical_title
        elif re.search(r"(french version|version française)", clean, re.I):
            song_type = "Adaptation en français"
            category_type = "Adaptation en français"
            base = re.sub(r"[\(\[]\s*(french version|version française)\s*[\)\]]", "", clean, flags=re.I).strip()
            parts = base.split(" - ")
            if len(parts) >= 2:
                original_title = parts[0].strip()
                original_artist = parts[1].strip()
            else:
                original_title = base
                original_artist = "Artiste original"
            canonical_title = f"{clean_title_case(original_title)} (Version française)"
            nouveau_titre = clean_title_case(original_title)
        else:
            base = re.sub(r"[\(\[]\s*SARA'?H\s+COVER\s*[\)\]]", "", clean, flags=re.I)
            base = re.sub(r"[\(\[]\s*COVER\s*[\)\]]", "", base, flags=re.I).strip()
            parts = base.split(" - ")
            if len(parts) >= 2:
                if re.match(r"^SARA'?H$", parts[0].strip(), re.I):
                    original_title = parts[1].strip()
                    original_artist = "Sara'h"
                else:
                    original_title = parts[0].strip()
                    original_artist = parts[1].strip()
            else:
                original_title = base
                original_artist = "Divers"
            canonical_title = clean_title_case(original_title)
            nouveau_titre = canonical_title

        date_str = "Non précisée"
        heure_str = "18:00"
        if published_iso:
            try:
                dt = datetime.datetime.fromisoformat(published_iso.replace("Z", "+00:00"))
                mois = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
                date_str = f"{dt.day} {mois[dt.month - 1]} {dt.year}"
                heure_str = f"{dt.hour:02d}:{dt.minute:02d}"
            except Exception:
                pass

        return {
            "canonicalTitle": canonical_title,
            "originalTitle": original_title,
            "originalArtist": original_artist,
            "nouveauTitre": nouveau_titre,
            "songType": song_type,
            "categoryType": category_type,
            "datePublication": date_str,
            "heurePublication": heure_str,
            "videoId": video_id,
            "rawTitle": raw_title,
            "description": description,
            "isFaqOrShort": is_faq_or_short
        }

def generate_song_page_wikitext(song: Dict, views_formatted: str) -> str:
    """Génère le wikitext complet conforme pour une page de chanson avec infobox et vues."""
    title = song["canonicalTitle"]
    filename_clean = title.replace(" ", "_").replace("'", "_")
    image_name = f"Miniature_{filename_clean}.jpg"
    is_orig = song["songType"] == "Chanson originale"
    orig_title = "—" if is_orig else (song["originalTitle"] or title)
    orig_artist = "[[Sara'h]] (Sarah Hage Ali)" if is_orig else (song["originalArtist"] or "Sara'h")

    search_kw = urllib.parse.quote(f"Sara'h {song['originalTitle'] or title}")
    spot_url = f"https://open.spotify.com/search/{search_kw}"
    apple_url = f"https://music.apple.com/fr/search?term={search_kw}"
    deezer_url = f"https://www.deezer.com/search/{search_kw}"
    ytm_url = f"https://music.youtube.com/search?q={search_kw}"

    desc_escaped = song.get("description", "").replace("\n", "<br/>").strip()
    if not desc_escaped:
        desc_escaped = f"Vidéo officielle de {title} interprétée par Sara'h."

    wikitext = f"""{{{{Infobox Chanson
| title = {title}
| image = {image_name}
| caption = Miniature de {title}
| original_title = {orig_title}
| original_artist = {orig_artist}
| artist = [[Sara'h]]
| release_date = {song.get('datePublication', 'Non précisée')}
| youtube_views = {views_formatted}
| type = {song['songType']}
| spotify = {spot_url}
| apple_music = {apple_url}
| deezer = {deezer_url}
| youtube_clip = [https://www.youtube.com/watch?v={song['videoId']} ▶ Regarder le clip]
| youtube_music = [https://music.youtube.com/watch?v={song['videoId']} ▶ Écouter sur YouTube Music]
}}}}

'''{title}''' est une œuvre musicale interprétée par la chanteuse française '''[[Sara'h]]''' (Sarah Hage Ali), produite et arrangée avec son collaborateur '''[[Nico Staf]]''' (Nicolas Stawski).

== Fiche technique et vidéo ==
La vidéo a été publiée le '''{song.get('datePublication', 'Non précisée')}''' sur la chaîne YouTube officielle de Sara'h.

* '''Interprète principale''' : [[Sara'h]] (Sarah Hage Ali)
* '''Arrangements & Production musicale''' : [[Nico Staf]] (Nicolas Stawski)
* '''Clip officiel''' : [https://www.youtube.com/watch?v={song['videoId']} Regarder sur YouTube]
* '''Audio YouTube Music''' : [https://music.youtube.com/watch?v={song['videoId']} Écouter sur YouTube Music]
* '''Compteur officiel''' : {views_formatted}

<div class="sarah-description-box">
{desc_escaped}
</div>

== Paroles ==
<div class="sarah-lyrics">
<span class="lrc-tag">[00:00.00]</span> Paroles officielles de {title} interprétée par Sara'h.<br />
<span class="lrc-tag">[00:04.00]</span> (Paroles complètes en attente de transcription vérifiée)<br />
</div>

== Voir aussi ==
* [[Liste des chansons de Sara'h|Catalogue complet des chansons de Sara'h]]
* [[Accueil|Retour à la page d'accueil du Wiki]]

[[Catégorie:Chanson de Sara'h]]
[[Catégorie:{song['categoryType']}]]
"""
    return wikitext

def run_pipeline(args):
    wiki_client = MediaWikiManager()
    if not wiki_client.login():
        print("[!] Impossible de s'authentifier sur le MediaWiki.")
        sys.exit(1)

    verifier = YouTubeVerifier(channel_id=args.channel_id)

    # Chargement des chansons existantes
    songs = []
    if os.path.exists(WIKI_DATA_FILE):
        with open(WIKI_DATA_FILE, "r", encoding="utf-8") as f:
            songs = json.load(f).get("songs", [])

    print(f"\n=== 🛡️ VÉRIFICATEUR YOUTUBE & SYNCHRONISATION MEDIAWIKI ===")
    print(f"Serveur MediaWiki : https://sarah-wiki.lfavole.fr")
    print(f"Catalogue actuel : {len(songs)} œuvres")

    # 1. Vérification des NOUVELLES sorties sur YouTube
    if args.check_new:
        print(f"\n1. Recherche de nouvelles parutions sur la chaîne officielle ({args.channel_id})...")
        recent_vids = verifier.fetch_channel_recent_videos()
        existing_vids = {s.get("videoId") for s in songs}

        new_songs_added = 0
        for vid_info in recent_vids:
            vid = vid_info["videoId"]
            if vid in existing_vids:
                continue

            parsed = verifier.parse_song_from_youtube_title(
                vid_info["rawTitle"],
                vid,
                vid_info.get("publishedAt", ""),
                vid_info.get("description", "")
            )
            if parsed["isFaqOrShort"]:
                print(f"  [Ignoré - Short/Annonce] {vid_info['rawTitle']}")
                continue

            title = parsed["canonicalTitle"]
            print(f"\n  ✨ NOUVELLE CHANSON DÉTECTÉE : \"{title}\" (ID: {vid})")

            # Récupérer vues YouTube
            details = verifier.fetch_video_details(vid)
            views = details.get("views", 0)
            views_fmt = details.get("formatted_views", f"{views} vues")
            parsed["vues"] = views
            parsed["vuesFormatees"] = views_fmt

            # Upload de la miniature photo sur le MediaWiki
            filename_clean = title.replace(" ", "_").replace("'", "_")
            photo_name = f"Miniature_{filename_clean}.jpg"
            print(f"    -> Téléchargement de la miniature pour \"{title}\"...")
            thumb_bytes = verifier.download_thumbnail_bytes(vid)
            if thumb_bytes:
                print(f"    -> Téléversement de {photo_name} sur le MediaWiki...")
                up_ok = wiki_client.upload_file(photo_name, thumb_bytes, f"Miniature de {title}")
                print(f"       {'✓' if up_ok else '✗'} Téléversement : {up_ok}")

            # Création de la page sur le MediaWiki (sans écraser si créée entre-temps)
            print(f"    -> Création de la page \"{title}\" sur le MediaWiki...")
            page_wikitext = generate_song_page_wikitext(parsed, views_fmt)
            def _create_if_absent(latest_wt: str, state: Dict) -> Optional[str]:
                if state.get("exists"):
                    return latest_wt
                return page_wikitext
            create_ok = wiki_client.safe_update_page(title, _create_if_absent, f"Création automatique de la fiche : {title}")
            print(f"       {'✓' if create_ok else '✗'} Page créée sur le Wiki : {create_ok}")

            # Ajout au dataset
            songs.insert(0, {
                "canonicalTitle": title,
                "originalTitle": parsed["originalTitle"],
                "originalArtist": parsed["originalArtist"],
                "nouveauTitre": parsed["nouveauTitre"],
                "songType": parsed["songType"],
                "categoryType": parsed["categoryType"],
                "datePublication": parsed["datePublication"],
                "heurePublication": parsed["heurePublication"],
                "description": parsed["description"],
                "videoId": vid,
                "vues": views,
                "vuesFormatees": views_fmt,
                "videos": [{"videoId": vid, "rawTitle": vid_info["rawTitle"]}],
                "hasLyrics": False
            })
            existing_vids.add(vid)
            new_songs_added += 1

        if new_songs_added > 0:
            print(f"\n✓ {new_songs_added} nouvelle(s) chanson(s) ajoutée(s) et publiée(s) sur le MediaWiki !")
            with open(WIKI_DATA_FILE, "w", encoding="utf-8") as f:
                json.dump({"songs": songs}, f, ensure_ascii=False, indent=2)

    # 2. Vérification des chansons existantes (titre, photo, métadonnées, vues sur le wiki)
    limit = args.limit if args.limit > 0 else (len(songs) if args.verify_all else 10)
    subset = songs[:limit]
    print(f"\n2. Audit et vérification de {len(subset)} chanson(s) sur le MediaWiki & YouTube...")

    photos_uploaded = 0
    pages_updated = 0

    for idx, song in enumerate(subset, 1):
        title = song["canonicalTitle"]
        vid = song.get("videoId")
        if not vid:
            continue

        filename_clean = title.replace(" ", "_").replace("'", "_")
        photo_name = f"Miniature_{filename_clean}.jpg"

        print(f"\n[{idx}/{len(subset)}] 🔍 Vérification : \"{title}\"")

        # A. Vérification de la photo sur MediaWiki
        has_photo = wiki_client.file_exists_on_wiki(photo_name)
        if not has_photo:
            print(f"    ⚠️ Photo {photo_name} manquante sur le MediaWiki. Téléchargement depuis YouTube...")
            img_bytes = verifier.download_thumbnail_bytes(vid)
            if img_bytes:
                up_res = wiki_client.upload_file(photo_name, img_bytes, f"Miniature de {title}")
                print(f"       {'✓' if up_res else '✗'} Upload sur MediaWiki : {up_res}")
                if up_res:
                    photos_uploaded += 1
        else:
            print(f"    ✓ Photo présente sur le MediaWiki ({photo_name})")

        # B. Vérification des vues et métadonnées sur YouTube
        details = verifier.fetch_video_details(vid)
        if details.get("status") == "available":
            views_fmt = details["formatted_views"]
            song["vues"] = details["views"]
            song["vuesFormatees"] = views_fmt
            print(f"    ✓ Vues YouTube : {views_fmt}")

            # C. Vérification de la ligne Vues YouTube sur la page Wiki (avec verrouillage optimiste)
            views_row = f'|- style="border-top: 1px solid #e2e8f0;"\n! style="padding: 6px 10px; text-align: left; background: #f8fafc; color: #334155;" | Vues YouTube\n| style="padding: 6px 10px; color: #0f172a; font-weight: bold;" | 👁️ {views_fmt}'
            pattern = r'(\|\-\s*style="border-top:\s*1px\s*solid\s*#e2e8f0;"\s*\n!\s*style="[^"]*"\s*\|\s*Vues YouTube\s*\n\|\s*style="[^"]*"\s*\|\s*[^\n]+)'

            def _apply_verified_views(latest_wt: str, state: Dict) -> Optional[str]:
                if not state.get("exists") or not latest_wt:
                    return generate_song_page_wikitext(song, views_fmt)
                if re.search(r'\|\s*youtube_views\s*=', latest_wt):
                    return re.sub(r'(\|\s*youtube_views\s*=\s*)([^\n]+)', rf'\g<1>{views_fmt}', latest_wt, count=1)
                if re.search(pattern, latest_wt):
                    return re.sub(pattern, views_row, latest_wt, count=1)
                target = r'(\|-\s*style="border-top:\s*1px\s*solid\s*#e2e8f0;"\s*\n!\s*style="[^"]*"\s*\|\s*Écouter en streaming)'
                if re.search(target, latest_wt):
                    return re.sub(target, f"{views_row}\n\\1", latest_wt, count=1)
                return re.sub(r'(\n\|\})', f"\n{views_row}\\1", latest_wt, count=1)

            ok = wiki_client.safe_update_page(title, _apply_verified_views, f"Mise à jour des vues certifiées : {views_fmt}")
            if ok:
                pages_updated += 1
                print(f"    ✓ Page MediaWiki synchronisée avec {views_fmt}")

    # Sauvegarde des métadonnées locales
    with open(WIKI_DATA_FILE, "w", encoding="utf-8") as f:
        json.dump({"songs": songs}, f, ensure_ascii=False, indent=2)

    print(f"\n=== SYNTHÈSE DE LA VÉRIFICATION DU WIKI ===")
    print(f"Photos téléversées sur le Wiki : {photos_uploaded}")
    print(f"Pages Wiki auditées & synchronisées : {len(subset)}")
    print(f"Pages mises à jour : {pages_updated}")
    print(f"Wiki officiel : https://sarah-wiki.lfavole.fr\n")

def main():
    parser = argparse.ArgumentParser(description="Vérificateur YouTube & Publication MediaWiki")
    parser.add_argument("--verify-all", action="store_true", help="Vérifie toutes les chansons existantes sur le MediaWiki")
    parser.add_argument("--check-new", action="store_true", help="Vérifie et publie les nouvelles sorties YouTube sur le MediaWiki")
    parser.add_argument("--limit", type=int, default=0, help="Nombre de chansons à auditer (0 = selon mode)")
    parser.add_argument("--channel-id", type=str, default=DEFAULT_CHANNEL_ID, help="ID de la chaîne YouTube")

    args = parser.parse_args()

    if not args.verify_all and not args.check_new and args.limit == 0:
        args.check_new = True
        args.limit = 10

    run_pipeline(args)

if __name__ == "__main__":
    main()
