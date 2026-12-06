#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
repair_all_lyrics.py - Répare toutes les paroles endommagées ou écrasées le 2026-12-05 :
1. Restaure depuis l'historique pré-régression (avant 2026-12-05T19:00:00Z) les ~47 chansons dont
   les vraies paroles françaises/originales avaient été remplacées par un placeholder ou du JS paroles.net.
2. Corrige Libérée, délivrée (La Reine des Neiges) en retirant les 4 lignes de refrain en trop au début.
3. Injecte les paroles LRC officielles vérifiées (LRCLIB) pour APT. (French Version).
4. Nettoie les en-têtes parasites (Comme une évidence, Smells Like Teen Spirit) et remplace les
   textes erronés (Young and Beautiful en anglais, Love the Way You Lie en italien).
5. Garantit la présence de <span class="lrc-tag"> sur chaque ligne de paroles.
"""

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from typing import List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

from client import MediaWikiClient
from sync_lyrics_batch import generate_fallback_synced_lines

# Liste exacte des chansons avec révision saine vérifiée avant 2026-12-05T19:00:00Z
RESTORE_FROM_REVID = {
    "10 Minutes (Inna Cover)": 4452,
    "Alors on danse (Stromae Cover)": 4454,
    "Avec elle (avec lui)": 4403,
    "Bad Liar (French Version)": 4044,
    "Boulbi": 4132,
    "Boulbi (Remix)": 4456,
    "C'est mieux comme ça": 4458,
    "Chaque pas": 4401,
    "Comme une évidence": 4462,
    "Dans le noir": 4450,
    "Danser avec toi": 4356,
    "Dusk Till Dawn (French Version)": 4054,
    "Emmène-moi": 4466,
    "Formidable (Stromae Cover)": 4468,
    "Glimpse of Us (French Version)": 4067,
    "Hello (French Version)": 4070,
    "Je me bats": 4359,
    "Je me bats (Summer Time Riddim)": 4473,
    "Je tombe": 4365,
    "Juste un rêve": 4358,
    "Juste une photo de moi (Réponse à M. Pokora)": 4354,
    "Juste une photo de moi (Version originale 2011)": 4353,
    "La Meilleure (Laure Milan Cover)": 4480,
    "Le bleu lumière (Vaiana)": 4482,
    "Les mots bleus": 4400,
    "Libère-moi": 4357,
    "Loyal (Toi et moi)": 4451,
    "Mes envies": 4362,
    "Mon cœur s'emballe": 4490,
    "Ne m'oublie pas (Coco)": 4491,
    "Nos rêves": 4366,
    "Parce qu'on vient de loin": 4402,
    "Partir là-bas (La Petite Sirène)": 4494,
    "Pleure": 4367,
    "Pour toi (Démo)": 4496,
    "Pour toi (Unplugged)": 4497,
    "Quelqu'un comme toi": 4448,
    "Réponds-moi": 4360,
    "Say Something (French Version)": 4442,
    "Señorita (French Version)": 4140,
    "Smells Like Teen Spirit (Nirvana Cover)": 4500,
    "Tant qu'on le pourra": 4352,
    "Tant qu'on le pourra (Version acoustique)": 4501,
    "Toi sans moi": 4363,
    "Tout ça pour ça": 4449,
    "Tu verras, tu verras": 4502,
    "Vu du ciel": 4368,
}

# Paroles synchronisées LRC officielles récupérées via LRCLIB pour APT. (French Version)
APT_SYNCED_LRC = """[00:00.06] 아파트, 아파트, 아파트, 아파트
[00:03.15] 아파트, 아파트, han, han-han, han-han
[00:06.52] 아파트, 아파트, 아파트, 아파트
[00:09.75] 아파트, 아파트, han, han-han, han-han
[00:13.01] Tu m'embrasses juste là par téléphone, mais
[00:16.28] Moi, j'veux t'embrasser pour de vrai (han-han, han-han)
[00:19.57] Des cœurs, partout, j'veux que tu m'donnes, ouais
[00:22.78] Ce sentiment qui m'fait vibrer, oh-oh, oh
[00:25.85] Tu sens cette folie?
[00:27.51] La soirée commence, maintenant tout est permis
[00:31.53] Moi, j'te veux, bébé, alors rejoins-moi ici
[00:35.01] N'attends pas demain, ce soir j'ai trop envie
[00:38.28] Que tu m'fasses crier oui, yeah
[00:41.09] Pas besoin de réfléchir, viens
[00:42.89] On fait le jeu qu'tu préfères
[00:44.49] Fais tourner la bouteille, l'alcool coule dans mes veines
[00:47.72] Dis tout ce qui t'passe par la tête, garde pas tes secrets
[00:51.03] Je peux tous les écouter, bébé, viens, je t'attends à l'appart
[00:54.38] 아파트, 아파트, 아파트, 아파트
[00:57.65] 아파트, 아파트, han, han-han, han-han
[01:01.04] 아파트, 아파트, 아파트, 아파트
[01:04.10] 아파트, 아파트, han, han-han, han-han
[01:07.50] On fait tourner la bouteille jusqu'à la folie
[01:10.92] Mais ne me fais pas attendre jusqu'à minuit
[01:14.08] T'as toujours mon numéro, appelle cette nuit
[01:17.25] Qu'on s'retrouve enfin, tout près de l'interdit
[01:20.42] Ouais, tu connais la règle du jeu
[01:22.21] Y a plus de limite entre nous deux
[01:23.92] Dis-moi c'que tu veux, j'suis prête pour le feu
[01:26.89] Oh, tu sais qu't'es le seul qui me fait perdre la tête
[01:30.27] Viens juste me rejoindre ce soir, fais pas la bête
[01:33.55] Oh, yeah, pas besoin de réfléchir, viens
[01:35.64] On fait le jeu qu'tu préfères
[01:37.31] Fais tourner la bouteille, l'alcool coule dans mes veines
[01:40.45] Dis tout ce qui t'passe par la tête, garde pas tes secrets
[01:43.80] Je peux tous les écouter, bébé, viens, je t'attends à l'appart
[01:47.18] 아파트, 아파트, 아파트, 아파트
[01:50.26] 아파트, 아파트, han, han-han, han-han
[01:53.78] 아파트, 아파트, 아파트, 아파트
[01:56.84] 아파트, 아파트, han, han-han, han-han
[02:00.28] On danse toute la nuit, on oublie le temps
[02:03.62] Juste toi et moi dans l'appartement
[02:06.85] Personne ne nous regarde, tout est parfait maintenant
[02:10.16] Laisse tomber la garde et viens tout doucement
[02:13.41] Pas besoin de réfléchir, viens
[02:15.16] On fait le jeu qu'tu préfères
[02:16.75] Fais tourner la bouteille, l'alcool coule dans mes veines
[02:20.04] Dis tout ce qui t'passe par la tête, garde pas tes secrets
[02:23.38] Je peux tous les écouter, bébé, viens, je t'attends à l'appart
[02:26.74] 아파트, 아파트, 아파트, 아파트
[02:29.99] 아파트, 아파트, han, han-han, han-han
[02:33.32] 아파트, 아파트, 아파트, 아파트
[02:36.54] 아파트, 아파트, han, han-han, han-han"""


def lrc_to_wiki_lines(lrc_text: str) -> str:
    out = []
    for raw in lrc_text.strip().splitlines():
        m = re.match(r"^(\[\d{2}:\d{2}\.\d{2}\])\s*(.*)$", raw.strip())
        if m:
            out.append(f'<span class="lrc-tag">{m.group(1)}</span> {m.group(2)}<br />')
    return "\n".join(out)


def extract_paroles_body(wt: str) -> str:
    m_div = re.search(r"==\s*Paroles\s*==\s*<div[^>]*>(.*?)</div>", wt, re.DOTALL)
    if m_div:
        body = m_div.group(1)
    elif "== Paroles ==" in wt:
        body = wt.split("== Paroles ==", 1)[1].split("[[Catégorie:", 1)[0].split("== Voir aussi ==", 1)[0]
    else:
        return ""
    body = re.sub(r"<br\s*/?>", "\n", body)
    body = re.sub(r'<span class="lrc-tag">.*?</span>', "", body)
    body = re.sub(r"<[^>]+>", "", body)
    return body.strip()


def clean_song_lines(title: str, lines: List[str]) -> List[str]:
    out = [l.strip() for l in lines if l.strip()]
    if title == "Comme une évidence" and out and "réécrire les paroles" in out[0].lower():
        out = out[1:]
    if title == "Smells Like Teen Spirit (Nirvana Cover)" and out and "☆" in out[0]:
        out = out[1:]
    if title == "Libérée, délivrée (La Reine des Neiges)":
        # Retirer les 4 lignes répétées en trop au tout début avant "L'hiver s'installe doucement dans la nuit"
        if (
            len(out) > 6
            and out[0].lower().startswith("libérée, délivrée")
            and any("l'hiver s'installe" in x.lower() for x in out[:8])
        ):
            idx = next(i for i, x in enumerate(out[:8]) if "l'hiver s'installe" in x.lower())
            out = out[idx:]
    return out


def replace_paroles_section(wt: str, new_div_content: str) -> str:
    if "== Paroles ==" in wt:
        m_div = re.search(r"(==\s*Paroles\s*==\s*<div[^>]*>)(.*?)(</div>)", wt, re.DOTALL)
        if m_div:
            return wt[: m_div.start(2)] + "\n" + new_div_content + "\n" + wt[m_div.end(2) :]
        # Section == Paroles == sans <div>
        m_sec = re.search(r"(==\s*Paroles\s*==)(.*?)(?=\n==|\n\[\[Catégorie:|\Z)", wt, re.DOTALL)
        if m_sec:
            return (
                wt[: m_sec.start()]
                + f'== Paroles ==\n<div class="sarah-lyrics">\n{new_div_content}\n</div>\n'
                + wt[m_sec.end() :]
            )
    cat_match = re.search(r"(\n\[\[Catégorie:)", wt)
    block = f'\n== Paroles ==\n<div class="sarah-lyrics">\n{new_div_content}\n</div>\n'
    if cat_match:
        return wt[: cat_match.start()] + block + wt[cat_match.start() :]
    return wt + "\n" + block


def main():
    dry_run = "--dry-run" in sys.argv
    client = MediaWikiClient(dual_sync=not dry_run)
    if not client.login():
        print("Échec de connexion.")
        sys.exit(1)

    updated = 0

    # 1. Restauration des 47 chansons depuis leurs anciennes révisions propres + LRC
    for title, old_revid in RESTORE_FROM_REVID.items():
        old_wt = client.local.get_revision_wikitext(old_revid)
        if not old_wt:
            print(f"[!] Révision {old_revid} introuvable pour {title}")
            continue
        raw_body = extract_paroles_body(old_wt)
        lines = clean_song_lines(title, raw_body.splitlines())
        if not lines:
            print(f"[!] Aucune ligne extraite pour {title}")
            continue

        # Conserver les timecodes LRC déjà exacts s'ils existaient dans l'ancienne révision
        if '<span class="lrc-tag">' in old_wt and title not in ("Comme une évidence", "Smells Like Teen Spirit (Nirvana Cover)"):
            m_div = re.search(r"==\s*Paroles\s*==\s*<div[^>]*>(.*?)</div>", old_wt, re.DOTALL)
            new_div_content = m_div.group(1).strip() if m_div else "\n".join(generate_fallback_synced_lines(lines, 180)[0])
        else:
            synced, _ = generate_fallback_synced_lines(lines, 180)
            new_div_content = "\n".join(synced)

        if dry_run:
            print(f"[DRY-RUN RESTORE] {title} ({len(lines)} lignes)")
            updated += 1
            continue

        ok = client.safe_update_page(
            title,
            lambda cur, _st, ndc=new_div_content: replace_paroles_section(cur, ndc),
            summary=f"Restauration des paroles vérifiées (rév. {old_revid}) avec timecodes LRC",
        )
        if ok:
            updated += 1
            print(f"✓ Restauré : {title} ({len(lines)} lignes)")

    # 2. Libérée, délivrée (La Reine des Neiges) — suppression des 4 lignes en trop au début
    lib_wt = client.local.get_article_wikitext("Libérée, délivrée (La Reine des Neiges)")
    if lib_wt:
        raw_lib = extract_paroles_body(lib_wt)
        cleaned_lib = clean_song_lines("Libérée, délivrée (La Reine des Neiges)", raw_lib.splitlines())
        synced_lib, _ = generate_fallback_synced_lines(cleaned_lib, 225)
        new_lib_div = "\n".join(synced_lib)
        if not dry_run:
            if client.safe_update_page(
                "Libérée, délivrée (La Reine des Neiges)",
                lambda cur, _st, ndc=new_lib_div: replace_paroles_section(cur, ndc),
                summary="Suppression des 4 lignes de refrain en trop au début + recalage LRC",
            ):
                updated += 1
                print("✓ Corrigé : Libérée, délivrée (La Reine des Neiges)")
        else:
            print("[DRY-RUN] Libérée, délivrée 1ère ligne:", cleaned_lib[0])

    # 3. APT. (French Version) — injection des paroles synchronisées exactes LRCLIB
    apt_div = lrc_to_wiki_lines(APT_SYNCED_LRC)
    if not dry_run:
        if client.safe_update_page(
            "APT. (French Version)",
            lambda cur, _st, ndc=apt_div: replace_paroles_section(cur, ndc),
            summary="Ajout des paroles complètes synchronisées LRC",
        ):
            updated += 1
            print("✓ Mis à jour : APT. (French Version)")

    # 4. Nettoyage Young and Beautiful (French Version) (anglais erroné) & Love the Way You Lie (French Version) (italien erroné)
    for bad_title in ["Young and Beautiful (French Version)", "Love the Way You Lie (French Version)"]:
        placeholder_lines = [
            f"Paroles officielles de {bad_title} interprétée par Sara'h.",
            "(Paroles de l'adaptation française en attente de transcription vérifiée)",
        ]
        synced_ph, _ = generate_fallback_synced_lines(placeholder_lines, 180)
        ndc = "\n".join(synced_ph)
        if not dry_run:
            if client.safe_update_page(
                bad_title,
                lambda cur, _st, content=ndc: replace_paroles_section(cur, content),
                summary="Remplacement de paroles en langue étrangère erronées par mention propre en attente de transcription",
            ):
                updated += 1
                print(f"✓ Nettoyé : {bad_title}")

    print(f"=== Réparation des paroles terminée : {updated} pages traitées ===")


if __name__ == "__main__":
    main()
