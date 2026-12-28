#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
update_accueil_calendar.py

Génère et met à jour le calendrier des sorties hebdomadaires (style GitHub)
sur la page d'Accueil du MediaWiki officiel de Sara'h :
- Onglets pour basculer facilement d'une année à l'autre (2012-2026)
- Zéro balises orphelines (pas de thead/tbody bruts)
- Cases cliquables :
    * 1 sortie : lien wiki direct vers la page de la chanson avec tooltip et aperçu Popups
    * Plusieurs sorties : tiroir interactif permettant de sélectionner la chanson
- Facilement actualisable en 1 seule commande : python3 update_accueil_calendar.py
"""

import os
import re
import sys
import json
import datetime
import urllib.parse
from typing import List, Dict, Any, Optional, Tuple
from zoneinfo import ZoneInfo
from userscripts.client import MediaWikiClient, _safe_json_loads


def get_paris_today() -> datetime.date:
    try:
        return datetime.datetime.now(ZoneInfo("Europe/Paris")).date()
    except Exception:
        return datetime.date.today()

MONTH_MAP = {
    'janv.': 1, 'janvier': 1, 'fevr.': 2, 'févr.': 2, 'fevrier': 2, 'février': 2,
    'mars': 3, 'avr.': 4, 'avril': 4, 'mai': 5, 'juin': 6,
    'juil.': 7, 'juillet': 7, 'aout': 8, 'août': 8,
    'sept.': 9, 'septembre': 9, 'oct.': 10, 'octobre': 10,
    'nov.': 11, 'novembre': 11, 'dec.': 12, 'déc.': 12, 'décembre': 12, 'decembre': 12
}

MONTH_NAMES = ["Jan", "Fév", "Mar", "Avr", "Mai", "Juin", "Juil", "Août", "Sep", "Oct", "Nov", "Déc"]
DAY_NAMES_ABBR = ["Lun", "", "Mer", "", "Ven", "", "Dim"]

EARLIEST_APPROX_DATES = {
    "tant qu'on le pourra": "1 avr. 2010",
    "juste une photo de moi (version originale 2011)": "1 sept. 2010",
    "juste un rêve": "1 oct. 2010",
    "pour me défendre": "21 janv. 2011",
    "danser avec toi": "1 févr. 2011",
    "juste une photo de moi (réponse à m. pokora)": "1 févr. 2011",
    "réponds-moi": "1 mars 2011",
    "libère-moi": "1 mai 2011",
    "t'aimerais trop (réponse à keen'v)": "1 mai 2011",
    "je me bats": "1 juin 2011",
    "boulbi": "Entre le 1 octobre 2011 et le 30 novembre 2011",
    "quelqu'un comme toi": "Entre le 1 novembre 2011 et le 31 décembre 2011",
    "je tombe": "Entre le 1 juillet 2014 et le 31 juillet 2014",
    "nos rêves": "Entre le 1 juillet 2014 et le 31 juillet 2014",
    "pleure": "Entre le 1 juillet 2014 et le 31 juillet 2014",
    "toi sans moi": "Entre le 1 juillet 2014 et le 31 juillet 2014",
    "vu du ciel": "Entre le 1 juillet 2014 et le 31 juillet 2014",
}

def _strip_wiki_markup(text: str) -> str:
    if not text:
        return ""
    s = re.sub(r'<!--.*?-->|<[^>]+>', ' ', text)
    s = re.sub(r'\[\[[^|\]]+\|([^\]]+)\]\]|\[\[([^\]]+)\]\]', r'\1\2', s)
    s = re.sub(r'\b1er\b', '1', s, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', s).strip()

def parse_song_date(date_str: str) -> Optional[datetime.date]:
    """Parse une date française (exacte, intervalle ou partielle) à la date la plus ancienne possible."""
    if not date_str or date_str == "Non précisée":
        return None
    clean = _strip_wiki_markup(date_str).lower()
    if not clean or clean == "non précisée":
        return None

    # 1. Date complète JJ mois AAAA (pour "Entre le X et le Y", prend le 1er = le plus ancien)
    m = re.search(r'(\d{1,2})\s+([a-zéèêû\.]+)\s+(\d{4})', clean)
    if m:
        day = int(m.group(1))
        month = MONTH_MAP.get(m.group(2), 0)
        year = int(m.group(3))
        if month:
            try:
                return datetime.date(year, month, day)
            except ValueError:
                pass

    # 2. Mois + Année (ex: "Fin janvier 2011", "Mi-mars 2011", "Février 2011", "Été 2011 (juin 2011)")
    for m_my in re.finditer(r'(?:(fin|mi-|début)\s+)?([a-zéèêû\.]+)\s+(\d{4})', clean):
        qual = (m_my.group(1) or "").strip()
        month = MONTH_MAP.get(m_my.group(2), 0)
        year = int(m_my.group(3))
        if month:
            day = 21 if qual == "fin" else (11 if qual == "mi-" else 1)
            try:
                return datetime.date(year, month, day)
            except ValueError:
                pass

    # 3. Année seule (ex: "2010", "2013") -> 1er janvier de l'année
    m_y = re.search(r'\b(19\d{2}|20\d{2})\b', clean)
    if m_y:
        return datetime.date(int(m_y.group(1)), 1, 1)

    return None


def get_day_events(current_day: datetime.date) -> List[Dict[str, str]]:
    """Retourne la liste des événements biographiques importants pour une date donnée."""
    y = current_day.year
    m = current_day.month
    d = current_day.day
    events = []

    # 1. Anniversaire de Sara'h (20 mars 1987)
    if m == 3 and d == 20:
        age = y - 1987
        age_str = f" ({age} ans)" if age > 0 else ""
        events.append({
            "type": "anniversaire_sarah",
            "icon": "🎂",
            "short_label": "Anniversaire de Sara'h",
            "label": f"🎂 Anniversaire de Sara'h (née le 20 mars 1987{age_str})",
            "target": "Sara'h",
        })

    # 2. Mariage de Sara'h et Nico Staf (11 août 2018)
    if m == 8 and d == 11:
        if y == 2018:
            events.append({
                "type": "mariage",
                "icon": "💍",
                "short_label": "Mariage de Sara'h et Nico Staf",
                "label": "💍 Mariage de Sara'h et Nico Staf (11 août 2018)",
                "target": "Sara'h",
            })
        elif y > 2018:
            ans = y - 2018
            events.append({
                "type": "anniversaire_mariage",
                "icon": "💍",
                "short_label": f"Anniversaire de mariage ({ans} ans)",
                "label": f"💍 Anniversaire de mariage de Sara'h et Nico Staf (11 août 2018, {ans} ans)",
                "target": "Sara'h",
            })

    # 3. Anniversaire de Nico Staf (7 octobre 1982)
    if m == 10 and d == 7:
        age = y - 1982
        age_str = f" ({age} ans)" if age > 0 else ""
        events.append({
            "type": "anniversaire_nico",
            "icon": "🎂",
            "short_label": "Anniversaire de Nico Staf",
            "label": f"🎂 Anniversaire de Nico Staf (né le 7 octobre 1982{age_str})",
            "target": "Nico Staf",
        })

    # 4. Anniversaire / Naissance de Layah (27 décembre 2021)
    if m == 12 and d == 27:
        if y == 2021:
            events.append({
                "type": "naissance_layah",
                "icon": "👶",
                "short_label": "Naissance de Layah",
                "label": "👶 Naissance de Layah (fille de Sara'h et Nico Staf, 27 décembre 2021)",
                "target": "Layah",
            })
        elif y > 2021:
            ans = y - 2021
            s_plural = "s" if ans > 1 else ""
            events.append({
                "type": "anniversaire_layah",
                "icon": "🎂",
                "short_label": f"Anniversaire de Layah ({ans} an{s_plural})",
                "label": f"🎂 Anniversaire de Layah (née le 27 décembre 2021, {ans} an{s_plural})",
                "target": "Layah",
            })

    return events


def get_year_events_summary(y: int) -> List[Dict[str, str]]:
    """Retourne la synthèse chronologique des événements marquants pour l'année y."""
    summary = []
    # 20 mars
    age_s = y - 1987
    summary.append({
        "icon": "🎂",
        "date_str": "20 mars",
        "short_label": f"Anniversaire de Sara'h ({age_s} ans)" if age_s > 0 else "Anniversaire de Sara'h",
        "target": "Sara'h",
    })
    # 11 août
    if y == 2018:
        summary.append({
            "icon": "💍",
            "date_str": "11 août",
            "short_label": "Mariage de Sara'h et Nico Staf",
            "target": "Sara'h",
        })
    elif y > 2018:
        ans_m = y - 2018
        summary.append({
            "icon": "💍",
            "date_str": "11 août",
            "short_label": f"Anniversaire de mariage ({ans_m} ans)",
            "target": "Sara'h",
        })
    # 7 octobre
    age_n = y - 1982
    summary.append({
        "icon": "🎂",
        "date_str": "7 octobre",
        "short_label": f"Anniversaire de Nico Staf ({age_n} ans)" if age_n > 0 else "Anniversaire de Nico Staf",
        "target": "Nico Staf",
    })
    # 27 décembre
    if y == 2021:
        summary.append({
            "icon": "👶",
            "date_str": "27 décembre",
            "short_label": "Naissance de Layah (fille de Sara'h et Nico Staf)",
            "target": "Layah",
        })
    elif y > 2021:
        ans_l = y - 2021
        s_pl = "s" if ans_l > 1 else ""
        summary.append({
            "icon": "🎂",
            "date_str": "27 décembre",
            "short_label": f"Anniversaire de Layah ({ans_l} an{s_pl})",
            "target": "Layah",
        })
    return summary


def generate_calendar_wikitext(songs: List[Dict[str, Any]], total_views_formatted: str = "1 227 987 955") -> str:
    """Génère le wikitext complet de la section Calendrier des sorties avec onglets et cases cliquables."""
    
    # Regroupement des chansons par date (ISO YYYY-MM-DD) et par année
    songs_by_date: Dict[str, List[Dict[str, Any]]] = {}
    songs_by_year: Dict[int, List[Dict[str, Any]]] = {}

    for s in songs:
        d = parse_song_date(s.get('datePublication', ''))
        if d:
            date_key = d.strftime("%Y-%m-%d")
            songs_by_date.setdefault(date_key, []).append(s)
            songs_by_year.setdefault(d.year, []).append(s)

    # Années disponibles par ordre décroissant
    years = sorted(list(songs_by_year.keys()), reverse=True)
    total_releases = len(songs)
    today = get_paris_today()
    today_iso = today.strftime("%Y-%m-%d")
    today_label = f"{today.day} {MONTH_NAMES[today.month - 1]} {today.year}"
    
    # Année record
    most_active_year = max(years, key=lambda y: len(songs_by_year.get(y, [])))
    max_count = len(songs_by_year.get(most_active_year, []))

    all_year_toggle_classes = " ".join([f"mw-customtoggle-y{y}" for y in years])

    # Construction du conteneur principal (sans cadre)
    html_lines = []
    html_lines.append('<div id="calendrier-top" style="margin: 1.5em 0; font-family: -apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif;">')
    
    # En-tête avec métriques (sans bordure)
    html_lines.append('<div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; flex-wrap: wrap; gap: 8px;">')
    html_lines.append('<div>')
    html_lines.append('<span class="accueil-stats-val">📊 Calendrier des sorties par semaine (Style GitHub)</span>')
    html_lines.append('<div class="accueil-stats-label">Visualisation chronologique interactive avec sélection par année et liens directs vers chaque œuvre</div>')
    html_lines.append('</div>')
    html_lines.append('<div class="accueil-card-subtitle">')
    html_lines.append(f'<span class="accueil-badge-slate">Total : {total_releases} titres</span>')
    html_lines.append(f'<span class="accueil-badge-pink sarah-live-views-badge">👁️ {total_views_formatted} vues YouTube</span>')
    html_lines.append('<span class="accueil-badge-slate sarah-live-videos-badge">🎬 273 vidéos YouTube</span>')
    html_lines.append('<span class="accueil-badge-slate sarah-live-subs-badge">👥 3 567 720 abonnés</span>')
    html_lines.append(f'<span class="accueil-badge-green">Record : {most_active_year} ({max_count} sorties)</span>')
    html_lines.append('</div>')
    html_lines.append('</div>')

    # Grille pour chaque année (Architecture mono-onglet exclusive par transition d'état synchronisée)
    default_year = years[0] if years else 2026
    for y in years:
        year_songs = songs_by_year.get(y, [])
        count = len(year_songs)
        collapsible_class = "mw-collapsible" if y == default_year else "mw-collapsible mw-collapsed"
        
        html_lines.append(f'<div class="{collapsible_class}" id="mw-customcollapsible-y{y}" style="margin-bottom: 20px;">')
        
        # Barre d'onglets pour l'année y (sans cadre ni bordure)
        html_lines.append('<div style="margin-bottom: 16px;">')
        html_lines.append(f'<div style="margin-bottom: 8px;"><span class="accueil-text-bold">🗓️ Onglet actif : <span class="accueil-text-blue">Année {y}</span> &mdash; Cliquez sur une autre année pour basculer :</span></div>')
        
        # Liste des boutons d'onglets pour l'année y
        html_lines.append('<div class="accueil-flex-wrap">')
        for target_y in years:
            cnt = len(songs_by_year.get(target_y, []))
            is_active = (target_y == y)
            
            if is_active:
                # Onglet actif : mis en évidence, sans action de fermeture
                html_lines.append(
                    f'<span class="accueil-btn-primary">'
                    f'📅 {target_y} <span class="accueil-badge-gray">{cnt}</span>'
                    f'</span>'
                )
            else:
                # Onglet inactif : le clic ferme l'année courante y ET ouvre l'année cible target_y
                html_lines.append(
                    f'<span class="mw-customtoggle-y{y} mw-customtoggle-y{target_y} accueil-btn-secondary">'
                    f'📅 {target_y} <span class="accueil-badge-gray">{cnt}</span>'
                    f'</span>'
                )
        html_lines.append('</div>')
        html_lines.append('</div>')

        # En-tête de la grille de l'année (sans cadre ni bouton fermer)
        html_lines.append('<div class="accueil-flex-center" style="margin-bottom: 12px;">')
        html_lines.append(f'<span class="accueil-section-title">📅 Sorties de l\'année {y}</span>')
        html_lines.append(f'<span class="accueil-badge-blue">{count} titre{("s" if count > 1 else "")}</span>')
        if y == today.year:
            html_lines.append(f'<span class="accueil-badge-blue sarah-cal-today-badge">📍 Aujourd\'hui : {today_label}</span>')
        html_lines.append('</div>')

        # Calcul des semaines pour l'année y
        # Début au 1er janvier de l'année y
        jan1 = datetime.date(y, 1, 1)
        # Décalage vers le lundi précédent (lundi = 0, dimanche = 6)
        start_monday = jan1 - datetime.timedelta(days=jan1.weekday())
        total_weeks = 53

        weeks = []
        for w in range(total_weeks):
            days_in_week = []
            for d in range(7):
                current_day = start_monday + datetime.timedelta(days=(w * 7) + d)
                in_year = (current_day.year == y)
                date_key = current_day.strftime("%Y-%m-%d")
                releases = songs_by_date.get(date_key, []) if in_year else []
                days_in_week.append({
                    'date': current_day,
                    'date_key': date_key,
                    'in_year': in_year,
                    'releases': releases,
                    'day_of_week': d, # 0 = Lun, 6 = Dim
                    'month': current_day.month - 1, # 0-indexed
                    'day_of_month': current_day.day
                })
            weeks.append(days_in_week)

        # Calcul des entêtes de mois (colonnes fusionnées)
        month_headers = []
        current_month = -1
        span = 0

        for w in weeks:
            primary_day = next((d for d in w if d['in_year']), w[0])
            m = primary_day['month']
            if m != current_month:
                if current_month != -1:
                    month_headers.append({'month': current_month, 'span': span})
                current_month = m
                span = 1
            else:
                span += 1
        if span > 0:
            month_headers.append({'month': current_month, 'span': span})

        # Table HTML SANS thead ni tbody bruts
        html_lines.append('<div class="accueil-cal-container">')
        html_lines.append('<table class="matrix-calendar-table accueil-cal-table">')
        
        # Ligne d'en-tête des mois
        html_lines.append('<tr class="accueil-text-small-gray">')
        html_lines.append('<td class="accueil-icon"></td>')
        for mh in month_headers:
            m_name = MONTH_NAMES[mh['month']]
            html_lines.append(f'<th colspan="{mh["span"]}" class="accueil-cal-label-x">{m_name}</th>')
        html_lines.append('</tr>')

        # Multi-song release dates to create selection drawers for
        multi_song_days = []

        # 7 lignes (Lundi à Dimanche)
        for day_row in range(7):
            html_lines.append('<tr>')
            html_lines.append(f'<td class="accueil-cal-label-y">{DAY_NAMES_ABBR[day_row]}</td>')
            
            for w in range(total_weeks):
                cell = weeks[w][day_row]
                if not cell['in_year']:
                    html_lines.append('<td class="accueil-cal-cell-empty"></td>')
                    continue

                rel = cell['releases']
                cnt = len(rel)
                day_num = cell['day_of_month']
                m_label = MONTH_NAMES[cell['month']]
                d_key = cell['date_key']

                month_classes = []
                if w > 0 and weeks[w - 1][day_row]['in_year'] and weeks[w - 1][day_row]['month'] != cell['month']:
                    month_classes.append('cal-m-left')
                if day_row > 0 and weeks[w][day_row - 1]['in_year'] and weeks[w][day_row - 1]['month'] != cell['month']:
                    month_classes.append('cal-m-top')
                m_cls = (' ' + ' '.join(month_classes)) if month_classes else ''

                is_today = (d_key == today_iso)
                today_cls = ' cal-cell-today' if is_today else ''
                today_tip = " • Aujourd'hui" if is_today else ""

                events = get_day_events(cell['date'])

                if events:
                    # Événement marquant prioritaire sur les sorties
                    ev = events[0]
                    ev_suffix = f" • Sorties : {cnt} titre(s)" if cnt > 0 else ""
                    tooltip = f"{day_num} {m_label} {y}{today_tip} : {ev['label']}{ev_suffix} (Cliquez pour ouvrir)"
                    html_lines.append(
                        f'<td class="cal-cell accueil-cal-cell{m_cls}{today_cls}" data-cal-date="{d_key}">'
                        f'[[{ev["target"]}|<span class="accueil-cal-cell-event" style="background:#fef3c7 !important; border:1px solid #d97706 !important;" title="{tooltip}">{ev["icon"]}</span>]]'
                        f'</td>'
                    )
                elif cnt == 0:
                    # Case vide
                    tooltip = f"{day_num} {m_label} {y}{today_tip} : Aucune sortie"
                    html_lines.append(f'<td class="cal-cell accueil-cal-cell-0{m_cls}{today_cls}" data-cal-date="{d_key}" title="{tooltip}"></td>')
                
                elif cnt == 1:
                    # 1 sortie : case cliquable directement vers la chanson
                    song_title = rel[0].get('canonicalTitle', '')
                    unlisted_note = " (non répertoriée)" if rel[0].get('unlisted') else ""
                    tooltip = f"{day_num} {m_label} {y}{today_tip} : {song_title}{unlisted_note} (Cliquez pour ouvrir)"
                    html_lines.append(
                        f'<td class="cal-cell accueil-cal-cell{m_cls}{today_cls}" data-cal-date="{d_key}">'
                        f'[[{song_title}|<span class="accueil-cal-cell-1" title="{tooltip}"><span style="color:#0f172a; font-weight:bold; font-size:11px; line-height:1;">♫</span></span>]]'
                        f'</td>'
                    )
                
                else:
                    # Plusieurs sorties (>= 2) : déclencheur interactif pour choisir la chanson
                    multi_song_days.append(cell)
                    drawer_id = f"multi-{d_key}"
                    tooltip = f"{day_num} {m_label} {y}{today_tip} : {cnt} sorties (Cliquez pour choisir la chanson)"
                    lvl = 3 if cnt >= 3 else 2

                    html_lines.append(
                        f'<td class="cal-cell accueil-cal-cell{m_cls}{today_cls}" data-cal-date="{d_key}">'
                        f'<span class="mw-customtoggle-{drawer_id} accueil-cal-cell-{lvl}" title="{tooltip}"><span style="color:#ffffff; font-weight:bold; font-size:11px; line-height:1;">♫</span></span>'
                        f'</td>'
                    )
            
            html_lines.append('</tr>')

        html_lines.append('</table>')
        html_lines.append('</div>')

        # Bandeau des repères biographiques & événements de l'année
        year_evs = get_year_events_summary(y)
        if year_evs:
            html_lines.append('<div style="margin: 8px 0 12px 0; font-size: 0.85em; padding: 6px 12px; background: rgba(245, 158, 11, 0.08); border-left: 3px solid #f59e0b; border-radius: 4px; display: flex; align-items: center; flex-wrap: wrap; gap: 10px;">')
            html_lines.append(f'<span style="font-weight: 600; color: #b45309;">🌟 Repères de vie ({y}) :</span>')
            for ev in year_evs:
                html_lines.append(f'<span>{ev["icon"]} <b>{ev["date_str"]}</b> : [[{ev["target"]}|{ev["short_label"]}]]</span>')
            html_lines.append('</div>')

        # Tiroirs interactifs de sélection pour les journées multi-sorties
        for m_cell in multi_song_days:
            d_key = m_cell['date_key']
            day_num = m_cell['day_of_month']
            m_label = MONTH_NAMES[m_cell['month']]
            drawer_id = f"multi-{d_key}"
            rels = m_cell['releases']

            html_lines.append(f'<div class="mw-collapsible mw-collapsed accueil-drawer" id="mw-customcollapsible-{drawer_id}">')
            html_lines.append(f'<div class="accueil-drawer-title">🎯 Sorties du {day_num} {m_label} {y} ({len(rels)} titres) &mdash; Choisissez une chanson :</div>')
            html_lines.append('<div class="accueil-flex-wrap">')
            for s in rels:
                s_title = s.get('canonicalTitle', '')
                s_type = s.get('songType', 'Chanson')
                html_lines.append(
                    f'[[{s_title}|<span class="accueil-drawer-pill">🎵 {s_title} <small class="accueil-stats-label-alt">({s_type})</small></span>]]'
                )
            html_lines.append('</div>')
            html_lines.append('</div>')

        # Liste pliable des sorties de l'année (Recherche & Consultation rapide)
        list_toggle_id = f"list-y{y}"
        html_lines.append(f'<div class="accueil-list-header">')
        html_lines.append(f'<span class="mw-customtoggle-{list_toggle_id} accueil-list-toggle">📋 Voir la liste des {count} titre{("s" if count > 1 else "")} de {y}</span>')
        html_lines.append('</div>')

        html_lines.append(f'<div class="mw-collapsible mw-collapsed accueil-list-container" id="mw-customcollapsible-{list_toggle_id}">')
        html_lines.append(f'<div class="accueil-list-title">Toutes les sorties de {y} :</div>')
        html_lines.append('<div class="accueil-list-cols">')
        for s in year_songs:
            s_title = s.get('canonicalTitle', '')
            s_date = s.get('datePublication', '')
            u_badge = ' • 🔒 vidéo non répertoriée' if s.get('unlisted') else ''
            html_lines.append(f'* [[{s_title}]] <small class="accueil-stats-label-alt">({s_date}{u_badge})</small>')
        html_lines.append('</div>')
        html_lines.append('</div>')

        html_lines.append('</div>') # Fin div année

    # Légende et guide d'utilisation
    html_lines.append('<div class="accueil-cal-footer" style="border-top: none;">')
    html_lines.append('<div>💡 Astuce : Cliquez sur une case colorée (♫) pour ouvrir directement la fiche de la chanson (ou choisir le titre s\'il y a plusieurs sorties), ou sur une case dorée (🎂 / 💍 / 👶) pour les repères biographiques.</div>')
    html_lines.append('<div class="accueil-cal-legend">')
    html_lines.append('<span>Moins</span>')
    html_lines.append('<span class="accueil-cal-legend-0" title="0 sortie"></span>')
    html_lines.append('<span class="accueil-cal-legend-1" title="1 sortie"></span>')
    html_lines.append('<span class="accueil-cal-legend-2" title="2 sorties"></span>')
    html_lines.append('<span class="accueil-cal-legend-3" title="3+ sorties"></span>')
    html_lines.append('<span>Plus</span>')
    html_lines.append('<span style="margin-left: 12px; display: inline-flex; align-items: center; gap: 5px;"><span class="accueil-cal-cell-event" style="background:#fef3c7 !important; border:1px solid #d97706 !important;" title="Événement marquant (anniversaire, mariage, naissance)">🎂</span> <span style="font-size: 0.85em; color: #b45309; font-weight: 500;">Événement marquant</span></span>')
    html_lines.append('<span style="margin-left: 10px; display: inline-flex; align-items: center; gap: 5px;"><span class="accueil-cal-legend-today" title="Jour actuel"></span> <span class="accueil-cal-legend-today-label">Aujourd\'hui</span></span>')
    html_lines.append('</div>')
    html_lines.append('</div>')

    html_lines.append('</div>') # Fin conteneur principal
    
    raw_wt = "\n".join(html_lines)
    
    # Nettoyage automatique : fusionner les classes HTML dupliquées s'il y en a
    def _merge_tags(m):
        t = m.group(0)
        classes = re.findall(r'\bclass=["\']([^"\']*)["\']', t)
        if len(classes) <= 1:
            return t
        merged = " ".join(dict.fromkeys(" ".join(classes).split()))
        no_c = re.sub(r'\s*\bclass=["\']([^"\']*)["\']', '', t)
        match_p = re.match(r'^(<[a-zA-Z0-9]+)(\s|>|\/)', no_c)
        if not match_p:
            return t
        prefix = match_p.group(1)
        rest = no_c[len(prefix):]
        return f'{prefix} class="{merged}"{rest}'

    return re.sub(r'<[a-zA-Z0-9]+(?:\s+[^>]*?)?>', _merge_tags, raw_wt)


def _normalize_song_type(raw: str) -> str:
    low = (raw or "").lower()
    if "en français" in low or "adaptation" in low:
        return "Adaptation en français"
    if "originale" in low or "original" in low:
        return "Chanson originale"
    if "reprise" in low or "cover" in low:
        return "Reprise"
    return (raw or "Chanson").strip() or "Chanson"


def load_merged_dated_songs(c: MediaWikiClient) -> Tuple[List[Dict[str, Any]], int]:
    """Fusionne canonical_songs_ready.json avec toutes les fiches Infobox Chanson du wiki."""
    with open("canonical_songs_ready.json", "r", encoding="utf-8") as f:
        canon_list = json.load(f)

    by_title: Dict[str, Dict[str, Any]] = {}
    for s in canon_list:
        t = s.get("canonicalTitle")
        if t:
            entry = dict(s)
            entry["songType"] = _normalize_song_type(entry.get("songType", ""))
            entry["unlisted"] = bool(entry.get("unlisted") or entry.get("visibility") == "unlisted")
            by_title[t] = entry

    # Lire les pages du namespace 0 pour inclure les sorties manquantes (Mon Noël 2, Princess Sarah, etc.)
    import urllib.request
    pages: List[str] = []
    apcontinue = ""
    while True:
        p = urllib.parse.urlencode({
            "action": "query", "list": "allpages", "apnamespace": "0",
            "apfilterredir": "nonredirects", "aplimit": "500", "apcontinue": apcontinue, "format": "json"
        })
        res = {}
        for attempt in range(3):
            try:
                req = urllib.request.Request(f"{c.local.api_url}?{p}", headers={"User-Agent": c.local.user_agent})
                res = _safe_json_loads(c.local.opener.open(req, timeout=20).read().decode("utf-8"))
                break
            except Exception:
                if attempt == 2:
                    raise
        pages.extend([x["title"] for x in res.get("query", {}).get("allpages", [])])
        apcontinue = res.get("continue", {}).get("apcontinue", "")
        if not apcontinue:
            break

    total_wiki_songs = 0
    for i in range(0, len(pages), 15):
        batch = pages[i : i + 15]
        p = urllib.parse.urlencode({
            "action": "query", "prop": "revisions", "rvprop": "content",
            "titles": "|".join(batch), "format": "json"
        })
        res = {}
        for attempt in range(3):
            try:
                req = urllib.request.Request(f"{c.local.api_url}?{p}", headers={"User-Agent": c.local.user_agent})
                res = _safe_json_loads(c.local.opener.open(req, timeout=45).read().decode("utf-8"))
                break
            except Exception:
                if attempt == 2:
                    raise
        for pid, pd in res.get("query", {}).get("pages", {}).items():
            title = pd.get("title", "")
            wt = pd.get("revisions", [{}])[0].get("*", "")
            if "{{Infobox Chanson" not in wt and "{{Infobox Song" not in wt:
                continue
            total_wiki_songs += 1
            m_date = re.search(r"^\|\s*(?:release_date|date_sortie)\s*=\s*(.+)$", wt, re.MULTILINE)
            m_day = re.search(r"^\|\s*release_day\s*=\s*(.+)$", wt, re.MULTILINE)
            m_month = re.search(r"^\|\s*release_month\s*=\s*(.+)$", wt, re.MULTILINE)
            m_year = re.search(r"^\|\s*release_year\s*=\s*(.+)$", wt, re.MULTILINE)
            m_type = re.search(r"^\|\s*(?:type|genre)\s*=\s*(.+)$", wt, re.MULTILINE)

            d_str = _strip_wiki_markup(m_date.group(1)) if m_date else ""
            if not parse_song_date(d_str):
                parts = [
                    _strip_wiki_markup(m.group(1))
                    for m in (m_day, m_month, m_year)
                    if m and _strip_wiki_markup(m.group(1))
                ]
                if parts:
                    d_str = " ".join(parts)
            if not parse_song_date(d_str):
                approx = EARLIEST_APPROX_DATES.get(title.lower().strip(), "")
                if approx:
                    d_str = approx

            raw_type = _strip_wiki_markup(m_type.group(1)) if m_type else "Chanson"
            stype = _normalize_song_type(raw_type)
            is_unlisted = bool(
                re.search(r"^\|\s*(?:youtube_status|youtube_unlisted|statut_youtube)\s*=\s*(?!\s*$)(.+)$", wt, re.MULTILINE | re.IGNORECASE)
                or "catégorie:vidéo non répertoriée" in wt.lower()
            )
            has_published_clip = bool(
                re.search(r"^\|\s*(?:youtube_clip|clip_officiel)\s*=.*(?:youtube\.com/watch|youtu\.be/)", wt, re.MULTILINE | re.IGNORECASE)
            )

            # Règle éditoriale : les titres d'un EP/album ne sont regroupés sur la date de l'EP
            # que tant qu'ils n'ont pas encore été publiés individuellement en vidéo sur YouTube.
            # Dès qu'une vidéo officielle est publiée, sa propre date de sortie prime toujours.
            if title in by_title:
                by_title[title]["songType"] = _normalize_song_type(by_title[title].get("songType", stype))
                by_title[title]["unlisted"] = bool(by_title[title].get("unlisted") or is_unlisted)
                clip_dates = [
                    v.get("datePublication", "")
                    for v in (by_title[title].get("videos") or [])
                    if isinstance(v, dict) and v.get("type") == "clip" and parse_song_date(v.get("datePublication", ""))
                ]
                if clip_dates and not has_published_clip:
                    earliest_clip = min(clip_dates, key=lambda ds: parse_song_date(ds) or datetime.date(9999, 12, 31))
                    by_title[title]["datePublication"] = earliest_clip
                elif d_str and parse_song_date(d_str) and (
                    has_published_clip or not parse_song_date(by_title[title].get("datePublication", ""))
                ):
                    by_title[title]["datePublication"] = d_str
            elif d_str and parse_song_date(d_str):
                by_title[title] = {
                    "canonicalTitle": title,
                    "datePublication": d_str,
                    "songType": stype,
                    "unlisted": is_unlisted,
                }

    merged = list(by_title.values())
    merged.sort(key=lambda s: (parse_song_date(s.get("datePublication", "")) or datetime.date(1900, 1, 1), s.get("canonicalTitle", "")), reverse=True)
    return merged, max(total_wiki_songs, len(merged))


def update_accueil():
    """Charge les données des chansons et met à jour les modèles et la page Accueil."""
    c = MediaWikiClient(dual_sync=True)
    if not c.login():
        print("[!] Échec d'authentification MediaWiki")
        return False

    songs, total_catalog_count = load_merged_dated_songs(c)

    # Récupération de l'état actuel du modèle (pour vérification de version)
    cal_state = c.local.get_page_state("Modèle:Calendrier des sorties")
    current_cal = cal_state.get("text", "")
    if not current_cal:
        current_cal = c.get_article_wikitext("Accueil")

    # Extraire le nombre de vues YouTube actuel s'il existe
    m_views = re.search(r'👁️\s*([0-9\s]+vues YouTube)', current_cal)
    views_str = m_views.group(1) if m_views else "1 228 024 743 vues YouTube"
    if "vues YouTube" in views_str:
        views_num_str = views_str.replace("vues YouTube", "").strip()
    else:
        views_num_str = "1 228 024 743"

    # 1. Génération du wikitext du calendrier GitHub
    new_calendar_wikitext = generate_calendar_wikitext(songs, views_num_str)

    # Sauvegarde dans le modèle Modèle:Calendrier des sorties (avec vérification revid/sha1)
    ok_cal = c.create_or_edit_page(
        "Modèle:Calendrier des sorties",
        new_calendar_wikitext,
        "Mise à jour automatique du modèle Calendrier des sorties (incluant toutes les sorties multi-titres)",
        base_text=cal_state.get("text") if cal_state.get("exists") else None,
        expected_revid=cal_state.get("revid"),
        expected_sha1=cal_state.get("sha1"),
    )
    print(f"Mise à jour de 'Modèle:Calendrier des sorties' : {'SUCCÈS' if ok_cal else 'ÉCHEC'}")

    # Redirection pour compatibilité
    redir_state = c.local.get_page_state("Modèle:Calendrier hebdomadaire des sorties")
    c.create_or_edit_page(
        "Modèle:Calendrier hebdomadaire des sorties",
        "#REDIRECTION [[Modèle:Calendrier des sorties]]",
        "Redirection vers Modèle:Calendrier des sorties",
        base_text=redir_state.get("text") if redir_state.get("exists") else None,
        expected_revid=redir_state.get("revid"),
        expected_sha1=redir_state.get("sha1"),
    )

    # 2. Génération du modèle Modèle:Dernières sorties (6 dernières sorties)
    recent_songs = songs[:6]
    recent_lines = []
    for s in recent_songs:
        title = s.get("canonicalTitle", "")
        d_pub = s.get("datePublication", "")
        recent_lines.append(f"* [[{title}]] <small class=\"accueil-cal-legend-text\">({d_pub})</small>")
    recent_wikitext = "\n".join(recent_lines)

    recent_state = c.local.get_page_state("Modèle:Dernières sorties")
    ok_recent = c.create_or_edit_page(
        "Modèle:Dernières sorties",
        recent_wikitext,
        "Mise à jour automatique du modèle Dernières sorties",
        base_text=recent_state.get("text") if recent_state.get("exists") else None,
        expected_revid=recent_state.get("revid"),
        expected_sha1=recent_state.get("sha1"),
    )
    print(f"Mise à jour de 'Modèle:Dernières sorties' : {'SUCCÈS' if ok_recent else 'ÉCHEC'}")

    # 3. Assemblage de la page Accueil modulaire avec transclusion des modèles
    accueil_modular_wikitext = f"""__NOTOC__
{{| class="accueil-hero"
| class="accueil-icon-valign" |
<div class="accueil-hero-title">Wiki Officiel de Sara'h</div>
<div class="accueil-hero-subtitle">L'encyclopédie de référence consacrée à la discographie, aux adaptations en français, aux reprises et aux compositions originales de la chanteuse [[Sara'h]] (Sarah Hage Ali) et de son producteur [[Nico Staf]] (Nicolas Stawski).</div>
|}}

== 📅 Calendrier hebdomadaire des sorties ==
{{{{Modèle:Calendrier des sorties}}}}

== 🔍 Explorer le Wiki ==
<div class="accueil-grid">
<div class="accueil-grid-col">
<div class="accueil-card-title">🎤 Biographies & Entourage</div>

* [[Sara'h]] (Sarah Hage Ali, née le 20 mars 1987)
* [[Nico Staf]] (Nicolas Stawski, né le 7 octobre 1982)
* [[Layah]] (Née le 27 décembre 2021, fille de Sara'h & Nico Staf, inspiratrice de ''[[Reine]]'' et ''[[Je serai là]]'')
* [[Kenza Farah]] (''La Force d'y croire'')
* [[Lenni-Kim]] (Duos ''Break Up...'' & ''Wolves'')
* [[Annalisa]] (Collaboration franco-italienne ''Je me souviens de tout'')
* [[Impar]] (Duo ''Avec elle (avec lui)'')
* [[Livio Alidor]] (Pianiste sur ''Confidences'' & ''Viens avec moi'')

<div class="accueil-card-title" style="margin-top: 14px;">💍 Repères & Vie privée</div>

* '''20 mars 1987''' : Anniversaire de [[Sara'h]]
* '''7 octobre 1982''' : Anniversaire de [[Nico Staf]]
* '''11 août 2018''' : Mariage de [[Sara'h]] et [[Nico Staf]]
* '''27 décembre 2021''' : Anniversaire de [[Layah]] (fille de Sara'h & Nico Staf)
</div>
<div class="accueil-grid-col">
<div class="accueil-card-title">📑 Discographie & Listes</div>

* [[Liste des chansons de Sara'h|Catalogue complet ({total_catalog_count} œuvres)]]
* [[:Catégorie:Chansons par année|📅 Chansons par année]]
* [[:Catégorie:Chansons par mois|🗓️ Chansons par mois]]
* [[:Catégorie:Chansons par jour de la semaine|📆 Chansons par jour de la semaine]]
* [[:Catégorie:Chansons par jour du mois|🔢 Chansons par jour du mois]]
* [[:Catégorie:Adaptation en français|Adaptations en français (French Versions)]]
* [[:Catégorie:Reprise|Reprises & Covers]]
* [[:Catégorie:Chanson originale|Chansons originales]]
* [[:Catégorie:Publication YouTube|Publications YouTube]]
* [[Archives Wayback Machine|📼 Archives Wayback Machine]]
* [[Princess Sarah|👑 Période Princess Sarah (2010–2015)]]
* [[1|💿 EP « 1 » (2022)]] • [[Mon Noël|🎄 EP « Mon Noël » (2020)]] • [[Mon Noël 2|❄️ EP « Mon Noël 2 » (2026)]]

</div>
<div class="accueil-grid-col">
<div class="accueil-card-title">✨ Dernières sorties</div>

{{{{Modèle:Dernières sorties}}}}

</div>
</div>

== 🎧 Écouter et suivre Sara'h ==
* [https://www.youtube.com/@SarahOfficiel YouTube officiel : @SarahOfficiel] (<span class="sarah-live-subs">3 567 720</span> abonnés • <span class="sarah-live-views">1 278 615 057</span> vues • <span class="sarah-live-videos">273</span> vidéos)
* [https://open.spotify.com/artist/6vM63G1jS487CgXUf7h48J Spotify officiel]
* [https://music.apple.com/fr/artist/sarah/1454522812 Apple Music]
* [https://www.instagram.com/sarahofficiel/ Instagram officiel]

== 🤝 Contribuer et contributeurs ==
<div class="accueil-box-alt">
Ce wiki est créé et maintenu par Laurent Favole ([https://lfavole.fr lfavole.fr], seul contributeur à ce jour). Avant de créer ou modifier un article, merci de consulter les [[Règles de contribution]] (mise en forme inspirée de Wikipédia, informations publiques vérifiées et sourcées).
</div>

[[Catégorie:Accueil]]"""

    accueil_state = c.local.get_page_state("Accueil")
    ok_accueil = c.create_or_edit_page(
        "Accueil",
        accueil_modular_wikitext,
        "Mise à jour de la page d'accueil (séparation des mois du calendrier et mention de Laurent Favole)",
        base_text=accueil_state.get("text") if accueil_state.get("exists") else None,
        expected_revid=accueil_state.get("revid"),
        expected_sha1=accueil_state.get("sha1"),
    )
    print(f"Mise à jour de la page Accueil : {'SUCCÈS' if ok_accueil else 'ÉCHEC'}")
    c.purge_cache(["Accueil", "Modèle:Calendrier des sorties", "Modèle:Dernières sorties"])
    return ok_cal and ok_recent and ok_accueil


if __name__ == "__main__":
    sys.exit(0 if update_accueil() else 1)
