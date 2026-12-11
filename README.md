# Wiki Sara'h — Plateforme Dual-Wiki & Application Web Embed

Ce dépôt gère l'écosystème officiel des wikis consacrés à l'artiste **Sara'h** (Sarah Hage Ali) ainsi que l'application web d'intégration associée.

---

## 🌐 Les deux instances MediaWiki (Dual-Wiki)
- **Wiki Local (Principal)** : [`https://sarah-wiki.lfavole.fr`](https://sarah-wiki.lfavole.fr)
- **Wiki Miroir (Fandom)** : [`https://sarah.fandom.com/fr`](https://sarah.fandom.com/fr)

---

## 📂 Structure du projet
- **`index.html` & `server.mjs`** : Application web Node.js native (sans bundler, port 3000) redirigeant directement (`HTTP 302`, sans `<iframe>`) vers `https://sarah-wiki.lfavole.fr/wiki/Accueil`.
- **`userscripts/`** : Suite de maintenance et de synchronisation bidirectionnelle unifiée :
  - `client.py` : Client MediaWiki avec verrouillage optimiste (`basetimestamp`/`starttimestamp`), contrôle de révision/SHA1 et fusion 3-voies.
  - `bidirectional_sync.py` : Synchronisation automatique des articles et modèles entre le wiki local et Fandom.
  - `ensure_all_lyrics.py` & `repair_all_lyrics.py` : Gestion, horodatage LRC et restauration des paroles.
  - `update_catalog_table.py` & `update_song_links.py` : Automatisation du catalogue central et séparation des liens vidéo/audio/reupload.
- **`scripts/`** : Utilitaires d'audit d'intégrité, de vérification des flux YouTube et de rafraîchissement des vues.
- **`docs/`** : Documentation technique détaillée :
  - `docs/ARCHITECTURE.md` — Architecture globale et séparation Local/Fandom.
  - `docs/SCRIPTS.md` — Runbook d'exécution de tous les scripts.
  - `docs/CONFLICT_AND_SYNC.md` — Verrouillage optimiste et fusion 3-voies.
  - `docs/DATA_SCHEMA.md` — Schémas des jeux de données JSON.
  - `docs/CHANGELOG.md` — Journal chronologique des opérations.
  - `docs/taches/` — Fiches détaillées historiques (`YYYY-MM-DD-tache.md`).
- **`.env`** : Centralisation sécurisée des identifiants et URL des wikis et du service YTPTube (géré via `userscripts/dotenv_utils.py`).

---

## 🚀 Démarrage rapide (Application Embed)
```bash
npm install
npm start
```
L'application écoute sur le port `3000`.

---

## 🛠️ Exécution des scripts de maintenance
Tous les scripts s'exécutent depuis la racine du projet :
```bash
# Vérifier l'état de la synchronisation entre les deux wikis (mode simulation)
python3 userscripts/bidirectional_sync.py --dry-run --namespaces 0,10

# Mettre à jour les compteurs de vues YouTube sur les fiches et le catalogue
python3 update_views_cache.py

# Actualiser le calendrier des sorties sur la page d'accueil
python3 update_accueil_calendar.py
```
