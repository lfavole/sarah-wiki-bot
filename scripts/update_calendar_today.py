#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/update_calendar_today.py

Met à jour quotidiennement la classe CSS `cal-cell-today`, la mention
« • Aujourd'hui » dans l'info-bulle et le badge `.sarah-cal-today-badge`
pour la date du jour (fuseau Europe/Paris) dans `Modèle:Calendrier des sorties`
(et directement dans `Wiki Sara'h` / `Accueil` si des cellules `data-cal-date`
y figurent), puis purge le cache des pages d'accueil.

Par défaut, met à jour Fandom (prioritaire) et Local afin de préserver la
parité stricte définie dans AGENTS.md. Passer `--fandom-only` pour ne cibler
que Fandom (utile en cas de maintenance du wiki local).
"""

import argparse
import datetime
import os
import re
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from userscripts.client import MediaWikiClient

MONTH_NAMES = ["Jan", "Fév", "Mar", "Avr", "Mai", "Juin", "Juil", "Août", "Sep", "Oct", "Nov", "Déc"]


def get_target_date(date_arg: str = "") -> datetime.date:
    if date_arg:
        return datetime.date.fromisoformat(date_arg)
    return datetime.datetime.now(ZoneInfo("Europe/Paris")).date()


def apply_today_highlight(wikitext: str, target_date: datetime.date) -> str:
    """Met à jour de façon idempotente la case du jour actuel dans le wikitext."""
    if not wikitext or "data-cal-date=" not in wikitext:
        return wikitext

    today_iso = target_date.strftime("%Y-%m-%d")
    today_label = f"{target_date.day} {MONTH_NAMES[target_date.month - 1]} {target_date.year}"

    # 1. Mettre à jour le badge « Aujourd'hui : DD MMM YYYY »
    updated = re.sub(
        r'(<span[^>]*\bsarah-cal-today-badge\b[^>]*>).*?(</span>)',
        lambda m: f"{m.group(1)}📍 Aujourd'hui : {today_label}{m.group(2)}",
        wikitext,
        flags=re.DOTALL,
    )

    # 2. Mettre à jour chaque <td ... data-cal-date="YYYY-MM-DD" ...> et son info-bulle
    td_pattern = re.compile(
        r'(<td\b[^>]*\bdata-cal-date="(\d{4}-\d{2}-\d{2})"[^>]*>)(.*?)(</td>)',
        flags=re.DOTALL,
    )

    def _update_title(chunk: str, is_today: bool) -> str:
        def _repl(m):
            prefix, val, quote = m.group(1), m.group(2), m.group(3)
            cleaned = val.replace(" • Aujourd'hui", "")
            if is_today:
                if " : " in cleaned:
                    cleaned = cleaned.replace(" : ", " • Aujourd'hui : ", 1)
                else:
                    cleaned = cleaned + " • Aujourd'hui"
            return f"{prefix}{cleaned}{quote}"

        return re.sub(r'(\btitle=")([^"]*)(")', _repl, chunk, count=1)

    def _replace_cell(m):
        open_tag, cell_date, inner, close_tag = m.group(1), m.group(2), m.group(3), m.group(4)
        is_today = (cell_date == today_iso)

        def _fix_class(cm):
            classes = [c for c in cm.group(2).split() if c != "cal-cell-today"]
            if is_today:
                classes.append("cal-cell-today")
            return f'{cm.group(1)}{" ".join(classes)}{cm.group(3)}'

        new_open = re.sub(r'(\bclass=")([^"]*)(")', _fix_class, open_tag, count=1)

        # La cellule vide porte le title sur <td> ; les autres le portent sur le <span> enfant
        if 'title="' in new_open:
            new_open = _update_title(new_open, is_today)
            new_inner = inner
        else:
            new_inner = _update_title(inner, is_today)

        return f"{new_open}{new_inner}{close_tag}"

    updated = td_pattern.sub(_replace_cell, updated)
    return updated


def update_instance(instance, label: str, main_page: str, target_date: datetime.date) -> bool:
    today_iso = target_date.strftime("%Y-%m-%d")
    summary = f"Mise à jour quotidienne de la date du jour ({today_iso}) dans le calendrier"
    pages = ["Modèle:Calendrier des sorties", main_page]
    all_ok = True
    touched_any = False

    for page in pages:
        state = instance.get_page_state(page)
        if not state.get("exists"):
            continue
        current = state.get("text", "")
        if "data-cal-date=" not in current and "sarah-cal-today-badge" not in current:
            continue

        def _transform(cur: str, _st: dict) -> str:
            return apply_today_highlight(cur, target_date)

        expected = _transform(current, state)
        if expected == current:
            print(f"[{label}] {page} déjà à jour pour {today_iso}.")
            continue

        ok = instance.safe_update_page(page, _transform, summary=summary)
        print(f"[{label}] Mise à jour {page} ({today_iso}) : {'SUCCÈS' if ok else 'ÉCHEC'}")
        if ok:
            touched_any = True
        else:
            all_ok = False

    # Toujours purger la page d'accueil si une mise à jour a eu lieu
    if touched_any:
        instance.purge_cache(["Modèle:Calendrier des sorties", main_page])
        print(f"[{label}] Cache purgé pour {main_page}.")

    return all_ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Hardcode la date du jour (cal-cell-today) dans le calendrier Fandom/Local.")
    parser.add_argument("--fandom-only", action="store_true", help="Mettre à jour uniquement Fandom.")
    parser.add_argument("--date", default="", help="Forcer une date ISO YYYY-MM-DD (tests).")
    args = parser.parse_args()

    target_date = get_target_date(args.date)
    print(f"Date cible (Europe/Paris) : {target_date.isoformat()}")

    client = MediaWikiClient(dual_sync=False)
    ok_fandom_login = client.fandom.login()
    if not ok_fandom_login:
        print("[!] Échec de connexion à Fandom.")
        return 1

    ok = update_instance(client.fandom, "Fandom", "Wiki Sara'h", target_date)

    if not args.fandom_only:
        if client.local.login():
            ok_local = update_instance(client.local, "Local", "Accueil", target_date)
            ok = ok and ok_local
        else:
            print("[!] Connexion Local indisponible (Fandom mis à jour).")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
