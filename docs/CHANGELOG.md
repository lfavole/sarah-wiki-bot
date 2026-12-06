# Journal des opérations (CHANGELOG)

> **Règle du projet** : Toute intervention sur le code, les scripts, les données ou les pages des wikis doit être consignée ici avec sa date, les fichiers/pages concernés et les vérifications effectuées.

---

## 2026-12-05 — Nettoyage, verrouillage optimiste et documentation modulaire

### 1. Grand ménage du dépôt
- Suppression de 184+ fichiers obsolètes, scripts de migration ponctuels, dumps intermédiaires et dossiers temporaires (`tmp_images/`, `public/`, `__pycache__/`, et un ancien artefact erroné `app/applet/update_catalog_page.py`).
- Conservation exclusive de l'application embed (`index.html`, `server.mjs`, `package.json`), des données de référence (`*.json`, `archive_2012.html`, `cache/`), et des scripts de maintenance actifs (`userscripts/`, `scripts/`, `update_accueil_calendar.py`, `update_views_cache.py`).

### 2. Verrouillage optimiste, détection de dérive & fusion 3-voies
- **`userscripts/client.py`** :
  - Ajout de `three_way_merge(base_text, remote_text, our_text)` basé sur `difflib.SequenceMatcher` (fusionne les modifications non chevauchantes et annule sans écraser en cas de conflit sur les mêmes lignes).
  - Ajout de `get_page_state(title)` (`revid`, `sha1`, `timestamp`, `curtimestamp`, `text`) et `get_revision_wikitext(revid)`.
  - Renforcement de `create_or_edit_page` : vérification préalable (`expected_revid`, `expected_sha1`, `base_text`), envoi systématique des verrous atomiques MediaWiki `basetimestamp` et `starttimestamp`, rebasage de `base_text` après résolution pré-écriture, support `create_only` (`createonly=1`), et boucle de résolution `editconflict` (`max_conflict_retries=3`).
  - Ajout de `safe_update_page(title, transform_fn, summary)` et sécurisation de `edit_between_markers(...)` pour recalculer les éditions sur la dernière révision en cas de concurrence.
- **`userscripts/bidirectional_sync.py`** :
  - Stockage de `local_revid` et `fandom_revid` dans `userscripts/sync_index.json` pour retrouver l'ancêtre commun lors d'une modification simultanée des deux wikis (`MERGE_CONCURRENT`).
  - Vérification du `revid` de destination juste avant chaque propagation et envoi de `basetimestamp`/`starttimestamp`/`create_only`.
- **Scripts de maintenance mis à niveau** :
  - `userscripts/sync_views.py`, `userscripts/enrich_metadata.py`, `userscripts/sync_covers.py`, `userscripts/sync_lyrics_batch.py`, `userscripts/update_catalog_table.py`, `userscripts/create_missing_songs.py` migrés vers `safe_update_page` / `create_only=True`.
  - Restauration de `new_div_content` et du mode `--dry-run` dans `userscripts/sync_lyrics_batch.py`.
  - Migration de `update_views_cache.py`, `scripts/verify_youtube_songs.py`, `scripts/sync_youtube_videos.py`, `scripts/audit_wiki_integrity.py` vers le client unifié `userscripts/client.py` (suppression des clients legacy sans verrouillage).
  - `update_accueil_calendar.py` passe `base_text`, `expected_revid`, `expected_sha1` sur toutes les écritures.

### 3. Création de la documentation modulaire & Vérifications
- Création de `AGENTS.md` à la racine et découpage détaillé dans `docs/ARCHITECTURE.md`, `docs/SCRIPTS.md`, `docs/CONFLICT_AND_SYNC.md`, `docs/DATA_SCHEMA.md` et `docs/CHANGELOG.md`.
- Alignement de `scripts/README.md` avec `docs/SCRIPTS.md`.
- **Vérifications exécutées** :
  - `py_compile` validé sur l'ensemble des scripts Python.
  - Tests unitaires validés (`three_way_merge`, dérive `revid`/`sha1` + `editconflict` en vol avec fusion 3-voies multi-passes, recomputation `safe_update_page`, et annulation sûre en cas de chevauchement).
  - `bidirectional_sync.py --init-index --namespaces 0` & `--dry-run --namespaces 0` : `Local=387`, `Fandom=387`, 0 action en attente.

---

## Rappel des étapes précédentes de la session (Wiki & Embed)
- **Corrections factuelles & Wayback Machine (Local + Fandom)** :
  - Correction sur `Princess Sarah` : nom initial de la chaîne (`sarahageali`, créée le 22 avril 2010), dates/statuts 2010–2011 (`Juste une photo de moi`, `Tant qu'on le pourra`, `Danser avec toi`, `Libère-moi`, `Juste un rêve`, `Je me bats`, `Réponds-moi`), sortie de *La Force d'y croire* (juillet 2014 chez Twin Music), chiffres vérifiés de `Celui` et campagne My Major Company `PRINCESSARAH`, ajout des 13 titres historiques manquants.
  - Mises à jour de `Sara'h` (label Twin Music / Universal, sorties 2026 *Avec elle (avec lui)* et *Chaque pas*, origines Avignon/Liban, studio Vicoustic, passage *N'oubliez pas les paroles !* du 11 nov. 2026) et `Nico Staf` (Studios de la Grande Armée, Larrabee, Miscendo Studio, R.M.F., Stafinvest).
  - Création/mise à jour de `Archives Wayback Machine`, modularisation du calendrier Accueil (`Modèle:Calendrier des sorties`, `Modèle:Dernières sorties`, années 2011 et 2013, pluriel `1 titre`).
- **Pochettes streaming HD & synchronisation Fandom** :
  - Récupération iTunes >= 1200×1200 px et injection `| cover = ...` sur les fiches éligibles.
  - Synchronisation intégrale des 387 pages du namespace 0 (`Local Wantedfiles = 0`), déploiement de `MediaWiki:ImportJS` (`dev:LinkPreview/code.js`).
- **Application Embed** :
  - Remplacement de la stack React/Vite/Tailwind par `index.html` + `server.mjs` natif Node.js sur le port 3000.

## 2026-12-05 (Suite) — Séparation des champs Vidéo, Clip, YouTube Music et Archive/Reupload dans l'Infobox
- **Modèle:Infobox Chanson & Modèle:Infobox Song** :
  - Ajout de 3 champs distincts dans le modèle d'infobox et les scripts de rendu :
    - `youtube_clip` / `clip_officiel` (Clip officiel - 🎬)
    - `youtube_music` / `musique_youtube` (YouTube Music / Audio officiel - 🎵, toujours renseigné)
    - `reupload_link` / `lien_reupload` / `archive_link` (Archive / Reupload pour les chansons supprimées - 📦)
  - Déploiement et mise à jour réussis de `Modèle:Infobox Chanson` et `Modèle:Infobox Song` sur le Wiki local (`sarah-wiki.lfavole.fr`) et sur Fandom (`sarah.fandom.com/fr`).
  - Validation complète du rendu sur les pages de chansons (ex: *Brisé*).
## 2026-12-05 (Suite 2) — Enrichissement de la page Impar et vérification du calendrier multi-sorties
- **Enrichissement de la page `Impar`** :
  - Ajout d'informations biographiques détaillées, style musical (Pop, R&B, Urbain), contexte du duo *Avec elle (avec lui)* (27 novembre 2026 chez R.M.F., co-composé avec Nico Staf et Trackstorm, enregistré au Miscendo Studio et clip tourné au Château de Nandy).
  - Synchronisation réussie sur le Wiki local et Fandom.
- **Calendrier de la page d'accueil** :
  - Vérification et mise à jour du générateur de calendrier (`update_accueil_calendar.py`) gérant les journées à plusieurs sorties via des tiroirs interactifs pliants (`mw-collapsible`).
  - Déploiement réussi sur les deux wikis.
## 2026-12-05 (Suite 3) — Vérification et correction des feuilles de style et de la mise en page
- **Feuilles de style MediaWiki (Common.css)** :
  - Vérification et redéploiement des règles CSS pour les infoboxes, les blocs de paroles (`.sarah-lyrics`) et les éléments de mise en page sur le Wiki local et Fandom.
- **Vérifications finales** :
  - `compile_applet` et `lint_applet` exécutés avec succès.

---

## 2026-12-06 — Réparation complète post-régressions, séparation liens audio/vidéo, restauration paroles & nettoyage dépôt

### 1. Diagnostic et correction de la régression CSS / Infobox
- **Cause identifiée sur `Accueil` / `Wiki Sara'h`** : lors de `rev=4508`, `MediaWiki:Common.css` avait été écrasé par la seule palette `Fandomdesktop.css`, effaçant `.accueil-hero` (`padding: 2em; text-align: center`), `.accueil-grid`, `.accueil-cal-*`, `.infobox-chanson*`, `.sarah-lyrics` et `.lrc-tag`.
- **`userscripts/setup_common_css.py`** : redéploiement complet du CSS fusionné sur Local (`MediaWiki:Common.css` : 21 280 o) et Fandom (`MediaWiki:Common.css` : 14 440 o + `MediaWiki:Fandomdesktop.css` : 6 838 o).
- **`update_infobox_template.py`** : restauration de `Modèle:Infobox Chanson` et redirection `Modèle:Infobox Song` (parité stricte Local ↔ Fandom).

### 2. Séparation `youtube_clip`, `youtube_music` et `reupload_link` (`300/300` chansons)
- **`userscripts/update_song_links.py`** : exécuté sans échec sur 300 fiches :
  - `youtube_clip` : 239 clips officiels actifs (exclusion des audios seuls et liens Wayback).
  - `youtube_music` : **300/300** fiches renseignées (`0` manquante), priorité aux 60 pistes audio `Sara'h - Topic`.
  - `reupload_link` : 54 fiches supprimées/archivées dotées de reuploads YouTube vérifiés et/ou d'archives Wayback Machine.
- **`scripts/verify_youtube_songs.py` & `userscripts/create_missing_songs.py`** : mis à jour pour générer `{{Infobox Chanson}}` avec `youtube_clip` / `youtube_music` sans styles inline.

### 3. Restauration, nettoyage & horodatage LRC de toutes les paroles
- Assainissement de `master_lyrics.json` (90 entrées saines) et `lyrics_paroles_net.json` (80 entrées saines) ; retrait de l'erreur JS `paroles.net` (`addEventListener`) et des textes non conformes.
- **`userscripts/repair_all_lyrics.py`** (`51` pages) : restauration des 47 chansons écrasées depuis l'historique pré-`2026-12-05T19:00Z`, suppression des 4 lignes en trop au début de `Libérée, délivrée (La Reine des Neiges)`, injection LRC vérifiée sur `APT. (French Version)`, nettoyage de `Comme une évidence`, `Smells Like Teen Spirit (Nirvana Cover)`, `Young and Beautiful (French Version)` et `Love the Way You Lie (French Version)`.
- **`userscripts/ensure_all_lyrics.py`** (`300` chansons scannées, `25` mises à jour dont `Celui (Réponse à Colonel Reyel)` et `Love Yourself (French Version)`) : audit global à **0** fiche sans `== Paroles ==`, **0** fiche sans `<span class="lrc-tag">`, **0** résidu spam/JS.

### 4. `Impar`, calendrier multi-sorties et tableau catalogue
- **`Impar`** : biographie vérifiée ajoutée (Paris 12e / Champigny-sur-Marne, *Almighty Music*, *Stan Smith*, discographie, *Avec elle (avec lui)*).
- **`update_accueil_calendar.py`** : fusion des dates du wiki live (`2026-12-04` affiche les 4 titres de *Mon Noël 2* dans le tiroir, plus *Mes envies* et *Celui*) et ajout du lien `[[Impar]]`.
- **`userscripts/update_catalog_table.py`** : correction de `extract_views_number()` (cumul exact `1 162 100 400 vues` sur `300` œuvres au lieu de `7 179 994 868 803 421 vues`) et agrégation des 4 types de liens (`🎬 Clip`, `🎵 YouTube Music`, `📦 Reupload`, `🏛️ Wayback Machine`).

### 5. Nettoyage du dépôt, fiches `docs/taches/` & vérifications
- Suppression des 182 fichiers/dossiers résiduels ; création de l'historique complet dans `docs/taches/` (`2026-09-01` à `2026-12-06`).
- `bidirectional_sync.py --namespaces 0` : `Local=387, Fandom=387`, `0` différence restante.
- `action=parse` validé sur `Accueil`, `Wiki Sara'h`, `Impar`, `Liste des chansons de Sara'h` et fiches témoins ; `py_compile`, `npm run build` (`compile_applet`) et `npm run lint` (`lint_applet`) validés.

---

## 2026-12-06 (Suite) — Déploiement de l'agent IA autonome (GitHub Issues), workflows et gestion GITHUB_PAT

### 1. Agent autonome piloté par GitHub Issues (`wiki_issue_agent.py`)
- Intégration de `smolagents` via `ToolCallingAgent` (remplaçant `CodeAgent` pour éviter les erreurs `MALFORMED_FUNCTION_CALL` avec Gemini 4 Hydrogen) avec fallback multi-modèles (`gemini-4-hydrogen`, `qwen3.8-27b`, `openrouter/free`).
- Configuration de `LiteLLMModel` avec `timeout=45` et `num_retries=0` pour prévenir tout gel ou attente de réessais silencieux sur les quotas TPM (Groq).
- Définition d'outils dédiés : `read_page`, `save_page` (verrouillage optimiste), `run` (bash), `read_file`, `bg_task`, `check_bg`, `sleep`, `wait_pid`, `post_comment`, `create_issue`, `close_issue`, `commit_and_push`.
- Attributions git dynamiques selon le fournisseur IA (Gemini Agent, Groq Agent, OpenRouter Agent).

### 2. Support de la variable `GITHUB_PAT` pour contribution directe
- Ajout de la Règle 6 dans `AGENTS.md` : spécification de `GITHUB_PAT` pour les actions directes sur le dépôt (push, API GitHub).
- Prise en charge dans `wiki_issue_agent.py` (`GITHUB_PAT` prioritaire sur `GITHUB_TOKEN`).
- Déclaration de `GITHUB_PAT` et `GITHUB_REPOSITORY` dans `.env.example` et `.env`.

### 3. Workflows GitHub Actions
- Mise en conformité de `.github/workflows/agent_wiki.yml` : sélection d'issues réactives et cron, prise en charge WireGuard VPN pour le trafic sortant, transmission sécurisée des variables d'environnement (`GITHUB_PAT`, `GITHUB_TOKEN`).
- Correction de syntaxe sur l'étape de clôture/rapport : imbrication obligatoire du code JavaScript sous `with: script:` pour l'action `actions/github-script@v7`.

