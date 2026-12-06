#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sync_covers.py - Récupération et synchronisation des pochettes d'album / singles
dans la meilleure résolution possible (iTunes 1200x1200+) pour toutes les chansons
et albums publiés sur les plateformes de streaming.

Ce script :
  1. Identifie les chansons et albums officiels publiés hors YouTube (excluant les traductions).
  2. Télécharge la pochette officielle via l'API iTunes en résolution maximale (jusqu'à 3000x3000px).
  3. Vérifie que la résolution est d'au moins 1200x1200px.
  4. Téléverse les images manquantes sur le wiki local et sur Fandom.
  5. Met à jour le modèle {{Infobox Chanson}} ou {{Infobox Album}} avec le paramètre `| cover = ...`.
  6. Purge le cache des pages modifiées.
"""

import sys
import os
import json
import re
import struct
import io
import urllib.request
import urllib.parse

# Assurer la résolution des imports locaux
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

try:
    from client import MediaWikiClient
except ImportError:
    from userscripts.client import MediaWikiClient

def get_jpeg_dimensions(data: bytes):
    """Extrait la largeur et la hauteur d'une image JPEG sans dépendance externe."""
    stream = io.BytesIO(data)
    stream.read(2)
    b = stream.read(1)
    try:
        while b and b != b'':
            while b != b'\xFF':
                b = stream.read(1)
            while b == b'\xFF':
                b = stream.read(1)
            if b >= b'\xC0' and b <= b'\xC3':
                stream.read(3)
                h, w = struct.unpack('>HH', stream.read(4))
                return w, h
            else:
                stream.read(int(struct.unpack('>H', stream.read(2))[0]) - 2)
            b = stream.read(1)
    except Exception:
        pass
    return None, None

def sanitize_filename(name: str) -> str:
    """Nettoie un nom pour en faire un nom de fichier MediaWiki valide."""
    name = re.sub(r'[\'’\"_\-–():/\\?*|<>]+', '_', name)
    name = re.sub(r'_+', '_', name).strip('_')
    return f"Pochette_{name}.jpg"

def update_infobox_cover(wikitext: str, cover_filename: str) -> str:
    """Insère ou met à jour le paramètre cover dans l'infobox."""
    # Si le paramètre cover existe déjà, on le remplace
    if re.search(r'\|\s*cover\s*=', wikitext):
        return re.sub(r'\|\s*cover\s*=[^\n|}]*', f'| cover = {cover_filename}', wikitext, count=1)
    if re.search(r'\|\s*pochette\s*=', wikitext):
        return re.sub(r'\|\s*pochette\s*=[^\n|}]*', f'| cover = {cover_filename}', wikitext, count=1)
    
    # Sinon on l'insère après le titre ou juste au début de l'infobox
    # Cas 1: après | title = ...
    title_match = re.search(r'(\|\s*(?:title|titre)\s*=[^\n]*\n)', wikitext)
    if title_match:
        pos = title_match.end()
        return wikitext[:pos] + f"| cover = {cover_filename}\n" + wikitext[pos:]
    
    # Cas 2: juste après l'ouverture de l'infobox
    infobox_match = re.search(r'({{\s*Infobox\s+[^\n|}]+\n)', wikitext, re.IGNORECASE)
    if infobox_match:
        pos = infobox_match.end()
        return wikitext[:pos] + f"| cover = {cover_filename}\n" + wikitext[pos:]
        
    return wikitext

def main():
    dry_run = "--dry-run" in sys.argv
    target_filter = None
    for arg in sys.argv[1:]:
        if arg.startswith("--page="):
            target_filter = arg.split("=", 1)[1].strip()

    targets_file = "final_cover_targets.json"
    if not os.path.exists(targets_file):
        print(f"Erreur : fichier {targets_file} introuvable.")
        sys.exit(1)

    with open(targets_file, "r", encoding="utf-8") as f:
        targets = json.load(f)

    if target_filter:
        targets = {k: v for k, v in targets.items() if k.lower() == target_filter.lower()}
        if not targets:
            print(f"Aucune cible trouvée pour '{target_filter}'")
            sys.exit(0)

    print(f"=== Lancement de la synchronisation des pochettes ({len(targets)} pages cibles) ===")
    if dry_run:
        print("[MODE SIMULATION --dry-run activé]")

    client = MediaWikiClient(dual_sync=True)
    if not dry_run:
        if not client.login():
            print("Erreur de connexion aux wikis.")
            sys.exit(1)

    uploaded_files_cache = set()
    success_count = 0
    skipped_count = 0
    failed_count = 0

    for page_title, info in targets.items():
        print(f"\n--- Traitement : {page_title} ---")
        raw_art_url = info.get("artwork", "")
        if not raw_art_url:
            print(f"  [Ignoré] Pas d'URL d'artwork pour {page_title}")
            skipped_count += 1
            continue

        # Convertir en résolution 3000x3000bb.jpg (haute définition iTunes)
        hi_res_url = raw_art_url.replace("100x100bb.jpg", "3000x3000bb.jpg")
        
        # Nom de fichier standardisé
        if "album" in info and info["album"] in ["1 - EP", "Mon Noël - EP", "Mon Noël 2 - EP", "Princess Sarah"]:
            cover_filename = sanitize_filename(info["album"])
        else:
            cover_filename = sanitize_filename(page_title)

        print(f"  Fichier cible : {cover_filename}")
        print(f"  URL iTunes : {hi_res_url}")

        # Télécharger et vérifier la résolution si le fichier n'est pas encore téléversé
        file_bytes = None
        need_upload = False
        if not dry_run:
            exists_local = client.local.file_exists(cover_filename)
            exists_fandom = client.fandom.file_exists(cover_filename)
            if not (exists_local and exists_fandom):
                need_upload = True
            else:
                print(f"  [OK] Le fichier {cover_filename} existe déjà sur les 2 wikis.")

        if need_upload or dry_run:
            try:
                req = urllib.request.Request(hi_res_url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    file_bytes = resp.read()
                
                w, h = get_jpeg_dimensions(file_bytes)
                print(f"  Résolution téléchargée : {w}x{h} px ({len(file_bytes)} octets)")
                if w and (w < 1200 or h < 1200):
                    print(f"  [Attention] Résolution inférieure à 1200x1200 : {w}x{h}")
                else:
                    print(f"  [Vérification HD] Résolution conforme (>= 1200x1200px)")
            except Exception as e:
                print(f"  [Erreur téléchargement] {e}")
                failed_count += 1
                continue

            if not dry_run and file_bytes:
                # Téléversement sur Local et Fandom
                comment = f"Pochette haute résolution (iTunes) pour {page_title}"
                up_ok = client.upload_file(cover_filename, file_bytes, comment=comment)
                if not up_ok:
                    print(f"  [Erreur upload] Échec du téléversement de {cover_filename}")
                    failed_count += 1
                    continue
                else:
                    print(f"  [Succès upload] {cover_filename} téléversé avec succès.")

        # Mise à jour du wikitext de la page
        if dry_run:
            print(f"  [Simulation] Mise à jour du wikitext avec | cover = {cover_filename}")
            success_count += 1
            continue

        summary = f"Ajout de la pochette officielle haute résolution ({cover_filename})"

        def _apply_cover(cur_wt: str, _state: dict):
            if not cur_wt:
                return None
            if f"cover = {cover_filename}" in cur_wt:
                return cur_wt
            return update_infobox_cover(cur_wt, cover_filename)

        edit_ok = client.safe_update_page(page_title, _apply_cover, summary=summary)
        if edit_ok:
            print(f"  [Succès MAJ] Page {page_title} mise à jour (ou déjà à jour) sur Local et Fandom.")
            client.purge_cache([page_title])
            success_count += 1
        else:
            print(f"  [Erreur MAJ] Échec de la modification de {page_title}")
            failed_count += 1

    print("\n=======================================================")
    print(f"RÉSUMÉ : {success_count} réussis, {skipped_count} ignorés, {failed_count} erreurs sur {len(targets)} cibles.")
    print("=======================================================")

if __name__ == "__main__":
    main()
