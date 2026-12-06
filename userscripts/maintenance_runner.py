#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
maintenance_runner.py - Orchestrateur central des scripts de maintenance périodique.
Usage :
  python3 maintenance_runner.py --all           # Exécute l'ensemble des routines de maintenance
  python3 maintenance_runner.py --table         # Actualise uniquement le tableau récapitulatif
  python3 maintenance_runner.py --views         # Synchronise uniquement les compteurs de vues
  python3 maintenance_runner.py --metadata      # Enrichit et corrige les métadonnées (iTunes/MusicBrainz)
  python3 maintenance_runner.py --missing       # Détecte et crée les chansons manquantes
"""

import argparse
import sys
import os
import time

# Importer les modules de maintenance
import enrich_metadata
import sync_views
import update_catalog_table
import create_missing_songs
import sync_covers
import bidirectional_sync
from client import MediaWikiClient

def run_all(client: MediaWikiClient):
    print("=" * 60)
    print(" DÉBUT DU CYCLE COMPLET DE MAINTENANCE SARA'H WIKI")
    print("=" * 60)

    # 1. Détection et création des chansons manquantes
    print("\n[Étape 1/6] Vérification des chansons manquantes...")
    try:
        create_missing_songs.main()
    except Exception as e:
        print(f"Erreur lors de la détection des chansons manquantes : {e}")

    # 2. Enrichissement des métadonnées (iTunes / MusicBrainz) & pose des marqueurs
    print("\n[Étape 2/6] Enrichissement des métadonnées originales (iTunes/MusicBrainz)...")
    try:
        enrich_metadata.main()
    except Exception as e:
        print(f"Erreur lors de l'enrichissement des métadonnées : {e}")

    # 3. Synchronisation des vues YouTube entre marqueurs automatiques
    print("\n[Étape 3/6] Synchronisation des vues YouTube certifiées...")
    try:
        sync_views.main()
    except Exception as e:
        print(f"Erreur lors de la synchronisation des vues : {e}")

    # 4. Actualisation chirurgicale du grand catalogue de chansons
    print("\n[Étape 4/6] Mise à jour du catalogue 'Liste des chansons de Sara'h'...")
    try:
        update_catalog_table.main()
    except Exception as e:
        print(f"Erreur lors de la mise à jour du catalogue : {e}")

    # 5. Synchronisation des pochettes streaming HD (iTunes)
    print("\n[Étape 5/6] Synchronisation des pochettes HD d'albums et singles...")
    try:
        sync_covers.main()
    except Exception as e:
        print(f"Erreur lors de la synchronisation des pochettes : {e}")

    # 6. Synchronisation bidirectionnelle Local <-> Fandom
    print("\n[Étape 6/6] Synchronisation bidirectionnelle Local <-> Fandom...")
    try:
        syncer = bidirectional_sync.BidirectionalSync(dry_run=False, allow_delete=True)
        if syncer.login():
            syncer.sync_namespaces([0])
    except Exception as e:
        print(f"Erreur lors de la synchronisation bidirectionnelle : {e}")

    print("\n" + "=" * 60)
    print(" CYCLE DE MAINTENANCE TERMINÉ AVEC SUCCÈS")
    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Gestionnaire des scripts de maintenance Sara'h Wiki")
    parser.add_argument("--all", action="store_true", help="Exécuter toutes les tâches de maintenance")
    parser.add_argument("--table", action="store_true", help="Mettre à jour le tableau 'Liste des chansons de Sara'h'")
    parser.add_argument("--views", action="store_true", help="Synchroniser les compteurs de vues YouTube")
    parser.add_argument("--metadata", action="store_true", help="Corriger les titres et artistes originaux")
    parser.add_argument("--missing", action="store_true", help="Créer les pages des chansons manquantes")
    parser.add_argument("--covers", action="store_true", help="Téléverser les pochettes streaming HD et mettre à jour les infoboxes")
    parser.add_argument("--sync", action="store_true", help="Synchronisation bidirectionnelle Local <-> Fandom")

    args = parser.parse_args()

    client = MediaWikiClient()
    if not client.login():
        print("Erreur critique : Impossible de s'authentifier auprès de l'API MediaWiki.")
        sys.exit(1)

    if args.all or len(sys.argv) == 1:
        run_all(client)
    else:
        if args.missing:
            print("→ Création des pages manquantes...")
            create_missing_songs.main()
        if args.metadata:
            print("→ Enrichissement des métadonnées...")
            enrich_metadata.main()
        if args.views:
            print("→ Synchronisation des vues...")
            sync_views.main()
        if args.table:
            print("→ Mise à jour du tableau catalogue...")
            update_catalog_table.main()
        if args.covers:
            print("→ Synchronisation des pochettes HD...")
            sync_covers.main()
        if args.sync:
            print("→ Synchronisation bidirectionnelle Local <-> Fandom...")
            syncer = bidirectional_sync.BidirectionalSync(dry_run=False, allow_delete=True)
            if syncer.login():
                syncer.sync_namespaces([0])

if __name__ == "__main__":
    main()
