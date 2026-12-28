# Architecture du projet & des Wikis Sara'h

Ce projet regroupe :
1. Une **application web minimaliste sans compilation** redirigeant directement vers le Wiki officiel (`sarah-wiki.lfavole.fr`).
2. Une **suite de scripts Python de maintenance et de synchronisation bidirectionnelle** entre deux instances MediaWiki.
3. Un **jeu de données de référence** (discographie, paroles, miniatures, pochettes HD, vues YouTube).

---

## 1. Application Web de redirection (`server.mjs` + `index.html`)

- **`server.mjs`** : Serveur HTTP natif Node.js (`node:http`) écoutant sur `0.0.0.0:3000` (port configurable via `PORT`). Sert `index.html` en `200 OK` (garantissant la validation des sondes de démarrage et du serveur de dev, tout en conservant `Cache-Control: no-cache, no-store, must-revalidate` et un endpoint `/health`).
- **`index.html`** : Page HTML5 sans `<iframe>` effectuant une redirection directe immédiate (`meta refresh` + `window.location.replace`) vers `https://sarah-wiki.lfavole.fr/wiki/Accueil` avec métadonnées SEO / OpenGraph alignées sur `metadata.json`.
- **`package.json`** :
  - `npm run dev` / `npm start` : `node server.mjs`
  - `npm run build` : copie `index.html` et `server.mjs` dans `dist/`
  - `npm run lint` : `node --check server.mjs`
  - Zéro dépendance npm, zéro bundler (ni Vite, ni Tailwind CSS).

---

## 2. Écosystème MediaWiki (Dual-Wiki)

| Propriété | Wiki Local (Principal) | Wiki Miroir (Fandom) |
| :--- | :--- | :--- |
| URL de base | `https://sarah-wiki.lfavole.fr` | `https://sarah.fandom.com/fr` |
| API Endpoint | `https://sarah-wiki.lfavole.fr/api.php` | `https://sarah.fandom.com/fr/api.php` |
| Page d'accueil | `Accueil` | `Wiki Sara'h` |
| Compte Bot | `Aistudio@Google_AI_Studio` | `Lfavole@Google_AI_Studio` |
| Feuille CSS | `MediaWiki:Common.css` | `MediaWiki:Fandomdesktop.css` (+ `MediaWiki:Common.css`) |

### Spécificités Fandom vs Local
- **Accueil / Wiki Sara'h** : mappé bidirectionnellement par `MAIN_PAGE_CANONICAL` dans `userscripts/client.py` et `userscripts/bidirectional_sync.py`.
- **Anti-spam Fandom** : les URLs raccourcies `http(s)://bit.ly/...` déclenchent le filtre anti-spam Fandom et sont automatiquement retirées lors des écritures vers Fandom.
- **Infoboxes & Modèles** :
  - Chansons : `{{Infobox Chanson}}` / `{{Infobox Song}}` (avec `| intro = oui` pour la phrase d'introduction standardisée, `| cover = ...` pour les pochettes streaming HD 1200x1200+ et `<!-- AUTO_VIEWS_START -->...<!-- AUTO_VIEWS_END -->` pour les vues).
  - Accueil modularisé : transclusion de `{{Modèle:Calendrier des sorties}}` (style GitHub par année avec `mw-collapsible` / `mw-customtoggle-*` sans `<thead>`/`<tbody>` orphelins, surbrillance du jour actuel `.cal-cell-today` + badge `.sarah-cal-today-badge` et légende) et `{{Modèle:Dernières sorties}}`.
  - Catalogue central (`Liste des chansons de Sara'h`) : sections automatisées encadrées par `<!-- AUTO_SECTION_START:stats -->...<!-- AUTO_SECTION_END:stats -->` et `<!-- AUTO_SECTION_START:catalogue -->...<!-- AUTO_SECTION_END:catalogue -->`.
- **Scripts, API & Gadgets** :
  - **`api_routes.php`** (à inclure via `require_once "$IP/api_routes.php";` dans `LocalSettings.php` sur `sarah-wiki.lfavole.fr`) : expose deux routes API MediaWiki standard (`action=sarahvideoviews&id=...` limitée aux vidéos actives de Sara'h sur YouTube y compris non répertoriées via vérification oEmbed + repli base `externallinks`, et `action=sarahchannelstats` pour les abonnés, vues totales et vidéos de `UCjt5aCibc8pUxIGn4af8-Jw` via `socialcounts.org`, avec cache de `2 s`) et autorise le CORS pour `sarah.fandom.com`.
  - **`MediaWiki:Common.js`** & **`MediaWiki:Common.css`** (déployés sur Local et Fandom par `userscripts/setup_common_js.py` et `userscripts/setup_common_css.py`) : mettent en cache les dernières valeurs (`localStorage` + `sessionStorage`) pour les restaurer dès l'arrivée des nœuds DOM avant le premier rendu (passe synchrone + `MutationObserver`), chargent les compteurs à l'ouverture puis `3 s` après et toutes les `15 s`, interpolent chaque seconde (avec poursuite continue hors connexion internet selon la variation apprise), mettent dynamiquement à jour le jour actuel (`.cal-cell-today`) dans le calendrier, et animent les chiffres défilants de façon accessible (`.sarah-sr-only` + `aria-hidden="true"`, gabarit relatif `.sarah-odometer-sizer` + `.sarah-odometer-mask` + `translateY` en `%` sans valeurs fixes en `px`, et `prefers-reduced-motion`).
  - `MediaWiki:ImportJS` charge `dev:LinkPreview/code.js`.
  - Design unifié par classes CSS (`accueil-*`, `sarah-catalog-table`, `lrc-tag`), sans styles inline dans le tableau catalogue.

---

## 3. Arborescence du dépôt

```text
/
├── AGENTS.md                     # Règles strictes et point d'entrée documentation
├── docs/                         # Documentation modulaire détaillée
│   ├── ARCHITECTURE.md
│   ├── SCRIPTS.md
│   ├── CONFLICT_AND_SYNC.md
│   ├── DATA_SCHEMA.md
│   ├── CHANGELOG.md
│   └── taches/                   # Fiches historiques YYYY-MM-DD-tache.md
├── index.html                    # Embed iframe plein écran
├── server.mjs                    # Serveur HTTP Node natif (port 3000)
├── package.json
├── metadata.json
├── update_accueil_calendar.py    # Générateur du calendrier GitHub & accueil modulaire
├── update_infobox_template.py    # Déploiement Modèle:Infobox Chanson & Infobox Song
├── update_views_cache.py         # Moteur de rafraîchissement des vues YouTube + cache
├── api_routes.php                # Routes API MediaWiki standard (vues vidéo & stats chaîne)
├── userscripts/                  # Suite principale de maintenance dual-wiki
│   ├── client.py                 # Client unifié (lock optimiste + merge 3-voies)
│   ├── maintenance_runner.py     # Orchestrateur CLI (--all, --views, --sync, etc.)
│   ├── bidirectional_sync.py     # Sync bidirectionnelle avec suppressions & merge
│   ├── create_missing_songs.py   # Création atomique (create_only) des nouvelles fiches
│   ├── enrich_metadata.py        # Titres/artistes originaux iTunes & pose marqueurs
│   ├── sync_views.py             # Mise à jour des vues entre marqueurs AUTO_VIEWS
│   ├── update_catalog_table.py   # Régénération du tableau Liste des chansons
│   ├── update_song_links.py      # Séparation youtube_clip / youtube_music / reupload_link
│   ├── sync_covers.py            # Pochettes streaming iTunes HD (>=1200px)
│   ├── sync_lyrics_batch.py      # Alignement LRC des paroles via sous-titres YouTube
│   ├── ensure_all_lyrics.py      # Vérification LRC non destructive des paroles
│   ├── repair_all_lyrics.py      # Restauration & nettoyage des paroles endommagées
│   ├── setup_common_css.py       # Déploiement CSS fusionné (mise en page + thème)
│   ├── setup_common_js.py        # Déploiement MediaWiki:Common.js (refresh 15s en direct)
│   ├── new_infobox_template.txt  # Source canonique de Modèle:Infobox Chanson
│   └── sync_index.json           # Index local des révisions/SHA1 synchronisées
├── scripts/                      # Utilitaires complémentaires
│   ├── README.md
│   ├── update_views.py           # Point d'entrée wrapper vers update_views_cache.py
│   ├── sync_youtube_videos.py    # Détection & upload miniatures 16:9 des nouvelles vidéos
│   ├── verify_youtube_songs.py   # Audit complet vidéos + upload miniatures manquantes
│   ├── audit_wiki_integrity.py   # Audit redirections (boucles/doubles) & modèles
│   └── update_calendar_today.py  # Mise à jour quotidienne de cal-cell-today (Fandom/Local)
├── cache/
│   └── articles_views_cache.json # Cache des compteurs de vues par titre canonique
├── archive_2012.html             # Capture HTML Wayback Machine (référence historique)
└── *.json                        # Datasets de référence (voir docs/DATA_SCHEMA.md)
```
