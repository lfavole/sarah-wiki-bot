#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
update_song_links.py - Sépare et normalise les champs Infobox des 300 chansons :
- youtube_clip  : Clip officiel YouTube (si vidéo officielle active existante)
- youtube_music : Musique seule sur YouTube Music (toujours renseigné, priorité aux pistes Topic SARA'H)
- reupload_link : Reupload YouTube et/ou Archive Wayback Machine pour les titres supprimés
- Normalise les anciens paramètres français (titre, lien_youtube, date_sortie, etc.).
"""

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

from client import MediaWikiClient

# Pistes audio officielles YouTube Music (Sara'h - Topic) vérifiées
VERIFIED_TOPIC_AUDIO: Dict[str, str] = {
    "APT. (French Version)": "ypzMj9C_XsM",
    "Aller plus haut": "_lhvWj4ZVdU",
    "Avec elle (avec lui)": "6bta6L5QDGI",
    "Aïcha": "IHrFDyTiddU",
    "Bandido": "hIcDOeAVwVc",
    "Briller": "KefQdpQLC5U",
    "C'est écrit": "N5tHAjbuwQk",
    "Ce rêve bleu (Aladdin)": "MANEFDzeEds",
    "Ce soir": "6Kbzbf-dWXI",
    "Changer": "-0A2nw9BDbI",
    "Chaque pas": "dVXLyJ80FOc",
    "Confidences": "quZVWzUTIDY",
    "Dance the Night (French Version)": "Zb3V48689GM",
    "Dans la vie": "fNouzntvOwU",
    "Dans le noir": "DUoaPNYzRSU",
    "Dernière danse (Kyo Cover)": "55i_ekDgfUE",
    "Donne-moi le temps": "A0ZUXtWJn-V0",
    "Désenchantée": "5-jGrLJLv1Y",
    "Echo": "K8fYZ5HOOws",
    "Echo (Version acoustique)": "qqmArlANKhA",
    "Hijo de la Luna (French Version)": "3S0ju2D9d6g",
    "Je l'aime à mourir": "rT8svSeh5EQ",
    "Je me souviens de tout (feat. Annalisa)": "TBuWOcngXTs",
    "Je serai là": "UXk6eAiKVXuw",
    "Je t'aimais, je t'aime, je t'aimerai": "ZkpDepCTVkc",
    "Je t'aime": "b46n4i2OlbA",
    "L'Air du vent (Pocahontas)": "j_8f2PCee6w",
    "L'Amour brille sous les étoiles (Le Roi Lion)": "_C1VsXPUPeY",
    "L'amour existe encore": "gOqPw5TSJac",
    "Le Paradis blanc": "fY6Hg5CXN88",
    "Le bleu lumière (Vaiana)": "2xzr2Ye21Fk",
    "Le son de nos voix": "Az_6tvOqWcI",
    "Les mots bleus": "z8koF-LThFg",
    "Libérée, délivrée (La Reine des Neiges)": "Sfjcu8uGT_k",
    "Loin de toi": "wkZNPtUCt0o",
    "Loin du froid de décembre (Anastasia)": "a5DVnDpbF_0",
    "M'en aller": "h6b94gAdqeBg",
    "Mistral Gagnant": "FHY-lo8k90RI",
    "Mon cœur s'emballe": "kC777wAB42E",
    "Ne m'oublie pas (Coco)": "YMPNYS5WPUE",
    "On ne change pas": "4LzkXgxrA_w",
    "On pourrait": "-Mk9jRCq1U0",
    "On va s'aimer": "1ncoNK2mY9M",
    "Parce qu'on vient de loin": "MR6aUrSArBQ",
    "Partir là-bas (La Petite Sirène)": "Apg38QT2BFk",
    "Pour oublier": "LhQnFe-4n0o",
    "Pour que tu m'aimes encore": "ZbjT_PD3B2g",
    "Puisque tu pars": "K-Jr_mKGsAY",
    "Reine": "REg_YVfu8HM",
    "SOS d'un terrien en détresse": "ndes_AjDMUA",
    "Sans toi": "QW2RgVrlHhj4",
    "Si No Estás (French Version)": "3j1t9YJnOwUA",
    "Sous le ciel de Noël": "A8dw4P2Ijso",
    "This Is Me (Je suis moi) (French Version)": "eVltI05f04g",
    "Tout ça pour ça": "T05ycWBQOLw",
    "Trop de temps": "ZAUXaZEzissI",
    "Tu parles": "vIdwpGk--wI",
    "Un monde à nous": "ys8GYn834qdY",
    "Viens avec moi": "E9qilvVMMJk",
    "Ça va aller": "uIW70tizsGM",
}

# Clips officiels connus quand le champ YouTube manquait ou était archivé
OFFICIAL_CLIP_OVERRIDES: Dict[str, str] = {
    "Ce soir": "LyjbiAfXToA",
    "Libérée, délivrée (La Reine des Neiges)": "3aXBl8Puy10",
}

# Titres audio uniquement (pas de clip vidéo séparé à mettre en youtube_clip)
AUDIO_ONLY_TITLES = {
    "Bandido",
    "Le bleu lumière (Vaiana)",
    "Partir là-bas (La Petite Sirène)",
    "Ne m'oublie pas (Coco)",
}

# Reuploads YouTube vérifiés pour les chansons supprimées (ère Princess Sarah)
VERIFIED_REUPLOADS: Dict[str, str] = {
    "Alors on danse (Stromae Cover)": "T40lWnVGMGc",
    "C'est mieux comme ça": "1URtWv4DD2w",
    "Celui (Réponse à Colonel Reyel)": "bZmtI4MhYhQ",
    "Comme une évidence": "Xfsxlxq5fKI",
    "Danser avec toi": "tDXJ320czFE",
    "Danza Kuduro (French Version)": "xTVLDLAbpzg",
    "Droit devant": "h4s696iVJNM",
    "Feminine Riddim (Version française 2010)": "2O3U7-0zgt4",
    "Formidable (Stromae Cover)": "uP6Z9MWH-tg",
    "Je me bats": "Fu-5nL29dJ0",
    "Je me bats (Summer Time Riddim)": "Fu-5nL29dJ0",
    "Je tombe": "928mXiO7gOc",
    "Je veux te garder (Premium Riddim)": "RvXFzY8sxQU",
    "Juste un rêve": "Wrkibn15gII",
    "Juste une photo de moi (Réponse à M. Pokora)": "VgZcTMdXckE",
    "Juste une photo de moi (Version originale 2011)": "VgZcTMdXckE",
    "Libère-moi": "n2A1jRKceSM",
    "Mes envies": "EnfTRJIdrwg",
    "Pleure": "XHVldyczNZg",
    "Pour toi": "1oRWPQn6HNY",
    "Pour toi (Démo)": "1oRWPQn6HNY",
    "Pour toi (Unplugged)": "1oRWPQn6HNY",
    "Quelqu'un comme toi": "GO0TK-kp2fw",
    "Réponds-moi": "FmFNtVJYS3k",
    "T'aimerais trop (Réponse à Keen'V)": "EZr2gaNvSN8",
    "Tant qu'on le pourra": "SV9uH0DOB5c",
    "Tant qu'on le pourra (Version acoustique)": "SV9uH0DOB5c",
    "Vu du ciel": "twNaxjSi6cs",
}

FR_TO_EN_PARAM = {
    "titre": "title",
    "pochette": "cover",
    "legende_pochette": "cover_caption",
    "legende": "image_caption",
    "titre_original": "original_title",
    "artiste_original": "original_artist",
    "interprete": "artist",
    "date_sortie": "release_date",
    "date_publication": "release_date",
    "heure_sortie": "release_time",
    "genre": "type",
    "vues_youtube": "youtube_views",
    "vues": "youtube_views",
    "video_paroles": "lyrics_video",
    "description_youtube": "youtube_description",
    "clip_officiel": "youtube_clip",
    "statut_youtube": "youtube_status",
    "musique_youtube": "youtube_music",
    "lien_reupload": "reupload_link",
    "archive_link": "reupload_link",
}

ORDERED_KEYS = [
    "title",
    "cover",
    "cover_caption",
    "image",
    "image_caption",
    "original_title",
    "original_artist",
    "artist",
    "release_date",
    "release_weekday",
    "release_day",
    "release_month",
    "release_year",
    "release_time",
    "release_start_date",
    "release_start_time",
    "release_end_date",
    "release_end_time",
    "type",
    "album",
    "adaptation",
    "youtube_views",
    "youtube_clip",
    "youtube_status",
    "youtube_unlisted",
    "youtube_music",
    "reupload_link",
    "lyrics_video",
    "spotify",
    "apple_music",
    "deezer",
    "youtube_description",
    "intro",
    "auto_intro",
    "afficher_intro",
    "no_intro",
    "hide_intro",
]


def find_infobox_span(wt: str) -> Optional[Tuple[int, int]]:
    m = re.search(r"\{\{\s*Infobox\s+(?:Chanson|Song)\b", wt, re.IGNORECASE)
    if not m:
        return None
    start = m.start()
    depth = 0
    i = start
    n = len(wt)
    while i < n - 1:
        two = wt[i : i + 2]
        if two == "{{":
            depth += 1
            i += 2
            continue
        if two == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return start, i
            continue
        i += 1
    return None


def parse_infobox_params(infobox_text: str) -> Tuple[List[Tuple[str, str]], bool]:
    """Parse les paires clé=valeur d'une Infobox en tenant compte des {{...}}, [[...]], [...] imbriqués."""
    inner = infobox_text[2:-2]
    # Retirer le nom du modèle jusqu'au premier | de premier niveau
    brace = 0
    bracket = 0
    sq = 0
    pos = 0
    for i, ch in enumerate(inner):
        if inner[i : i + 2] == "{{":
            brace += 1
        elif inner[i : i + 2] == "}}":
            brace = max(0, brace - 1)
        elif inner[i : i + 2] == "[[":
            sq += 1
        elif inner[i : i + 2] == "]]":
            sq = max(0, sq - 1)
        elif ch == "[" and inner[i : i + 2] != "[[":
            bracket += 1
        elif ch == "]" and inner[i : i + 2] != "]]":
            bracket = max(0, bracket - 1)
        elif ch == "|" and brace == 0 and sq == 0 and bracket == 0:
            pos = i + 1
            break
    else:
        return [], False

    body = inner[pos:]
    parts = []
    cur = []
    brace = 0
    sq = 0
    bracket = 0
    i = 0
    while i < len(body):
        if body[i : i + 2] == "{{":
            brace += 1
            cur.append("{{")
            i += 2
            continue
        if body[i : i + 2] == "}}":
            brace = max(0, brace - 1)
            cur.append("}}")
            i += 2
            continue
        if body[i : i + 2] == "[[":
            sq += 1
            cur.append("[[")
            i += 2
            continue
        if body[i : i + 2] == "]]":
            sq = max(0, sq - 1)
            cur.append("]]")
            i += 2
            continue
        ch = body[i]
        if ch == "[":
            bracket += 1
        elif ch == "]":
            bracket = max(0, bracket - 1)
        elif ch == "|" and brace == 0 and sq == 0 and bracket == 0:
            parts.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    if cur:
        parts.append("".join(cur))

    params: List[Tuple[str, str]] = []
    for p in parts:
        if "=" not in p:
            continue
        k, v = p.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k:
            params.append((k, v))
    return params, True


def extract_yt_id(val: str) -> Optional[str]:
    if not val or "web.archive.org" in val:
        return None
    m = re.search(r"https?://(?:www\.|music\.)?(?:youtube\.com/watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})", val)
    return m.group(1) if m else None


def extract_wayback_url(val: str) -> Optional[str]:
    m = re.search(r"(https?://web\.archive\.org/[^\s\]\|]+)", val)
    return m.group(1) if m else None


def format_infobox(params_dict: Dict[str, str]) -> str:
    lines = ["{{Infobox Chanson"]
    emitted = set()
    for k in ORDERED_KEYS:
        if k in params_dict and params_dict[k] != "":
            lines.append(f"| {k} = {params_dict[k]}")
            emitted.add(k)
    for k, v in params_dict.items():
        if k not in emitted and v != "":
            lines.append(f"| {k} = {v}")
    lines.append("}}")
    return "\n".join(lines)


def transform_song_wikitext(title: str, wt: str) -> Optional[str]:
    span = find_infobox_span(wt)
    if not span:
        return None
    s, e = span
    raw_params, ok = parse_infobox_params(wt[s:e])
    if not ok:
        return None

    pdict: Dict[str, str] = {}
    for k, v in raw_params:
        nk = FR_TO_EN_PARAM.get(k, k)
        if nk in pdict and pdict[nk]:
            # Ne pas écraser un champ déjà rempli par un doublon vide
            if v:
                pdict[nk] = v
        else:
            pdict[nk] = v

    if "title" not in pdict or not pdict["title"]:
        pdict["title"] = title

    # Corriger coquille Ce soir (27 juil. 2019 -> juillet)
    if title == "Ce soir" and pdict.get("release_date") == "27 juil. 2019" and pdict.get("release_month") == "juin":
        pdict["release_month"] = "juillet"

    # Extraire les URL existantes (youtube_link / youtube_clip / youtube_music / reupload_link / lyrics_video)
    old_yt_link = pdict.pop("youtube_link", "")
    old_lien_yt = pdict.pop("lien_youtube", "")
    combined_yt_field = old_yt_link or old_lien_yt

    existing_clip_vid = extract_yt_id(pdict.get("youtube_clip", "")) or extract_yt_id(combined_yt_field)
    existing_lyrics_vid = extract_yt_id(pdict.get("lyrics_video", ""))
    wayback_url = (
        extract_wayback_url(pdict.get("reupload_link", ""))
        or extract_wayback_url(combined_yt_field)
    )

    # 1. Clip officiel (youtube_clip)
    official_vid = OFFICIAL_CLIP_OVERRIDES.get(title) or existing_clip_vid
    if title in AUDIO_ONLY_TITLES:
        official_vid = None

    if official_vid:
        pdict["youtube_clip"] = f"[https://www.youtube.com/watch?v={official_vid} ▶ Regarder le clip]"
    else:
        pdict.pop("youtube_clip", None)

    # 2. Reupload / Archive (reupload_link)
    reupload_vid = VERIFIED_REUPLOADS.get(title)
    reupload_parts = []
    if reupload_vid:
        reupload_parts.append(f"[https://www.youtube.com/watch?v={reupload_vid} ▶ Écouter le reupload YouTube]")
    if wayback_url:
        reupload_parts.append(f"[{wayback_url} 📼 Archive Wayback Machine]")
    if reupload_parts:
        pdict["reupload_link"] = " • ".join(reupload_parts)
    else:
        pdict.pop("reupload_link", None)

    # 3. YouTube Music (youtube_music — renseigné sauf vidéo non répertoriée sans piste Topic)
    is_unlisted = bool(
        (pdict.get("youtube_status") or "").strip()
        or (pdict.get("youtube_unlisted") or "").strip()
        or "vidéo non répertoriée" in wt.lower()
    )
    existing_ytm_vid = extract_yt_id(pdict.get("youtube_music", ""))
    topic_vid = VERIFIED_TOPIC_AUDIO.get(title)
    if topic_vid:
        pdict["youtube_music"] = f"[https://music.youtube.com/watch?v={topic_vid} ▶ Écouter sur YouTube Music]"
    elif is_unlisted:
        if not existing_ytm_vid:
            pdict.pop("youtube_music", None)
    elif official_vid:
        pdict["youtube_music"] = f"[https://music.youtube.com/watch?v={official_vid} ▶ Écouter sur YouTube Music]"
    elif existing_lyrics_vid:
        pdict["youtube_music"] = f"[https://music.youtube.com/watch?v={existing_lyrics_vid} ▶ Écouter sur YouTube Music]"
    elif reupload_vid:
        pdict["youtube_music"] = f"[https://music.youtube.com/watch?v={reupload_vid} ▶ Écouter sur YouTube Music (reupload)]"
    else:
        clean_q = re.sub(r"\s*\([^)]*\)", "", title).strip()
        q = urllib.parse.quote(f"Sara'h {clean_q}")
        pdict["youtube_music"] = f"[https://music.youtube.com/search?q={q} 🔍 Rechercher sur YouTube Music]"

    new_infobox = format_infobox(pdict)
    new_wt = wt[:s] + new_infobox + wt[e:]
    return new_wt if new_wt != wt else None


def main():
    dry_run = "--dry-run" in sys.argv
    client = MediaWikiClient(dual_sync=not dry_run)
    if not client.login():
        print("Échec de connexion.")
        sys.exit(1)

    # Lister toutes les pages du ns=0
    pages = []
    apcontinue = ""
    while True:
        params = urllib.parse.urlencode({
            "action": "query",
            "list": "allpages",
            "apnamespace": "0",
            "apfilterredir": "nonredirects",
            "aplimit": "500",
            "apcontinue": apcontinue,
            "format": "json",
        })
        req = urllib.request.Request(f"{client.local.api_url}?{params}", headers={"User-Agent": client.local.user_agent})
        with client.local.opener.open(req, timeout=20) as r:
            res = json.loads(r.read().decode("utf-8"))
        pages.extend([p["title"] for p in res.get("query", {}).get("allpages", [])])
        apcontinue = res.get("continue", {}).get("apcontinue", "")
        if not apcontinue:
            break

    updated = 0
    unchanged = 0
    failed = 0
    songs_checked = 0

    for i in range(0, len(pages), 50):
        batch = pages[i : i + 50]
        params = urllib.parse.urlencode({
            "action": "query",
            "prop": "revisions",
            "rvprop": "content|ids|timestamp|sha1",
            "titles": "|".join(batch),
            "format": "json",
        })
        req = urllib.request.Request(f"{client.local.api_url}?{params}", headers={"User-Agent": client.local.user_agent})
        with client.local.opener.open(req, timeout=20) as r:
            res = json.loads(r.read().decode("utf-8"))

        for pid, pdata in res.get("query", {}).get("pages", {}).items():
            title = pdata.get("title")
            revs = pdata.get("revisions", [])
            if not revs:
                continue
            wt = revs[0].get("*", "")
            if "{{Infobox Chanson" not in wt and "{{Infobox Song" not in wt:
                continue
            songs_checked += 1
            preview = transform_song_wikitext(title, wt)
            if preview is None:
                unchanged += 1
                continue

            if dry_run:
                updated += 1
                if updated <= 5:
                    print(f"[DRY-RUN] {title} -> OK")
                continue

            ok = client.safe_update_page(
                title,
                lambda cur, _st, t=title: transform_song_wikitext(t, cur),
                summary="Séparation clip officiel / YouTube Music / reupload & archive dans Infobox Chanson",
            )
            if ok:
                updated += 1
                if updated % 25 == 0:
                    print(f"Progression : {updated} chansons mises à jour...")
            else:
                failed += 1
                print(f"ÉCHEC sur {title}")

    print(f"Terminé : {songs_checked} chansons inspectées | {updated} mises à jour | {unchanged} inchangées | {failed} échecs.")


if __name__ == "__main__":
    main()
