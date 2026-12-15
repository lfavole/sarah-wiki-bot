# Schémas des données et caches locaux

Ce document décrit les fichiers JSON conservés à la racine, dans `cache/` et dans `userscripts/`.

---

## 1. `canonical_songs_ready.json`
Liste ordonnée des chansons de référence (plus récentes en premier), utilisée notamment par `update_accueil_calendar.py` et `update_views_cache.py`.

```json
[
  {
    "canonicalTitle": "Libérée, délivrée (La Reine des Neiges)",
    "songType": "Reprise",
    "categoryType": "Reprise",
    "originalTitle": "Libérée, délivrée",
    "originalArtist": "La Reine des Neiges",
    "nouveauTitre": "Libérée, délivrée (La Reine des Neiges)",
    "datePublication": "4 déc. 2026",
    "heurePublication": "18:00",
    "description": "...",
    "unlisted": true,
    "visibility": "unlisted",
    "videos": [
      {
        "videoId": "3aXBl8Puy10",
        "rawTitle": "LIBÉRÉE, DÉLIVRÉE - REINE DES NEIGES",
        "type": "clip",
        "datePublication": "4 déc. 2026",
        "unlisted": true
      }
    ]
  }
]
```

> **Vidéos non répertoriées (`"unlisted": true`, `"visibility": "unlisted"`)** : ces vidéos sont absentes des flux publics RSS/listing de la chaîne `@SarahOfficiel` (`sarah_videos.json`). Elles doivent être conservées dans `canonical_songs_ready.json` (et indexées dans `cache/articles_views_cache.json`) afin d'être incluses automatiquement dans le calendrier (`update_accueil_calendar.py`), le compteur de vues (`update_views_cache.py`) et le catalogue (`update_catalog_table.py`).

---

## 2. `final_cover_targets.json`
Dictionnaire indexé par titre de page wiki (chansons et albums disponibles en streaming hors YouTube), lu par `userscripts/sync_covers.py`.

```json
{
  "Aller plus haut": {
    "title": "Aller plus haut",
    "artwork": "https://is1-ssl.mzstatic.com/image/thumb/.../100x100bb.jpg",
    "album": "Aller plus haut - Single",
    "artist": "SARA’H",
    "type": "album"
  }
}
```
> Note : `sync_covers.py` remplace dynamiquement `100x100bb.jpg` par `3000x3000bb.jpg` et vérifie que les dimensions JPEG reçues sont >= 1200×1200 px.

---

## 3. `itunes_verified_mapping.json`
Liste d'entrées utilisée par `userscripts/enrich_metadata.py` pour normaliser `original_title` et `original_artist` :

```json
[
  {
    "title": "2U (French Version)",
    "is_original": false,
    "old_ot": "2U",
    "old_oa": "David Guetta feat.. Justin Bieber",
    "new_ot": "2U (feat. Justin Bieber)",
    "new_oa": "David Guetta",
    "source": "iTunes Search"
  }
]
```

---

## 4. `sarah_videos.json`
Export structuré des vidéos de la chaîne YouTube officielle `@SarahOfficiel`, utilisé par `userscripts/create_missing_songs.py`.

```json
[
  {
    "videoId": "ICx9J5e8u6U",
    "title": "ÇA VA ALLER - SARA'H",
    "label": "ÇA VA ALLER - SARA'H 3 minutes, 16 seconds",
    "meta": [
      {
        "metadataParts": [
          { "text": { "content": "36k views" } },
          { "text": { "content": "1 day ago" } }
        ]
      }
    ]
  }
]
```

---

## 5. Bases de paroles (`covers_lyrics_cache.json`, `lyrics_paroles_net.json`, `master_lyrics.json`)
- **`covers_lyrics_cache.json`** : dictionnaire plat `{ "<Titre de page>": "<Paroles brutes>" }` utilisé pour les reprises/adaptations (41 entrées propres).
- **`lyrics_paroles_net.json`** : dictionnaire indexé par slug `{ "<slug>": { "url", "title", "lyrics" } }` (80 entrées assainies).
- **`master_lyrics.json`** : consolidation des paroles par slug `{ "<slug>": { "title", "lyrics", "source" } }` (83 entrées assainies, sans erreurs JS ni textes étrangers ou attribués à une mauvaise chanson).

---

## 6. `cache/articles_views_cache.json`
Cache local maintenu par `update_views_cache.py` (`scripts/update_views.py`).

```json
{
  "metadata": {
    "created_at": "2026-09-02T17:50:00.723207Z",
    "last_updated": "2026-09-05T15:16:32.745743",
    "total_articles": 234,
    "total_views": 188530
  },
  "articles": {
    "Ça va aller": {
      "videoId": "ICx9J5e8u6U",
      "originalTitle": "Ça va aller",
      "originalArtist": "Sara'h",
      "vues": 49070,
      "vuesFormatees": "49 070 vues",
      "vuesAbregees": "49,1 k",
      "last_updated": "2026-09-05T15:16:32.569219"
    }
  }
}
```

---

## 7. `userscripts/sync_index.json`
État de référence pour la synchronisation bidirectionnelle (`userscripts/bidirectional_sync.py`) :

```json
{
  "Sara'h": {
    "ns": 0,
    "in_local": true,
    "in_fandom": true,
    "local_revid": 1524,
    "fandom_revid": 891,
    "local_sha1": "...",
    "fandom_sha1": "...",
    "local_ts": "2026-12-05T16:48:21Z",
    "fandom_ts": "2026-12-05T16:48:22Z",
    "synced_at": "2026-12-05T17:20:00Z"
  }
}
```

---

## 8. `cache/lyrics_captions_audit.json`
Rapport généré par `userscripts/audit_lyrics_captions.py` (via `.github/workflows/audit_lyrics_vpn.yml`) comparant les paroles des fiches wiki aux sous-titres YouTube (manuels ou automatiques) :

```json
{
  "total_with_video": 272,
  "checked_real_lyrics": 94,
  "no_fr_captions": 82,
  "errors_count": 0,
  "captions_too_short": 0,
  "placeholders_with_captions": 96,
  "mismatch_alerts": 10,
  "mismatches": [],
  "placeholders_with_caps_list": []
}
```

