# Scripts de Maintenance Périodique — Wiki Officiel Sara'h

Ce dossier `scripts/` regroupe des utilitaires complémentaires de maintenance.  
> **Documentation complète & runbook principal :** voir [../AGENTS.md](../AGENTS.md) et [../docs/SCRIPTS.md](../docs/SCRIPTS.md).

Tous les scripts ci-dessous utilisent le client unifié `userscripts/client.py` (verrouillage optimiste `basetimestamp`/`starttimestamp`, vérification `revid`/`sha1` et fusion en cas de conflit, synchronisation Local + Fandom).

---

## 1. `scripts/update_views.py` (délègue à `update_views_cache.py`)
Met à jour les compteurs de vues YouTube réels depuis YouTube, actualise `cache/articles_views_cache.json`, les infoboxes, le compteur du catalogue et `Modèle:Calendrier des sorties`.

```bash
python3 scripts/update_views.py
python3 scripts/update_views.py --limit 10
python3 scripts/update_views.py --refresh-cache
python3 scripts/update_views.py --dry-run
```

## 2. `scripts/sync_youtube_videos.py`
Détecte les nouvelles chansons dans `canonical_songs_ready.json` absentes du wiki et téléverse leur miniature YouTube 16:9 (`maxresdefault`/`hqdefault`) sur les deux wikis.

```bash
python3 scripts/sync_youtube_videos.py --dry-run
python3 scripts/sync_youtube_videos.py
```

## 3. `scripts/verify_youtube_songs.py`
Audite les vidéos YouTube, téléverse les miniatures manquantes et met à jour/crée les fiches via `safe_update_page`.

```bash
python3 scripts/verify_youtube_songs.py --check-new
python3 scripts/verify_youtube_songs.py --verify-all
python3 scripts/verify_youtube_songs.py --limit 20
```

## 4. `scripts/audit_wiki_integrity.py`
Audite les boucles/doubles redirections et les modèles critiques (`--fix` répare les doubles redirections via `safe_update_page`).

```bash
python3 scripts/audit_wiki_integrity.py
python3 scripts/audit_wiki_integrity.py --fix
```
