# Guide des scripts de maintenance & Runbook d'exploitation

Tous les scripts ci-dessous utilisent `userscripts/client.py` (verrouillage optimiste `basetimestamp`/`starttimestamp`, vérification de révision/SHA1, fusion en cas de conflit, et purge automatique `action=purge` avec `forcelinkupdate=1` en User-Agent bureau et mobile sur le Wiki local pour invalider le cache statique `mod_rewrite`). Ils doivent être exécutés depuis la racine du projet.

---

## 1. Tableau récapitulatif des opérations périodiques

| Tâche | Commande précise | Fréquence recommandée | Impact sur les wikis |
| :--- | :--- | :--- | :--- |
| **Maintenance complète** | `python3 userscripts/maintenance_runner.py --all` | Hebdomadaire | Crée manquantes, enrichit métadonnées, maj vues, catalogue, pochettes HD, puis sync Local ↔ Fandom |
| **Mise à jour des vues (via cache live YouTube)** | `python3 scripts/update_views.py` | Quotidienne (cron) | Interroge YouTube en direct, met à jour `cache/articles_views_cache.json`, infoboxes, catalogue & compteur calendrier |
| **Mise à jour des vues (via `all_views_cache.json`)** | `python3 userscripts/maintenance_runner.py --views` | Quotidienne / ponctuelle | Met à jour les vues entre `AUTO_VIEWS_START/END` sur Local & Fandom |
| **Synchronisation bidirectionnelle (simulation)** | `python3 userscripts/bidirectional_sync.py --dry-run --namespaces 0,10` | Avant toute sync manuelle | Affiche créations, propagations, fusions 3-voies et suppressions prévues sans rien modifier |
| **Synchronisation bidirectionnelle (exécution)** | `python3 userscripts/bidirectional_sync.py --namespaces 0,10` | Après édition humaine ou script | Synchronise articles (ns 0) et modèles (ns 10) avec fusion 3-voies et propagation des suppressions |
| **Synchronisation des pochettes HD** | `python3 userscripts/maintenance_runner.py --covers` | Lors de nouvelles sorties streaming | Télécharge pochettes iTunes (>=1200x1200), téléverse sur les 2 wikis, met à jour `| cover = ...` |
| **Actualisation du calendrier Accueil** | `python3 update_accueil_calendar.py` | À chaque nouvelle sortie | Régénère `Modèle:Calendrier des sorties`, `Modèle:Dernières sorties` et `Accueil` sur les 2 wikis |
| **Actualisation du grand tableau catalogue** | `python3 userscripts/maintenance_runner.py --table` | Après ajout/modif de chansons | Reconstruit le tableau de `Liste des chansons de Sara'h` entre marqueurs `AUTO_SECTION` |
| **Audit d'intégrité technique** | `python3 scripts/audit_wiki_integrity.py --fix` | Mensuelle | Détecte/répare doubles redirections et vérifie la présence des modèles/catégories |
| **Audit vidéos & miniatures YouTube** | `python3 scripts/verify_youtube_songs.py --check-new` | À chaque nouvelle vidéo | Téléverse les miniatures `maxresdefault`/`hqdefault` manquantes et crée les fiches absentes (supporte aussi `--add-video <URL/ID>` pour les vidéos non répertoriées) |

---

## 2. Détail des scripts `userscripts/`

### `userscripts/maintenance_runner.py`
Orchestrateur unifié. Options combinables :
- `--all` : enchaîne les 6 étapes (`missing` → `metadata` → `views` → `table` → `covers` → `sync`).
- `--missing` : appelle `create_missing_songs.main()`.
- `--metadata` : appelle `enrich_metadata.main()`.
- `--views` : appelle `sync_views.main()`.
- `--table` : appelle `update_catalog_table.main()`.
- `--covers` : appelle `sync_covers.main()`.
- `--sync` : exécute `BidirectionalSync(dry_run=False, allow_delete=True).sync_namespaces([0])`.

### `userscripts/bidirectional_sync.py`
Synchronisation bidirectionnelle complète basée sur `userscripts/sync_index.json` :
- `--init-index` : reconstruit `sync_index.json` depuis l'état live des deux wikis sans modifier aucune page.
- `--dry-run` : affiche le plan d'actions (`COPY_LOCAL_TO_FANDOM`, `COPY_FANDOM_TO_LOCAL`, `MERGE_CONCURRENT`, `DELETE_LOCAL`, `DELETE_FANDOM`, `CLEAN_INDEX`).
- `--namespaces 0,10` : espaces de noms à synchroniser (défaut `0`, ajouter `10` pour les modèles).
- `--page "<Titre>"` : limite l'exécution à une page précise.
- `--no-delete` : désactive la propagation des suppressions.
- `--conflict {merge_then_newest,merge_only,abort,local,fandom}` : stratégie si la fusion 3-voies rencontre un chevauchement exact sur les mêmes lignes (défaut : `merge_then_newest`).

### `userscripts/sync_covers.py`
- Lit `final_cover_targets.json` (chansons/albums publiés hors YouTube, excluant les traductions non distribuées en streaming).
- Récupère l'image iTunes en résolution maximale (`3000x3000bb.jpg`), vérifie les dimensions JPEG (>= 1200×1200 px).
- Téléverse `Pochette_<Titre>.jpg` si absent sur Local ou Fandom, puis injecte `| cover = ...` via `safe_update_page` et purge le cache.
- Options : `--dry-run`, `--page="<Titre>"`.

### `userscripts/sync_lyrics_batch.py`
- Récupère les sous-titres horodatés YouTube (YTPTube / TimedText) et aligne les paroles existantes de la section `== Paroles ==` au format `<span class="lrc-tag">[mm:ss.xx]</span>` sans `<br />` en fin de strophe si le ratio de correspondance >= 40%. Contient également un contournement IPv4 explicite (`socket.AF_INET`) pour `ytdl.lfavole.fr` afin d'éviter les blocages TLS IPv6.
- Usage : `python3 userscripts/sync_lyrics_batch.py "<Titre>" "<videoId>" [--dry-run] [--force]`.

### `userscripts/ocr_youtube_lyrics.py` & `userscripts/clean_and_apply_ocr_lyrics.py`
- `ocr_youtube_lyrics.py` : extrait par lots les frames vidéo via `yt-dlp` + `ffmpeg` et exécute l'OCR Tesseract (`fra+eng`) tout en capturant les sous-titres YouTube disponibles ; enregistre le résultat brut dans `cache/ocr_lyrics_results.json` (conçu pour tourner sous tunnel WireGuard via `.github/workflows/ocr_lyrics_vpn.yml`, options `--limit=N`, `--offset=N`, `--fps=...`, `--workers=N`).
- `clean_and_apply_ocr_lyrics.py` : normalise les captures OCR (complétées par les sous-titres YouTube, l'audio MP3 archivé sur YTPTube et les éventuelles références textuelles externes) via Gemini (`gemini-2.5-flash` / `gemini-3-flash-preview` / `gemini-flash-latest`), sauvegarde dans `cache/ocr_lyrics_cleaned.json` et applique sur les deux wikis via `safe_update_page` (`--apply`, `--include-caps-only`, `--workers=N`, `--refresh`, `--titles=A||B`).

### `userscripts/transcribe_missing_mp3_lyrics.py`
- Pour les chansons encore sans paroles, récupère l'audio MP3 via YTPTube, `yt-dlp -x --audio-format mp3` ou les archives vidéo `wayback-fakeurl.archive.org`, découpe en segments courts et envoie à Gemini pour transcription horodatée avant publication (`--apply`, ou simulation sans arguments).

### `userscripts/normalize_lyrics_stanzas.py`
- Restructure et normalise les strophes et refrains des chansons du wiki en insérant des sauts de paragraphe `\n\n` entre strophes et en reliant les vers intra-strophe par `<br />`.
- Analyse les chansons ayant des strophes fragmentées (chaque vers isolé) ou au contraire compactées en 1 à 4 blocs massifs sans séparation de refrain.
- Découpe en strophes logiques via Gemini avec validation mathématique de la couverture `[1..N]` et assertion stricte d'invariance des vers (aucun mot, caractère ou tag LRC modifié).
- Options : `--dry-run`, `--limit=N`, `--titles="Titre 1,Titre 2"`.


### `userscripts/normalize_lyrics_spacing.py`
- Normalise tous les blocs `<div class="sarah-lyrics">` sur les deux wikis : supprime les lignes vides et `<br />` en début/fin ou avant un saut de strophe, et insère une ligne vide autour du refrain dans les textes compacts (`--dry-run`, `--offset=N`, `--limit=N`).

### `userscripts/audit_lyrics_captions.py`
- Audite en parallèle (`yt-dlp --dump-single-json`) la cohérence entre les paroles du wiki et les sous-titres YouTube (manuels ou automatiques) et enregistre `mismatches`, `warnings` (`< 0.72`) et `checked_songs` dans `cache/lyrics_captions_audit.json` (mode `--dump-vids=ID1,ID2` disponible pour extraction ciblée via `.github/workflows/audit_lyrics_vpn.yml`).

### `userscripts/sync_photos.py`
- Compare les fichiers (`ns=6`) présents sur le Wiki local et Fandom et téléverse les images manquantes vers Fandom avec gestion des en-têtes `Referer`/`Accept` et doublons insensibles à la casse (à exécuter sous VPN via `.github/workflows/sync_photos_vpn.yml`).

### `userscripts/create_missing_songs.py`
- Scanne `sarah_videos.json` et crée toute page absente avec `create_only=True` (n'écrase jamais une page créée entre-temps).

### `userscripts/enrich_metadata.py`
- Lit `itunes_verified_mapping.json` et met à jour `original_title`, `original_artist` et la pose des marqueurs `AUTO_VIEWS_START/END` via `safe_update_page`.

### `userscripts/update_catalog_table.py`
- Lit directement les fiches du wiki local (plus complet que le JSON seul), extrait les vues sans concaténer de dates, agrège `youtube_clip`, `youtube_music`, `reupload_link` et Wayback Machine, puis reconstruit les statistiques globales et le tableau triable de `Liste des chansons de Sara'h` entre les marqueurs `AUTO_SECTION`.

### `userscripts/update_song_links.py`
- Normalise les anciens paramètres français (`titre`, `lien_youtube`, `date_sortie`, `statut_youtube`, etc.) vers les paramètres canoniques et sépare proprement :
  - `youtube_clip` : clip officiel YouTube (hors liens archivés).
  - `youtube_status` / `youtube_unlisted` : statut des vidéos non répertoriées (`Non répertoriée`, générant badge + `Catégorie:Vidéo non répertoriée`).
  - `youtube_music` : piste audio sur YouTube Music (renseigné sauf vidéo non répertoriée sans piste Topic, priorité aux pistes officielles `Sara'h - Topic`).
  - `reupload_link` : liens YouTube de reuploads vérifiés et/ou archives Wayback Machine pour les œuvres supprimées.
- Usage : `python3 userscripts/update_song_links.py [--dry-run]`.

### `userscripts/ensure_all_lyrics.py` & `userscripts/repair_all_lyrics.py`
- `ensure_all_lyrics.py` : garantit que toutes les chansons possèdent une section `== Paroles ==` sans jamais écraser de vraies paroles existantes ni importer de spam/JS externe (`--dry-run` supporté) ; délègue à `sync_lyrics_batch.py` qui n'ajoute `<span class="lrc-tag">` que lorsqu'un alignement réel sur sous-titres YouTube est disponible (aucun timecode linéaire factice).
- `repair_all_lyrics.py` : restaure depuis les révisions saines historiques les paroles écrasées, corrige les doublons d'ouverture (`Libérée, délivrée (La Reine des Neiges)`), applique les LRC vérifiés et nettoie les mentions erronées (`--dry-run` supporté).

### `userscripts/setup_common_css.py`
- Fusionne systématiquement les règles complètes de mise en page (`.accueil-hero`, `.accueil-grid`, `.accueil-cal-*` incluant `.cal-cell-today` / `.accueil-cal-legend-today`, `.infobox-chanson*`, `.infobox-bio*`, `.hatnote`, `.sarah-lyrics`, `.lrc-tag`, `.sarah-catalog-table`, `.sarah-watch-icon-*`, contrastes thème sombre Fandom, empilement mobile `< 768px` et styles `.sarah-sr-only` / `.sarah-odometer*` entre marqueurs `SARAH_LIVE_ODOMETER_START/END` en unités relatives `em`/`%` sans valeurs fixes en `px`) avec la palette Bordeaux/Grenat (`Fandomdesktop.css`) et déploie vers Local (`MediaWiki:Common.css`) et Fandom (`MediaWiki:Common.css` + `MediaWiki:Fandomdesktop.css`) via `safe_update_page`.

### `userscripts/setup_common_js.py`
- Déploie sur les deux wikis (`MediaWiki:Common.js` via `safe_update_page`) le script ES5 d'actualisation en direct : sauvegarde les dernières valeurs dans `localStorage` et `sessionStorage` et les restaure dès le chargement du script avant le premier rendu (passe synchrone + `MutationObserver`), lance un appel immédiat à l'ouverture, suivi d'un **second appel 3 secondes après** le premier échantillon pour estimer rapidement la variation par seconde, puis d'appels API toutes les **15 secondes**, avec **interpolation seconde par seconde** (adaptation EMA du rythme à la hausse et à la baisse sans jamais revenir en arrière sauf erreur manifeste > 15 % de la variation, **poursuite continue selon la variation apprise hors connexion internet** et resynchronisation immédiate au retour en ligne), surbrillance dynamique du jour actuel dans le calendrier (`.cal-cell-today` + `.sarah-cal-today-badge`), et animation verticale de chiffres défilants (gabarit en flux `.sarah-odometer-sizer` + `.sarah-odometer-mask` + `translateY` en `%` sans valeurs fixes en `px`, couche `.sarah-sr-only` + `aria-hidden="true"` pour lecteurs d'écran, et respect de `prefers-reduced-motion`) :
  - Pages de chansons actives : interroge `api.php?action=sarahvideoviews&id=...` et met à jour la ligne `Vues YouTube` de l'Infobox (en ignorant les vidéos supprimées / reuploads).
  - Page d'accueil (`Accueil` / `Wiki Sara'h`) et `[[Sara'h]]` : interroge `api.php?action=sarahchannelstats` et actualise les classes `.sarah-live-views-badge`, `.sarah-live-videos-badge`, `.sarah-live-subs-badge`, `.sarah-live-views`, `.sarah-live-videos` et `.sarah-live-subs`.

---

## 3. Scripts racine et `scripts/`

### `api_routes.php`
- Fichier PHP à inclure dans `LocalSettings.php` sur `sarah-wiki.lfavole.fr` (`require_once "$IP/api_routes.php";`).
- Enregistre deux modules `$wgAPIModules` MediaWiki standard :
  - `action=sarahvideoviews&id=<VIDEO_ID>` : vérifie que la vidéo est une vidéo active de Sara'h (chaîne officielle `@SarahOfficiel` ou `Sara'h - Topic`, y compris non répertoriée, via oEmbed YouTube + repli base MediaWiki `externallinks`, en rejetant vidéos supprimées, reuploads tiers et IDs externes), puis retourne les vues en direct depuis `api.socialcounts.org/youtube-video-live-view-count/<id>` (cache `2 s`).
  - `action=sarahchannelstats` : retourne le nombre d'abonnés, le nombre de vues totales et le nombre de vidéos de `UCjt5aCibc8pUxIGn4af8-Jw` depuis `api.socialcounts.org/youtube-live-subscriber-count/UCjt5aCibc8pUxIGn4af8-Jw` (cache `2 s`).

### `update_accueil_calendar.py`
- Fusionne `canonical_songs_ready.json` avec toutes les fiches datées du wiki live (`Modèle:Infobox Chanson`) en plaçant les dates incertaines à leur date la plus ancienne possible, génère le calendrier GitHub annuel interactif dans `Modèle:Calendrier des sorties` (avec tiroirs multi-sorties par date, `data-cal-date` et mise en évidence du jour actuel `.cal-cell-today` + badge + légende), les 6 dernières sorties dans `Modèle:Dernières sorties`, et l'assemblage modulaire `<div class="accueil-grid">` dans `Accueil` (`Wiki Sara'h` sur Fandom).
- Protégé par `expected_revid`, `expected_sha1`, `base_text`, `basetimestamp` et `starttimestamp`.

### `update_infobox_template.py`
- Déploie `userscripts/new_infobox_template.txt` vers `Modèle:Infobox Chanson` et maintient `#REDIRECT [[Modèle:Infobox Chanson]]` sur `Modèle:Infobox Song` sur les deux wikis via `safe_update_page`.

### `update_views_cache.py` & `scripts/update_views.py`
- Options : `--limit N`, `--workers 6`, `--refresh-cache`, `--no-wiki`, `--dry-run`.
- Délègue toutes les écritures MediaWiki à `userscripts.client.MediaWikiClient.safe_update_page` (préserve les marqueurs `AUTO_SECTION` sur le catalogue et met à jour `Modèle:Calendrier des sorties` + `Accueil`).

### `scripts/verify_youtube_songs.py` & `scripts/sync_youtube_videos.py`
- Utilisent `userscripts.client.MediaWikiClient` pour téléverser les miniatures YouTube 16:9 (`maxresdefault`/`hqdefault`) manquantes et vérifier/créer les fiches via `safe_update_page`.
- Options de `verify_youtube_songs.py` : `--verify-all`, `--check-new`, `--add-video <URL|ID>` (détection automatique `PRIVACY_UNLISTED`, enregistrement dans `canonical_songs_ready.json` et création de fiche avec `youtube_status = Non répertoriée`), `--limit N`, `--channel-id ID`.

### `scripts/audit_wiki_integrity.py`
- Audite les redirections (auto-redirections, boucles, doubles redirections) et les modèles critiques. Avec `--fix`, répare les doubles redirections via `safe_update_page` (vérifie que la page n'a pas été transformée en article entre-temps).

### `scripts/update_calendar_today.py`
- Met à jour de manière idempotente la classe CSS `cal-cell-today`, l'info-bulle ` • Aujourd'hui` et le badge `.sarah-cal-today-badge` pour la date du jour (`Europe/Paris`) dans `Modèle:Calendrier des sorties` (et directement dans `Wiki Sara'h` / `Accueil` si des cases `data-cal-date` y figurent), puis purge le cache des pages d'accueil.
- Options : `--fandom-only`, `--date YYYY-MM-DD`.

---

## 4. Exemple de tâche Cron recommandée

```cron
# Mise à jour nocturne des vues YouTube + resynchronisation des deux wikis
0 3 * * * cd /chemin/vers/projet && python3 scripts/update_views.py >> logs_views.log 2>&1
30 3 * * * cd /chemin/vers/projet && python3 userscripts/bidirectional_sync.py --namespaces 0,10 >> logs_sync.log 2>&1
```

---

## 5. Agent autonome & Workflows GitHub Actions

- **`wiki_issue_agent.py`** : agent `ToolCallingAgent` (`smolagents` + `LiteLLMModel`) piloté par les Issues GitHub ouvertes (chaîne de secours Gemini → OpenRouter → Groq avec `num_retries=0` sur Groq pour éviter les blocages TPM, commits git attribués au fournisseur IA et `git pull --rebase` sécurisé).
- **`.github/workflows/agent_wiki.yml`** : exécute `wiki_issue_agent.py` (timeout 30 min, variables `YTPTUBE_*` incluses) sur ouverture/commentaire (`continue`, hors PR) d'Issue (hors label `tracking`), cron (`0 8,14,20 * * *`) ou `workflow_dispatch`, pousse le working tree avec `git reset` sécurisé et publie le rapport (ou l'alerte d'échec) dans l'Issue via `actions/github-script@v9`.
- **`.github/workflows/recurring_tasks.yml`** : exécute quotidiennement `update_views_cache.py`, `update_accueil_calendar.py`, le lundi (ou avec `full_maintenance=true`) `update_catalog_table.py` + `audit_wiki_integrity.py --fix`, puis `userscripts/bidirectional_sync.py --namespaces 0,10` et pousse `cache/`, `canonical_songs_ready.json` et `userscripts/sync_index.json` sous verrou `concurrency`.
- **`.github/workflows/update_fandom_today.yml`** : exécute chaque nuit juste après minuit heure de Paris (`2 22 * * *` et `2 23 * * *` UTC, ou `workflow_dispatch`) le script idempotent `scripts/update_calendar_today.py` pour hardcoder la classe CSS `cal-cell-today` sur Fandom (et Local, sauf option `fandom_only=true`) et purger la page d'accueil.
- **`.github/workflows/sync_photos_vpn.yml`, `.github/workflows/audit_lyrics_vpn.yml` & `.github/workflows/ocr_lyrics_vpn.yml`** : workflows manuels (`workflow_dispatch`) sérialisés sous le groupe `wiki-vpn-tunnel` montant un tunnel WireGuard (`secrets.WIREGUARD_CONF`) afin d'exécuter `userscripts/sync_photos.py` vers Fandom, `userscripts/audit_lyrics_captions.py` et `userscripts/ocr_youtube_lyrics.py` (Tesseract OCR sur les vidéos YouTube sans paroles).


