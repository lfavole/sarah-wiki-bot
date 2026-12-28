# AGENTS.md — Règles d'ingénierie et de contribution (Wiki Sara'h)

Ce fichier définit les règles strictes pour tout agent ou mainteneur intervenant sur ce dépôt et sur les deux wikis (**Wiki local** `https://sarah-wiki.lfavole.fr` et **Fandom** `https://sarah.fandom.com/fr`).

Pour éviter de surcharger ce fichier, la documentation détaillée est découpée dans `docs/` :
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Application embed Node.js, architecture des 2 wikis, CSS et modèles MediaWiki.
- [docs/SCRIPTS.md](docs/SCRIPTS.md) — Guide d'exécution de tous les scripts de maintenance (`userscripts/`, `scripts/`, racine).
- [docs/CONFLICT_AND_SYNC.md](docs/CONFLICT_AND_SYNC.md) — Verrouillage optimiste, fusion 3-voies et synchronisation bidirectionnelle.
- [docs/DATA_SCHEMA.md](docs/DATA_SCHEMA.md) — Schémas des fichiers JSON de référence, caches et index de synchro.
- [docs/CHANGELOG.md](docs/CHANGELOG.md) — Journal chronologique obligatoire de toutes les opérations effectuées.
- `docs/taches/YYYY-MM-DD-tache.md` — Fiches détaillées de chaque tâche effectuée depuis la création du wiki (vérifiées sur l'historique MediaWiki).

---

## Règles obligatoires (Non négociables)

### 1. Vérification de version & fusion avant toute modification de page
- **Interdiction d'écrasement aveugle** : ne jamais appeler `action=edit` sans contrôle de version.
- Toujours passer par `userscripts/client.py` (`MediaWikiClient` / `BaseWikiInstance`) :
  - Utiliser `safe_update_page(title, transform_fn, summary)` ou `edit_between_markers(...)` pour toute mise à jour calculée sur un contenu existant.
  - Utiliser `create_only=True` pour la création de nouvelles pages.
  - Lors d'une écriture directe via `create_or_edit_page(...)`, fournir systématiquement `base_text`, `expected_revid`, `expected_sha1` (issus de `get_page_state(title)`), ce qui active également les verrous atomiques MediaWiki `basetimestamp` et `starttimestamp`.
- **Gestion des modifications concurrentes** : si la page a changé entre la lecture/vérification et l'envoi (`rev_mismatch`, `sha_mismatch`, `text_mismatch`, ou erreur serveur `editconflict`), le client doit relire la dernière révision et fusionner (`transform_fn`, `merge_fn` ou `three_way_merge`) ou **annuler proprement sans écraser** en cas de chevauchement irréconciliable.

### 2. Parité stricte des 2 wikis (Local ↔ Fandom)
- Par défaut, travailler avec `MediaWikiClient(dual_sync=True)` et vérifier/synchroniser ensuite via `userscripts/bidirectional_sync.py`.
- Cas spécial de la page d'accueil : `Accueil` (Local) correspond canoniquement à `Wiki Sara'h` (Fandom) via `MAIN_PAGE_CANONICAL`.
- Ne jamais publier de liens `bit.ly` sur Fandom (filtrés automatiquement par `client.py` et `bidirectional_sync.py` pour éviter le filtre anti-spam Fandom).
- Sur Fandom, ne jamais utiliser `Fandomdesktop.css` sans vérifier le CSS local (`Common.css`) et la palette `ThemeDesigner` (pas de styles inline fragiles sur les nouveaux composants).

### 3. Propreté du dépôt
- Ne laisser aucun fichier temporaire, script ponctuel (`fix_*.py`, `inspect_*.py`, `tmp_*`, `public/`) ou test résiduel dans le dépôt.
- Pour vérifier des invariants ponctuels, utiliser des commandes `python3 -c "..."` en mémoire plutôt que de créer des fichiers jetables.

### 4. Documentation continue obligatoire
- **À chaque opération effectuée** (édition de script, mise à jour de schéma, correction de pages sur les wikis, synchronisation, nettoyage), documenter l'action et ses résultats dans [docs/CHANGELOG.md](docs/CHANGELOG.md) et mettre à jour le fichier `docs/*.md` concerné si l'architecture, les scripts ou les données changent.

### 5. Application Web Embed
- L'application Node.js (`server.mjs` + `index.html`) sur le port `3000` est volontairement sans bundler ni étape de compilation complexe (`npm run build` copie simplement `index.html` et `server.mjs` dans `dist/`, `npm run lint` vérifie la syntaxe Node). Ne pas réintroduire React/Vite/Tailwind sauf demande explicite.

### 6. Contribution directe au dépôt GitHub (GITHUB_PAT)
- Pour toute contribution directe au dépôt GitHub géré par l'agent IA (commit, push, ouverture/fermeture d'issues, commentaires ou interaction via API hors runner GitHub Actions par défaut), utiliser la variable d'environnement `GITHUB_PAT` contenant un Personal Access Token GitHub doté des permissions `repo` (`contents:write`, `issues:write`).
- Les agents et scripts interrogent systématiquement `GITHUB_PAT` en priorité, avec repli automatique sur `GITHUB_TOKEN` en environnement GitHub Actions.

### 7. Dates des titres d'EP / albums et vidéos YouTube
- Ne regrouper les chansons d'un EP ou album sur la date de sortie de l'EP **que si elles n'ont pas encore été publiées individuellement en tant que vidéos sur YouTube**.
- Dès qu'une vidéo officielle est publiée sur YouTube, la fiche de la chanson, `canonical_songs_ready.json` et le calendrier doivent utiliser **sa date individuelle de publication YouTube** (et inclure `youtube_clip` ainsi que la miniature 16:9).


