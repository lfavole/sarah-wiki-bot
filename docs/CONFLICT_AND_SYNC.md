# Gestion des conflits, verrouillage optimiste et synchronisation

Ce document décrit les garanties techniques mises en place pour éviter toute perte ou écrasement de contenu lors de modifications automatisées ou humaines simultanées sur les deux wikis.

---

## 1. Principe du verrouillage optimiste (`userscripts/client.py`)

Lorsqu'un script modifie une page, deux catégories de concurrence peuvent survenir :
1. **Dérive avant écriture** : la page a changé entre le moment où le script a lu les données (ou planifié une action) et le moment où il s'apprête à écrire.
2. **Course en vol (TOCTOU)** : une autre personne ou un autre bot modifie la page entre la dernière vérification et l'appel HTTP `POST action=edit`.

Pour contrer ces deux risques, `BaseWikiInstance` implémente une double barrière :

### A. Capture d'état complète (`get_page_state(title)`)
Interroge l'API avec :
```text
action=query&prop=revisions&rvprop=content|ids|timestamp|sha1&curtimestamp=1
```
Retourne :
- `exists` (`bool`)
- `revid` (`int | None`)
- `sha1` (`str | None`)
- `timestamp` (`str | None`) → horodatage de la dernière révision
- `curtimestamp` (`str | None`) → horodatage serveur au moment de la lecture
- `text` (`str`) → wikitext exact de la révision

### B. Contrôle préalable + Verrous atomiques serveur (`create_or_edit_page`)
1. **Contrôle explicite avant envoi** : si `expected_revid`, `expected_sha1` ou `base_text` sont fournis, `create_or_edit_page` relit `get_page_state(title)` et compare `revid`, `sha1` et le texte. Si une différence est détectée, `_resolve_conflict(...)` est déclenché immédiatement.
2. **Verrous atomiques MediaWiki** : chaque `action=edit` envoie systématiquement :
   - `basetimestamp` = timestamp de la révision lue (si la page existe) ;
   - `starttimestamp` = `curtimestamp` du serveur lors de la lecture ;
   - `createonly=1` lorsque `create_only=True`.
   Si une modification survient entre la lecture et l'enregistrement, MediaWiki rejette l'écriture avec `error.code == "editconflict"` (ou `articleexists`).
3. **Boucle de réessai et fusion (`max_conflict_retries = 3`)** : en cas de `editconflict`, le client relit la dernière version via `get_page_state`, recalcule ou fusionne, puis retente avec les nouveaux verrous `basetimestamp`/`starttimestamp`.

---

## 2. Stratégies de résolution des conflits

`_resolve_conflict` applique les stratégies dans l'ordre de priorité suivant :

1. **`transform_fn(latest_text, latest_state)`** (utilisé par `safe_update_page` et `edit_between_markers`) :
   - Relit le wikitext le plus récent et ré-applique uniquement la transformation ciblée (par ex. remplacement entre `<!-- AUTO_VIEWS_START -->...<!-- AUTO_VIEWS_END -->` ou champ `| cover = ...`).
   - Toutes les modifications humaines faites ailleurs sur la page sont **100 % préservées**.
2. **`merge_fn(base_text, latest_text, intended_text)`** :
   - Callback de fusion personnalisé si fourni.
3. **`three_way_merge(base_text, remote_text, our_text)`** :
   - Fusion ligne par ligne basée sur `difflib.SequenceMatcher` à partir de l'ancêtre commun `base_text`.
   - Les modifications sur des blocs distincts et les insertions disjointes sont combinées automatiquement.
   - Si les mêmes lignes ont été modifiées différemment des deux côtés, `three_way_merge` retourne `(None, True)` et l'écriture est **annulée proprement** (retourne `False`) pour empêcher tout écrasement silencieux.
4. **Absence d'ancêtre et de `transform_fn`** :
   - En cas de conflit détecté sans `base_text` ni `transform_fn`, l'écriture est refusée par sécurité.

---

## 3. Synchronisation bidirectionnelle (`userscripts/bidirectional_sync.py`)

### Suivi des révisions (`userscripts/sync_index.json`)
Pour chaque clé canonique (`MAIN_PAGE_CANONICAL` pour `Accueil`/`Wiki Sara'h`, ou le titre exact), l'index stocke :
- `ns`, `in_local`, `in_fandom`
- `local_revid`, `fandom_revid` (indispensables pour récupérer l'ancêtre commun via `get_revision_wikitext(revid)`)
- `local_sha1`, `fandom_sha1`
- `local_ts`, `fandom_ts`, `synced_at`

### Matrice de décision (`_plan_page_action`)

| État Local | État Fandom | Index précédent | Action décidée |
| :--- | :--- | :--- | :--- |
| Absent | Absent | Présent | `CLEAN_INDEX` |
| Présent | Absent | Absent / `in_fandom=False` | `COPY_LOCAL_TO_FANDOM` (avec `create_only=True`) |
| Présent | Absent | `in_fandom=True` | `DELETE_LOCAL` (si `--no-delete` absent) |
| Absent | Présent | Absent / `in_local=False` | `COPY_FANDOM_TO_LOCAL` (avec `create_only=True`) |
| Absent | Présent | `in_local=True` | `DELETE_FANDOM` (si `--no-delete` absent) |
| Présent | Présent | `local_sha1 == fandom_sha1` | `NOOP` (maj index) |
| Modifié | Inchangé | `fan_sha1 == last_fan_sha1` | `COPY_LOCAL_TO_FANDOM` |
| Inchangé | Modifié | `loc_sha1 == last_loc_sha1` | `COPY_FANDOM_TO_LOCAL` |
| Modifié | Modifié | Les deux SHA1 ont changé | `MERGE_CONCURRENT` (fusion 3-voies via `local_revid`/`fandom_revid`) |

Lors de toute propagation (`_propagate_one_way`), le script revérifie `dst_state["revid"]` juste avant l'écriture : si la destination a bougé entre la phase de planification et la phase d'exécution, il bascule automatiquement en fusion 3-voies (ou annule si non fusionnable).
