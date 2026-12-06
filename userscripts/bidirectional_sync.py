#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bidirectional_sync.py - Synchronisation bidirectionnelle intelligente entre
le Wiki Local (sarah-wiki.lfavole.fr) et Fandom (sarah.fandom.com),
avec détection des créations, modifications, suppressions et fusion 3-voies
des modifications concurrentes + verrouillage optimiste (basetimestamp / starttimestamp).
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

try:
    from client import MediaWikiClient, three_way_merge
except ImportError:
    from userscripts.client import MediaWikiClient, three_way_merge

INDEX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sync_index.json")


def load_index() -> dict:
    if os.path.exists(INDEX_FILE):
        try:
            with open(INDEX_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[Attention] Erreur de lecture de l'index ({e}), réinitialisation.")
    return {}


def save_index(index_data: dict):
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(index_data, f, indent=2, ensure_ascii=False)


def parse_iso_time(ts_str: str) -> float:
    if not ts_str:
        return 0.0
    try:
        dt = datetime.strptime(ts_str, "%Y-%m-%dT%H:%M:%SZ")
        return dt.timestamp()
    except Exception:
        return 0.0


def canonical_key(title: str) -> str:
    if title in ("Accueil", "Wiki Sara'h"):
        return "MAIN_PAGE_CANONICAL"
    return title


def local_title_for(key: str) -> str:
    return "Accueil" if key == "MAIN_PAGE_CANONICAL" else key


def fandom_title_for(key: str) -> str:
    return "Wiki Sara'h" if key == "MAIN_PAGE_CANONICAL" else key


class BidirectionalSync:
    def __init__(self, dry_run: bool = False, allow_delete: bool = True, conflict_strategy: str = "merge_then_newest"):
        self.dry_run = dry_run
        self.allow_delete = allow_delete
        self.conflict_strategy = conflict_strategy
        self.client = MediaWikiClient(dual_sync=True)
        self.index = load_index()

    def login(self) -> bool:
        return self.client.login()

    def sync_namespaces(self, namespaces=None, target_page=None):
        if namespaces is None:
            namespaces = [0]
        print("=== Démarrage de la synchronisation bidirectionnelle Local <-> Fandom ===")
        print(f"Options : dry_run={self.dry_run}, allow_delete={self.allow_delete}, strategy={self.conflict_strategy}")
        if target_page:
            print(f"Cible spécifique : {target_page}")

        all_actions = []

        for ns in namespaces:
            print(f"\n--- Récupération des métadonnées pour l'espace de noms {ns} ---")
            local_meta = self.client.local.get_all_pages_metadata(ns)
            fandom_meta = self.client.fandom.get_all_pages_metadata(ns)
            print(f"Pages trouvées : Local={len(local_meta)}, Fandom={len(fandom_meta)}")

            loc_by_key = {canonical_key(t): m for t, m in local_meta.items()}
            fan_by_key = {canonical_key(t): m for t, m in fandom_meta.items()}

            idx_keys_for_ns = {k for k, v in self.index.items() if v.get("ns", 0) == ns}
            all_keys = set(loc_by_key.keys()) | set(fan_by_key.keys()) | idx_keys_for_ns

            if target_page:
                t_key = canonical_key(target_page)
                all_keys = {t_key} if t_key in all_keys else set()

            for key in sorted(all_keys):
                action = self._plan_page_action(key, loc_by_key.get(key), fan_by_key.get(key), ns=ns)
                if action and action["type"] != "NOOP":
                    action["ns"] = ns
                    all_actions.append(action)

        print(f"\nTotal des actions planifiées : {len(all_actions)}")
        if not all_actions:
            save_index(self.index)
            print("Les deux wikis sont parfaitement synchronisés. Rien à faire.")
            return

        for a in all_actions:
            print(f"  [{a['type']}] {a['key']} : {a['reason']}")

        if self.dry_run:
            print("\n[Simulation terminée - Aucune modification effectuée]")
            return

        print("\n--- Exécution des actions de synchronisation (avec verrouillage optimiste) ---")
        applied = 0
        errors = 0

        for a in all_actions:
            key = a["key"]
            action_type = a["type"]
            action_ns = a.get("ns", 0)
            loc_title = local_title_for(key)
            fan_title = fandom_title_for(key)

            try:
                if action_type == "COPY_LOCAL_TO_FANDOM":
                    ok = self._propagate_one_way(
                        src_wiki=self.client.local,
                        dst_wiki=self.client.fandom,
                        src_title=loc_title,
                        dst_title=fan_title,
                        planned_src_meta=a.get("loc_meta"),
                        planned_dst_meta=a.get("fan_meta"),
                        idx_entry=self.index.get(key),
                        direction="Local -> Fandom",
                        clean_bitly=True,
                    )
                    if ok:
                        self._refresh_index_from_live(key, ns=action_ns)
                        applied += 1
                    else:
                        errors += 1

                elif action_type == "COPY_FANDOM_TO_LOCAL":
                    ok = self._propagate_one_way(
                        src_wiki=self.client.fandom,
                        dst_wiki=self.client.local,
                        src_title=fan_title,
                        dst_title=loc_title,
                        planned_src_meta=a.get("fan_meta"),
                        planned_dst_meta=a.get("loc_meta"),
                        idx_entry=self.index.get(key),
                        direction="Fandom -> Local",
                        clean_bitly=False,
                    )
                    if ok:
                        self._refresh_index_from_live(key, ns=action_ns)
                        applied += 1
                    else:
                        errors += 1

                elif action_type == "MERGE_CONCURRENT":
                    ok = self._merge_concurrent_page(
                        key=key,
                        loc_title=loc_title,
                        fan_title=fan_title,
                        idx_entry=self.index.get(key),
                    )
                    if ok:
                        self._refresh_index_from_live(key, ns=action_ns)
                        applied += 1
                    else:
                        errors += 1

                elif action_type == "DELETE_LOCAL":
                    print(f"-> Suppression sur Local (supprimé de Fandom) : {loc_title}")
                    if self.allow_delete:
                        ok = self.client.local.delete_page(loc_title, reason="Sync bidirectionnelle : page supprimée sur Fandom")
                        if ok:
                            self.index.pop(key, None)
                            applied += 1
                        else:
                            errors += 1
                    else:
                        print("  [Ignoré] Suppression désactivée.")

                elif action_type == "DELETE_FANDOM":
                    print(f"-> Suppression sur Fandom (supprimé de Local) : {fan_title}")
                    if self.allow_delete:
                        ok = self.client.fandom.delete_page(fan_title, reason="Sync bidirectionnelle : page supprimée sur Local")
                        if ok:
                            self.index.pop(key, None)
                            applied += 1
                        else:
                            errors += 1
                    else:
                        print("  [Ignoré] Suppression désactivée.")

                elif action_type == "CLEAN_INDEX":
                    self.index.pop(key, None)
                    applied += 1

                time.sleep(0.3)

            except Exception as e:
                print(f"[Exception lors de l'action sur {key}] : {e}")
                errors += 1

        save_index(self.index)
        print(f"\n=== Bilan : {applied} actions exécutées avec succès, {errors} erreurs ===")

    def _get_ancestor_text(self, idx_entry: dict) -> str:
        if not idx_entry:
            return None
        loc_rev = idx_entry.get("local_revid")
        if loc_rev:
            txt = self.client.local.get_revision_wikitext(loc_rev)
            if txt is not None:
                return txt
        fan_rev = idx_entry.get("fandom_revid")
        if fan_rev:
            txt = self.client.fandom.get_revision_wikitext(fan_rev)
            if txt is not None:
                return txt
        return None

    def _propagate_one_way(
        self,
        src_wiki,
        dst_wiki,
        src_title: str,
        dst_title: str,
        planned_src_meta: dict,
        planned_dst_meta: dict,
        idx_entry: dict,
        direction: str,
        clean_bitly: bool = False,
    ) -> bool:
        print(f"-> Propagation {direction} : {src_title}")
        src_state = src_wiki.get_page_state(src_title)
        if not src_state["exists"]:
            print(f"  [Annulé] La page source '{src_title}' a disparu entre-temps.")
            return False

        dst_state = dst_wiki.get_page_state(dst_title)
        expected_dst_revid = planned_dst_meta.get("revid") if planned_dst_meta else None
        expected_dst_sha1 = planned_dst_meta.get("sha1") if planned_dst_meta else None

        src_text = src_state["text"]
        if clean_bitly:
            src_text = re.sub(r'https?://bit\.ly/\S+', '', src_text)

        # Vérifier si la destination a changé depuis la phase de planification !
        dst_changed_since_plan = (
            (planned_dst_meta is None and dst_state["exists"])
            or (planned_dst_meta is not None and dst_state.get("revid") != expected_dst_revid)
        )
        if dst_changed_since_plan:
            print(
                f"  [Conflit détecté avant écriture] '{dst_title}' sur {dst_wiki.name} a été modifié entre la lecture "
                f"initiale et la propagation ({expected_dst_revid} -> {dst_state.get('revid')}). Tentative de fusion 3-voies..."
            )
            ancestor = self._get_ancestor_text(idx_entry)
            if ancestor is None:
                print(f"  [Abandon] Pas d'ancêtre commun disponible pour fusionner '{dst_title}' sans perte.")
                return False
            merged, has_conflict = three_way_merge(ancestor, dst_state["text"], src_text)
            if has_conflict or merged is None:
                print(f"  [Conflit non résolu] '{dst_title}' modifié différemment sur les deux wikis. Propagation annulée.")
                return False
            src_text = merged
            if clean_bitly:
                src_text = re.sub(r'https?://bit\.ly/\S+', '', src_text)

        # Écriture atomique avec basetimestamp / starttimestamp et base_text pour retenter/fusionner si editconflict
        ancestor_for_retry = dst_state["text"] if dst_state["exists"] else None
        return dst_wiki.create_or_edit_page(
            title=dst_title,
            text=src_text,
            summary=f"Sync bidirectionnelle : propagation depuis {src_wiki.name}",
            basetimestamp=dst_state["timestamp"] if dst_state["exists"] else None,
            starttimestamp=dst_state["curtimestamp"],
            expected_revid=dst_state["revid"],
            expected_sha1=dst_state["sha1"],
            base_text=ancestor_for_retry,
            create_only=not dst_state["exists"],
        )

    def _merge_concurrent_page(self, key: str, loc_title: str, fan_title: str, idx_entry: dict) -> bool:
        print(f"-> Fusion bidirectionnelle des modifications concurrentes : {loc_title}")
        loc_state = self.client.local.get_page_state(loc_title)
        fan_state = self.client.fandom.get_page_state(fan_title)
        if not loc_state["exists"] or not fan_state["exists"]:
            print(f"  [Annulé] Page manquante pendant la fusion ({loc_title}).")
            return False

        if loc_state["text"] == fan_state["text"]:
            print(f"  [OK] Contenu déjà identique des deux côtés.")
            return True

        ancestor = self._get_ancestor_text(idx_entry)
        merged_text = None
        has_conflict = True

        if ancestor is not None:
            merged_text, has_conflict = three_way_merge(ancestor, fan_state["text"], loc_state["text"])

        if has_conflict or merged_text is None:
            if self.conflict_strategy in ("merge_only", "abort"):
                print(f"  [Conflit bloquant] Impossible de fusionner automatiquement '{loc_title}' (stratégie={self.conflict_strategy}).")
                return False
            elif self.conflict_strategy == "local":
                merged_text = loc_state["text"]
            elif self.conflict_strategy == "fandom":
                merged_text = fan_state["text"]
            else:
                # Stratégie par défaut après échec 3-voies : plus récent
                loc_ts = parse_iso_time(loc_state.get("timestamp"))
                fan_ts = parse_iso_time(fan_state.get("timestamp"))
                merged_text = loc_state["text"] if loc_ts >= fan_ts else fan_state["text"]
                winner = "Local" if loc_ts >= fan_ts else "Fandom"
                print(f"  [Conflit sur mêmes lignes] Chevauchement détecté sur '{loc_title}', priorité au plus récent ({winner}).")
        else:
            print(f"  [Fusion 3-voies réussie] '{loc_title}' fusionnée proprement sans écrasement.")

        fandom_text = re.sub(r'https?://bit\.ly/\S+', '', merged_text)
        ok_l = self.client.local.create_or_edit_page(
            loc_title,
            merged_text,
            summary="Sync bidirectionnelle : fusion des modifications concurrentes",
            basetimestamp=loc_state["timestamp"],
            starttimestamp=loc_state["curtimestamp"],
            expected_revid=loc_state["revid"],
            expected_sha1=loc_state["sha1"],
            base_text=loc_state["text"],
        )
        ok_f = self.client.fandom.create_or_edit_page(
            fan_title,
            fandom_text,
            summary="Sync bidirectionnelle : fusion des modifications concurrentes",
            basetimestamp=fan_state["timestamp"],
            starttimestamp=fan_state["curtimestamp"],
            expected_revid=fan_state["revid"],
            expected_sha1=fan_state["sha1"],
            base_text=fan_state["text"],
        )
        return ok_l and ok_f

    def _plan_page_action(self, key: str, loc_meta: dict, fan_meta: dict, ns: int = 0) -> dict:
        idx_entry = self.index.get(key)
        loc_exists = loc_meta is not None
        fan_exists = fan_meta is not None

        if not loc_exists and not fan_exists:
            if idx_entry:
                return {"type": "CLEAN_INDEX", "key": key, "reason": "Page supprimée des deux côtés"}
            return {"type": "NOOP", "key": key}

        if loc_exists and not fan_exists:
            if idx_entry and idx_entry.get("in_fandom", False):
                return {"type": "DELETE_LOCAL", "key": key, "reason": "Supprimée sur Fandom"}
            return {
                "type": "COPY_LOCAL_TO_FANDOM",
                "key": key,
                "reason": "Nouvelle page créée sur Local",
                "loc_meta": loc_meta,
                "fan_meta": None,
            }

        if fan_exists and not loc_exists:
            if idx_entry and idx_entry.get("in_local", False):
                return {"type": "DELETE_FANDOM", "key": key, "reason": "Supprimée sur Local"}
            return {
                "type": "COPY_FANDOM_TO_LOCAL",
                "key": key,
                "reason": "Nouvelle page créée sur Fandom",
                "loc_meta": None,
                "fan_meta": fan_meta,
            }

        loc_sha1 = loc_meta.get("sha1")
        fan_sha1 = fan_meta.get("sha1")

        if loc_sha1 and fan_sha1 and loc_sha1 == fan_sha1:
            self._update_index_from_meta(key, loc_meta, fan_meta, ns=ns)
            return {"type": "NOOP", "key": key}

        if idx_entry:
            last_loc_sha1 = idx_entry.get("local_sha1")
            last_fan_sha1 = idx_entry.get("fandom_sha1")

            if loc_sha1 == last_loc_sha1 and fan_sha1 != last_fan_sha1:
                return {
                    "type": "COPY_FANDOM_TO_LOCAL",
                    "key": key,
                    "reason": "Fandom a été modifié récemment",
                    "loc_meta": loc_meta,
                    "fan_meta": fan_meta,
                }

            if fan_sha1 == last_fan_sha1 and loc_sha1 != last_loc_sha1:
                return {
                    "type": "COPY_LOCAL_TO_FANDOM",
                    "key": key,
                    "reason": "Local a été modifié récemment",
                    "loc_meta": loc_meta,
                    "fan_meta": fan_meta,
                }

            if loc_sha1 != last_loc_sha1 and fan_sha1 != last_fan_sha1:
                return {
                    "type": "MERGE_CONCURRENT",
                    "key": key,
                    "reason": "Modifications concurrentes détectées sur Local et Fandom (fusion 3-voies)",
                    "loc_meta": loc_meta,
                    "fan_meta": fan_meta,
                }

        loc_ts = parse_iso_time(loc_meta.get("timestamp"))
        fan_ts = parse_iso_time(fan_meta.get("timestamp"))

        if self.conflict_strategy == "local" or (self.conflict_strategy != "fandom" and loc_ts >= fan_ts):
            return {
                "type": "COPY_LOCAL_TO_FANDOM",
                "key": key,
                "reason": f"Local choisi ({loc_meta.get('timestamp')} vs {fan_meta.get('timestamp')})",
                "loc_meta": loc_meta,
                "fan_meta": fan_meta,
            }
        return {
            "type": "COPY_FANDOM_TO_LOCAL",
            "key": key,
            "reason": f"Fandom choisi ({fan_meta.get('timestamp')} vs {loc_meta.get('timestamp')})",
            "loc_meta": loc_meta,
            "fan_meta": fan_meta,
        }

    def _update_index_from_meta(self, key: str, loc_meta: dict, fan_meta: dict, ns: int = 0):
        self.index[key] = {
            "ns": ns,
            "in_local": True,
            "in_fandom": True,
            "local_revid": loc_meta.get("revid") if loc_meta else None,
            "fandom_revid": fan_meta.get("revid") if fan_meta else None,
            "local_sha1": loc_meta.get("sha1") if loc_meta else None,
            "fandom_sha1": fan_meta.get("sha1") if fan_meta else None,
            "local_ts": loc_meta.get("timestamp") if loc_meta else None,
            "fandom_ts": fan_meta.get("timestamp") if fan_meta else None,
            "synced_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }

    def _refresh_index_from_live(self, key: str, ns: int = 0):
        loc_state = self.client.local.get_page_state(local_title_for(key))
        fan_state = self.client.fandom.get_page_state(fandom_title_for(key))
        self._update_index_from_meta(key, loc_state, fan_state, ns=ns)

    def init_index(self, namespaces=None):
        if namespaces is None:
            namespaces = [0]
        print("=== Initialisation de l'index local de synchronisation ===")
        for ns in namespaces:
            local_meta = self.client.local.get_all_pages_metadata(ns)
            fandom_meta = self.client.fandom.get_all_pages_metadata(ns)

            loc_by_key = {canonical_key(t): m for t, m in local_meta.items()}
            fan_by_key = {canonical_key(t): m for t, m in fandom_meta.items()}

            common = set(loc_by_key.keys()) & set(fan_by_key.keys())
            for key in common:
                self._update_index_from_meta(key, loc_by_key[key], fan_by_key[key], ns=ns)

        save_index(self.index)
        print(f"Index sauvegardé dans {INDEX_FILE} ({len(self.index)} pages enregistrées).")


def main():
    parser = argparse.ArgumentParser(description="Synchronisation bidirectionnelle sécurisée des 2 wikis (Local et Fandom)")
    parser.add_argument("--dry-run", action="store_true", help="Affiche les actions sans modifier les wikis")
    parser.add_argument("--page", type=str, help="Synchroniser une page spécifique")
    parser.add_argument("--init-index", action="store_true", help="Initialiser l'index local sans modifier les wikis")
    parser.add_argument("--no-delete", action="store_true", help="Désactiver la propagation des suppressions")
    parser.add_argument(
        "--conflict",
        choices=["merge_then_newest", "merge_only", "abort", "local", "fandom"],
        default="merge_then_newest",
        help="Stratégie en cas de modification concurrente (défaut: fusion 3-voies puis plus récent)",
    )
    parser.add_argument("--namespaces", type=str, default="0", help="Espaces de noms à synchroniser (ex: 0 ou 0,10)")

    args = parser.parse_args()
    ns_list = [int(x.strip()) for x in args.namespaces.split(",") if x.strip().isdigit()]

    syncer = BidirectionalSync(
        dry_run=args.dry_run,
        allow_delete=not args.no_delete,
        conflict_strategy=args.conflict,
    )

    if not syncer.login():
        print("Erreur d'authentification.")
        sys.exit(1)

    if args.init_index:
        syncer.init_index(namespaces=ns_list)
        return

    syncer.sync_namespaces(namespaces=ns_list, target_page=args.page)


if __name__ == "__main__":
    main()
