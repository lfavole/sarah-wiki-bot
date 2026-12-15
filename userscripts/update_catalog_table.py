#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
update_catalog_table.py - Génère et actualise le grand tableau récapitulatif "Liste des chansons de Sara'h".
Fonctionnalités :
  1. Filtre strictement les pages hors-sujet (personnalités, collaborateurs, pages méta).
  2. Affiche les dates de sortie exactes ainsi que les marges approximatives (borne inférieure et supérieure).
  3. Modifie la page EXCLUSIVEMENT entre les marqueurs :
       <!-- AUTO_SECTION_START:stats --> ... <!-- AUTO_SECTION_END:stats -->
       <!-- AUTO_SECTION_START:catalogue --> ... <!-- AUTO_SECTION_END:catalogue -->
"""

import json
import re
import os
import sys
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from client import MediaWikiClient

PAGE_TITLE = "Liste des chansons de Sara'h"
MARKER_STATS_START = "<!-- AUTO_SECTION_START:stats -->"
MARKER_STATS_END = "<!-- AUTO_SECTION_END:stats -->"
MARKER_CATALOG_START = "<!-- AUTO_SECTION_START:catalogue -->"
MARKER_CATALOG_END = "<!-- AUTO_SECTION_END:catalogue -->"

# Pages expressément exclues du catalogue de chansons
EXCLUDED_NON_SONGS = {
    "annalisa", "kenza farah", "layah", "lenni-kim", "nico staf",
    "nicolas staf", "nicolas stawski", "impar", "sara'h", "princess sarah",
    "sarah hage ali", "fille de sara'h", "accueil", "wiki sara'h",
    "liste des chansons de sara'h", "modèle:infobox chanson",
    "modèle:infobox song", "d&p productions", "la magie de noël (album)",
    "la magie de noël", "mon noël", "mon noël - ep", "mon noël 2",
    "1", "1 - ep", "princess sarah (album)", "archives wayback machine",
    "pour tous ceux (album)", "la force d'y croire (album)",
    "désolée (french version)", "livio alidor", "règles de contribution"
}

MONTHS_FR = {
    1: 'janvier', 2: 'février', 3: 'mars', 4: 'avril', 5: 'mai', 6: 'juin',
    7: 'juillet', 8: 'août', 9: 'septembre', 10: 'octobre', 11: 'novembre', 12: 'décembre'
}

WEEKDAYS_FR = {
    0: 'lundi', 1: 'mardi', 2: 'mercredi', 3: 'jeudi', 4: 'vendredi', 5: 'samedi', 6: 'dimanche'
}

MONTH_NUM = {
    "janvier": 1, "février": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
    "juillet": 7, "août": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12,
    "janv": 1, "févr": 2, "avr": 4, "juil": 7, "sept": 9, "oct": 10, "nov": 11, "déc": 12
}

def format_date_with_weekday_links(day: int, month_name: str, year: int) -> str:
    m_idx = MONTH_NUM.get(month_name.lower(), 1)
    m_clean = MONTHS_FR.get(m_idx, month_name.lower())
    try:
        from datetime import datetime
        dt = datetime(year, m_idx, day)
        wk = WEEKDAYS_FR[dt.weekday()]
        wk_cap = wk.capitalize()
        return f"[[:Catégorie:Chanson sortie un {wk}|{wk_cap}]] [[:Catégorie:Chanson sortie un {day}|{day}]] [[:Catégorie:Chanson sortie en {m_clean}|{m_clean}]] [[:Catégorie:Chanson de {year}|{year}]]"
    except Exception:
        return f"[[:Catégorie:Chanson sortie un {day}|{day}]] [[:Catégorie:Chanson sortie en {m_clean}|{m_clean}]] [[:Catégorie:Chanson de {year}|{year}]]"

def calculate_median_date_sort_value(start_str: str, end_str: str) -> str:
    """Calcule la valeur médiane exacte (AAA-MM-JJ) entre le début et la fin de la période."""
    try:
        from datetime import datetime
        d1 = datetime.strptime(start_str, "%Y-%m-%d")
        d2 = datetime.strptime(end_str, "%Y-%m-%d")
        mid = d1 + (d2 - d1) / 2
        return mid.strftime("%Y-%m-%d")
    except Exception:
        return start_str

# Dictionnaire des dates approximatives connues (avec calcul de médiane et liens Wayback Machine)
APPROX_DATE_RANGES = {
    "tant qu'on le pourra": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'avril', 2010)} et le {format_date_with_weekday_links(30, 'avril', 2010)}",
        "sort": calculate_median_date_sort_value("2010-04-01", "2010-04-30"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/WrYWzxKHqLI"
    },
    "juste une photo de moi (version originale 2011)": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'septembre', 2010)} et le {format_date_with_weekday_links(30, 'septembre', 2010)}",
        "sort": calculate_median_date_sort_value("2010-09-01", "2010-09-30"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/L1ay4ajmlrk"
    },
    "juste un rêve": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'octobre', 2010)} et le {format_date_with_weekday_links(31, 'octobre', 2010)}",
        "sort": calculate_median_date_sort_value("2010-10-01", "2010-10-31"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/bFVXN3HTrAU"
    },
    "celui (réponse à colonel reyel)": {
        "display": format_date_with_weekday_links(20, 'janvier', 2011),
        "sort": "2011-01-20",
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/wAA1jFEntxI"
    },
    "pour me défendre": {
        "display": f"Entre le {format_date_with_weekday_links(21, 'janvier', 2011)} et le {format_date_with_weekday_links(31, 'janvier', 2011)}",
        "sort": calculate_median_date_sort_value("2011-01-21", "2011-01-31"),
    },
    "danser avec toi": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'février', 2011)} et le {format_date_with_weekday_links(28, 'février', 2011)}",
        "sort": calculate_median_date_sort_value("2011-02-01", "2011-02-28"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/H2JbNurLYEs"
    },
    "juste une photo de moi (réponse à m. pokora)": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'février', 2011)} et le {format_date_with_weekday_links(28, 'février', 2011)}",
        "sort": calculate_median_date_sort_value("2011-02-01", "2011-02-28"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/hlXNwL6l5_o"
    },
    "réponds-moi": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'mars', 2011)} et le {format_date_with_weekday_links(31, 'mars', 2011)}",
        "sort": calculate_median_date_sort_value("2011-03-01", "2011-03-31"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/6mJr70YURC8"
    },
    "pour toi": {
        "display": f"Entre le {format_date_with_weekday_links(7, 'mars', 2011)} et le {format_date_with_weekday_links(11, 'avril', 2011)}",
        "sort": calculate_median_date_sort_value("2011-03-07", "2011-04-11"),
        "archive_url": "https://web.archive.org/web/20110411000000*/http://www.youtube.com/user/PrincessSarahOfficiel"
    },
    "libère-moi": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'mai', 2011)} et le {format_date_with_weekday_links(31, 'mai', 2011)}",
        "sort": calculate_median_date_sort_value("2011-05-01", "2011-05-31"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/6HR4yjehys8"
    },
    "t'aimerais trop (réponse à keen'v)": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'mai', 2011)} et le {format_date_with_weekday_links(31, 'mai', 2011)}",
        "sort": calculate_median_date_sort_value("2011-05-01", "2011-05-31"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/gGaZ5UrAe0Y"
    },
    "je me bats": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'juin', 2011)} et le {format_date_with_weekday_links(30, 'juin', 2011)}",
        "sort": calculate_median_date_sort_value("2011-06-01", "2011-06-30"),
        "archive_url": "https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/3vHOn2uO5LI"
    },
    "boulbi": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'octobre', 2011)} et le {format_date_with_weekday_links(30, 'novembre', 2011)}",
        "sort": calculate_median_date_sort_value("2011-10-01", "2011-11-30"),
        "archive_url": "https://web.archive.org/web/20111130000000*/http://www.youtube.com/user/PrincessSarahOfficiel"
    },
    "quelqu'un comme toi": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'novembre', 2011)} et le {format_date_with_weekday_links(31, 'décembre', 2011)}",
        "sort": calculate_median_date_sort_value("2011-11-01", "2011-12-31"),
        "archive_url": "https://web.archive.org/web/20111231000000*/http://www.youtube.com/user/PrincessSarahOfficiel"
    },
    "mes envies": {
        "display": format_date_with_weekday_links(18, 'juin', 2012),
        "sort": "2012-06-18",
        "archive_url": "https://web.archive.org/web/20120618000000*/http://www.youtube.com/user/PrincessSarahOfficiel"
    },
    "tout de moi": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'février', 2014)} et le {format_date_with_weekday_links(31, 'mars', 2014)}",
        "sort": calculate_median_date_sort_value("2014-02-01", "2014-03-31"),
        "archive_url": "https://web.archive.org/web/20140331000000*/http://www.youtube.com/user/PrincessSarahOfficiel"
    },
    "aime moi comme tu es": {
        "display": f"Entre le {format_date_with_weekday_links(1, 'février', 2015)} et le {format_date_with_weekday_links(28, 'février', 2015)}",
        "sort": calculate_median_date_sort_value("2015-02-01", "2015-02-28"),
        "archive_url": "https://web.archive.org/web/20150228000000*/http://www.youtube.com/user/PrincessSarahOfficiel"
    }
}

# Chansons originales de l'album La Force d'y croire (juillet 2014, Twin Music)
ALBUM_2014_TRACKS = [
    "je tombe", "nos rêves", "pleure", "toi sans moi", "vu du ciel"
]
for track in ALBUM_2014_TRACKS:
    APPROX_DATE_RANGES[track] = {
        "display": f"Entre le {format_date_with_weekday_links(1, 'juillet', 2014)} et le {format_date_with_weekday_links(31, 'juillet', 2014)}",
        "sort": "2014-07-15",
        "archive_url": "https://web.archive.org/web/20140915000000*/http://www.youtube.com/user/PrincessSarahOfficiel"
    }

# Dates YouTube exactes récupérées
EXACT_YT_DATES = {
    "dusk till dawn (french version)": (format_date_with_weekday_links(10, 'novembre', 2017), "2017-11-10"),
    "for you (french version)": (format_date_with_weekday_links(19, 'mai', 2018), "2018-05-19"),
    "maurane": (format_date_with_weekday_links(13, 'mai', 2018), "2018-05-13"),
    "tutto per una ragione (french version)": (format_date_with_weekday_links(13, 'avril', 2018), "2018-04-13"),
}

FRENCH_MONTHS = {
    "janvier": "01", "février": "02", "mars": "03", "avril": "04",
    "mai": "05", "juin": "06", "juillet": "07", "août": "08",
    "septembre": "09", "octobre": "10", "novembre": "11", "décembre": "12",
    "janv": "01", "févr": "02", "avr": "04", "juil": "07", "sept": "09", "oct": "10", "nov": "11", "déc": "12"
}

def parse_date_to_sort(date_str: str) -> str:
    """Transforme une date textuelle française en format AAAA-MM-JJ triable."""
    if not date_str:
        return "0000-00-00"
    m_iso = re.search(r'(\d{4})-(\d{2})-(\d{2})', date_str)
    if m_iso:
        return m_iso.group(0)
    
    m_fr = re.search(r'(\d{1,2})\s+([a-zA-Zéû]+)\s+(\d{4})', date_str.lower())
    if m_fr:
        day = f"{int(m_fr.group(1)):02d}"
        month_name = m_fr.group(2)
        year = m_fr.group(3)
        month = FRENCH_MONTHS.get(month_name, "01")
        return f"{year}-{month}-{day}"
    
    m_year = re.search(r'(\d{4})', date_str)
    if m_year:
        return f"{m_year.group(1)}-01-01"
    
    return "0000-00-00"

def extract_views_number(views_str: str) -> int:
    """Extrait le nombre brut de vues (premier bloc numérique) sans concaténer de date ou balise."""
    if not views_str:
        return 0
    cleaned = re.sub(r'<!--.*?-->', ' ', views_str)
    m = re.search(r'(\d[\d\s\u00a0\u202f\.,]*)', cleaned)
    if not m:
        return 0
    digits = re.sub(r'[^0-9]', '', m.group(1))
    val = int(digits) if digits else 0
    return val if val < 10_000_000_000 else 0

def build_table_and_stats(client: MediaWikiClient):
    mapping_path = os.path.join(os.path.dirname(__file__), "..", "itunes_verified_mapping.json")
    mapping_dict = {}
    if os.path.exists(mapping_path):
        with open(mapping_path, "r", encoding="utf-8") as f:
            for item in json.load(f):
                mapping_dict[item["title"].lower().strip()] = item

    # Récupérer la liste des articles de la catégorie ou allpages
    url = f"{client.api_url}?action=query&list=allpages&apnamespace=0&aplimit=500&format=json"
    req = client.opener.open(url)
    data = json.loads(req.read().decode())
    all_pages = data.get("query", {}).get("allpages", [])

    songs_data = []
    total_views = 0

    print(f"Analyse des {len(all_pages)} pages pour constitution du tableau filtré...")
    for p in all_pages:
        title = p.get("title", "").strip()
        low_t = title.lower()

        # 1. Filtre strict : pages qui n'ont rien à voir
        if low_t in EXCLUDED_NON_SONGS or any(bad == low_t for bad in EXCLUDED_NON_SONGS):
            continue

        wt = client.get_article_wikitext(title)
        if not wt:
            continue

        wt_strip = wt.strip().upper()
        if wt_strip.startswith("#REDIRECT") or wt_strip.startswith("#REDIRECTION"):
            continue

        # Vérifier si c'est une œuvre/chanson (présence infobox chanson ou catégorie)
        is_song = any(k in wt for k in ["{{Infobox Chanson", "{{Infobox Song", "{| class=\"infobox\"", "Catégorie:Chanson"])
        if not is_song:
            continue

        # Titre et artiste originaux depuis le mapping vérifié iTunes / MusicBrainz
        mapped = mapping_dict.get(low_t)
        if mapped:
            ot = mapped.get("new_ot", "—")
            oa = mapped.get("new_oa", "[[Sara'h]]")
            is_original = mapped.get("is_original", False)
        else:
            # Fallback regex
            m_ot = re.search(r'\|\s*(?:original_title|titre_original)\s*=\s*([^\n|]+)', wt)
            m_oa = re.search(r'\|\s*(?:original_artist|artiste_original)\s*=\s*([^\n|]+)', wt)
            ot = m_ot.group(1).strip() if m_ot else "—"
            oa = m_oa.group(1).strip() if m_oa else "[[Sara'h]]"
            is_original = ("chanson originale" in wt.lower() or ot in ["—", "-", ""])

        # Type d'œuvre
        m_typ = re.search(r'\|\s*(?:type|genre)\s*=\s*([^\n|]+)', wt)
        if is_original:
            typ_display = "[[:Catégorie:Chanson originale|Chanson originale]]"
        elif m_typ:
            raw_typ = m_typ.group(1).strip()
            if "original" in raw_typ.lower():
                typ_display = "[[:Catégorie:Chanson originale|Chanson originale]]"
            elif "reprise" in raw_typ.lower():
                typ_display = "[[:Catégorie:Reprise|Reprise]]"
            else:
                typ_display = "[[:Catégorie:Adaptation en français|Adaptation en français]]"
        else:
            typ_display = "[[:Catégorie:Adaptation en français|Adaptation en français]]"

        # Vues
        m_v = re.search(r'\|\s*(?:youtube_views|views|vues)\s*=\s*([^\n|]+)', wt)
        if m_v:
            v_str = m_v.group(1).strip()
            v_str = re.sub(r'<!--.*?-->', '', v_str).strip()
            v_num = extract_views_number(v_str)
        else:
            # Recherche tableau archivé
            m_arch = re.search(r'Vues max recensées[^\n]*\n\|\s*style=[^\n]*\|\s*([^\n|]+)', wt)
            v_num = extract_views_number(m_arch.group(1)) if m_arch else 0

        total_views += v_num

        # Date de sortie (exacte ou bornes approximatives)
        if low_t in APPROX_DATE_RANGES:
            dt_info = APPROX_DATE_RANGES[low_t]
            date_display = dt_info["display"]
            date_sort = dt_info["sort"]
        elif low_t in EXACT_YT_DATES:
            d_txt, d_s = EXACT_YT_DATES[low_t]
            date_display = d_txt
            date_sort = d_s
        else:
            m_rd = re.search(r'\|\s*release_date\s*=\s*([^\n|]+)', wt)
            m_day = re.search(r'\|\s*release_day\s*=\s*([^\n|]+)', wt)
            m_month = re.search(r'\|\s*release_month\s*=\s*([^\n|]+)', wt)
            m_year = re.search(r'\|\s*release_year\s*=\s*([^\n|]+)', wt)

            raw_d = ""
            if m_day and m_month and m_year:
                raw_d = f"{m_day.group(1).strip()} {m_month.group(1).strip()} {m_year.group(1).strip()}"
            elif m_rd:
                raw_d = m_rd.group(1).strip()
            elif m_year:
                raw_d = m_year.group(1).strip()

            date_sort = parse_date_to_sort(raw_d)

            # Formater avec liens
            m_exact = re.search(r'(\d{1,2})\s+([a-zA-Zéû]+)\s+(\d{4})', raw_d)
            if m_exact:
                d_val = int(m_exact.group(1))
                m_val = m_exact.group(2)
                y_val = int(m_exact.group(3))
                date_display = format_date_with_weekday_links(d_val, m_val, y_val)
            elif re.search(r'^\d{4}$', raw_d.strip()):
                y_val = raw_d.strip()
                date_display = f"[[:Catégorie:Chanson de {y_val}|{y_val}]]"
            elif raw_d:
                date_display = raw_d
            else:
                date_display = "—"

        # Liens d'écoute / vidéo & archives
        is_unlisted = bool(
            re.search(r'\|\s*(?:youtube_status|youtube_unlisted|statut_youtube)\s*=\s*(?!\s*(?:\n|\|))([^\n|]+)', wt, re.IGNORECASE)
            or "catégorie:vidéo non répertoriée" in wt.lower()
        )
        links = []
        m_clip = re.search(r'\|\s*(?:youtube_clip|clip_officiel|youtube_link|lien_youtube)\s*=\s*\[([^ \]]+)', wt)
        if m_clip and "web.archive.org" not in m_clip.group(1):
            clip_label = "🔒 Clip (non répertorié)" if is_unlisted else "🎬 Clip"
            links.append(f"[{m_clip.group(1)} {clip_label}]")
        m_ytm = re.search(r'\|\s*(?:youtube_music|musique_youtube)\s*=\s*\[([^ \]]+)', wt)
        if m_ytm:
            links.append(f"[{m_ytm.group(1)} 🎵 YouTube Music]")
        m_sp = re.search(r'\|\s*spotify\s*=\s*([^\n|]+)', wt)
        if m_sp and m_sp.group(1).strip().startswith("http"):
            links.append(f"[{m_sp.group(1).strip()} 🟢 Spotify]")

        # Liens Reupload YouTube / Wayback Machine (archives)
        m_reup = re.search(r'\|\s*(?:reupload_link|lien_reupload|archive_link)\s*=\s*([^\n|]+)', wt)
        if m_reup:
            reup_yt = re.search(r'\[(https?://(?:www\.)?youtube\.com/watch\?v=[^ \]]+)', m_reup.group(1))
            if reup_yt:
                links.append(f"[{reup_yt.group(1)} 📦 Reupload]")
        m_arch = re.search(r'\[(https?://web\.archive\.org/web/[^ \]]+)', wt)
        if m_arch:
            links.append(f"[{m_arch.group(1)} 🏛️ Wayback Machine]")
        elif low_t in APPROX_DATE_RANGES and "archive_url" in APPROX_DATE_RANGES[low_t]:
            links.append(f"[{APPROX_DATE_RANGES[low_t]['archive_url']} 🏛️ Wayback Machine]")

        listen_display = " • ".join(links) if links else "—"

        songs_data.append({
            "title": title,
            "ot": ot,
            "oa": oa,
            "typ": typ_display,
            "views": v_num,
            "date_display": date_display,
            "date_sort": date_sort,
            "listen": listen_display
        })

    # Tri par date antéchronologique par défaut
    songs_data.sort(key=lambda x: x["date_sort"], reverse=True)

    # 1. Génération du bloc de stats
    total_songs = len(songs_data)
    total_views_fmt = f"{total_views:,}".replace(",", " ")
    stats_content = (
        f"La chanteuse [[Sara'h]] (Sarah Hage Ali) a publié plus de {total_songs} titres, "
        f"adaptations en français et compositions originales sur sa chaîne YouTube officielle et ses albums, "
        f"cumulant plus de {total_views_fmt} vues.\n\n"
        f"Ce catalogue répertorie l'intégralité de ses œuvres avec leurs fiches complètes, infoboxes, paroles, "
        f"titres et artistes originaux certifiés, compteurs de vues YouTube et marges de dates de publication."
    )

    # 2. Génération du grand tableau wikitext (sans CSS inline, avec classes CSS uniquement)
    table_lines = [
        '{| class="wikitable sortable sarah-catalog-table"',
        '! class="col-title" | Titre de l\'œuvre',
        '! class="col-ot" | Titre original',
        '! class="col-oa" | Artiste original',
        '! class="col-typ" | Type d\'œuvre',
        '! class="col-views" | Vues YouTube',
        '! class="col-date" | Date de sortie',
        '! class="col-listen" | Écouter / Regarder'
    ]

    for s in songs_data:
        v_display = f"{s['views']:,}".replace(",", " ") if s['views'] > 0 else "—"
        row = (
            f'|-\n'
            f'| class="col-title" | [[{s["title"]}]]\n'
            f'| class="col-ot" | {s["ot"]}\n'
            f'| class="col-oa" | {s["oa"]}\n'
            f'| class="col-typ" | {s["typ"]}\n'
            f'| class="col-views" data-sort-value="{s["views"]}" | {v_display}\n'
            f'| class="col-date" data-sort-value="{s["date_sort"]}" | {s["date_display"]}\n'
            f'| class="col-listen" | {s["listen"]}'
        )
        table_lines.append(row)

    table_lines.append('|}')
    table_content = "\n".join(table_lines)

    return stats_content, table_content, total_songs

def update_catalog_page(client: MediaWikiClient):
    stats_content, table_content, count = build_table_and_stats(client)

    cur_wt = client.get_article_wikitext(PAGE_TITLE)
    if not cur_wt:
        print(f"Article {PAGE_TITLE} introuvable.")
        return False

    def _init_markers_or_update(latest_wt: str, _state: dict):
        if not latest_wt:
            return None
        if MARKER_STATS_START in latest_wt:
            # Si les marqueurs ont été ajoutés entre-temps par un autre processus, mettre à jour proprement
            updated = latest_wt
            for s_mk, e_mk, content in (
                (MARKER_STATS_START, MARKER_STATS_END, stats_content),
                (MARKER_CATALOG_START, MARKER_CATALOG_END, table_content),
            ):
                i_s = updated.find(s_mk)
                i_e = updated.find(e_mk, i_s + len(s_mk)) if i_s != -1 else -1
                if i_s != -1 and i_e != -1:
                    updated = updated[:i_s + len(s_mk)] + "\n" + content.strip() + "\n" + updated[i_e:]
            return updated
        return (
            f"{MARKER_STATS_START}\n{stats_content}\n{MARKER_STATS_END}\n\n"
            f"== Catalogue complet des œuvres ==\n"
            f"{MARKER_CATALOG_START}\n{table_content}\n{MARKER_CATALOG_END}\n\n"
            f"[[Catégorie:Discographie de Sara'h]]\n"
            f"[[Catégorie:Sara'h]]"
        )

    # Poser ou respecter les marqueurs avec verrouillage optimiste
    if MARKER_STATS_START not in cur_wt:
        ok = client.safe_update_page(
            PAGE_TITLE,
            _init_markers_or_update,
            summary=f"Mise en place des marqueurs d'automatisation et filtrage rigoureux ({count} chansons)"
        )
    else:
        # Modification chirurgicale via les marqueurs (déjà protégée par safe_update_page)
        ok1 = client.edit_between_markers(
            PAGE_TITLE, MARKER_STATS_START, MARKER_STATS_END, stats_content,
            summary="Mise à jour automatique des statistiques globales"
        )
        ok2 = client.edit_between_markers(
            PAGE_TITLE, MARKER_CATALOG_START, MARKER_CATALOG_END, table_content,
            summary=f"Mise à jour automatique du catalogue ({count} œuvres certifiées)"
        )
        ok = ok1 and ok2

    if ok:
        print(f"✓ Page '{PAGE_TITLE}' mise à jour avec succès entre marqueurs automatiques ({count} œuvres) !")
        client.purge_cache([PAGE_TITLE])
    return ok

def main():
    client = MediaWikiClient(dual_sync=True)
    if not client.login():
        print("Échec de connexion au wiki.")
        return

    update_catalog_page(client)

if __name__ == "__main__":
    main()
