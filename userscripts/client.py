#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
client.py - MediaWiki Client avec verrouillage optimiste (basetimestamp / starttimestamp),
vérification de révision (expected_revid / expected_sha1), fusion 3-voies en cas de conflit,
support strict des marqueurs d'automatisation et synchronisation simultanée sur les 2 wikis
(Wiki local + Fandom).
"""

import os
import difflib
import io
import json
import re
import time
import urllib.parse
import urllib.request
import uuid
from http.cookiejar import CookieJar
from typing import Callable, Dict, Optional, Tuple

try:
    from userscripts.dotenv_utils import load_dotenv
except ImportError:
    from dotenv_utils import load_dotenv

load_dotenv()

LOCAL_API_URL = os.environ.get("WIKI_LOCAL_API_URL", "https://sarah-wiki.lfavole.fr/api.php")
LOCAL_USER = os.environ.get("WIKI_LOCAL_USER", "Aistudio@Google_AI_Studio")
LOCAL_PASS = os.environ.get("WIKI_LOCAL_PASS", "")

_fandom_domain = os.environ.get("FANDOM_DOMAIN", "sarah.fandom.com")
_raw_fandom_path = os.environ.get("FANDOM_PATH", "/fr").strip("/")
_fandom_path = f"/{_raw_fandom_path}" if _raw_fandom_path else ""
_default_fandom_api = f"https://{_fandom_domain}{_fandom_path}/api.php"
FANDOM_API_URL = os.environ.get("WIKI_FANDOM_API_URL") or _default_fandom_api
FANDOM_USER = os.environ.get("WIKI_FANDOM_USER") or os.environ.get("FANDOM_USER") or "Lfavole@Google_AI_Studio"
FANDOM_PASS = os.environ.get("WIKI_FANDOM_PASS") or os.environ.get("FANDOM_PASS") or ""


class EditConflictError(Exception):
    """Levée lorsqu'un conflit d'édition ne peut pas être fusionné automatiquement sans risque."""


def three_way_merge(base_text: str, remote_text: str, our_text: str) -> Tuple[Optional[str], bool]:
    """
    Fusion ligne par ligne à 3 voies (ancêtre commun `base_text`, version distante `remote_text`,
    version locale `our_text`).

    Retourne `(merged_text, has_conflict)`:
      - Si aucune zone modifiée ne se chevauche : `(merged_text, False)`
      - Si les mêmes lignes ont été modifiées différemment : `(None, True)` afin d'éviter tout écrasement.
    """
    if remote_text == base_text:
        return our_text, False
    if our_text == base_text:
        return remote_text, False
    if remote_text == our_text:
        return our_text, False

    base_lines = base_text.splitlines(keepends=True)
    remote_lines = remote_text.splitlines(keepends=True)
    our_lines = our_text.splitlines(keepends=True)

    def _collect_edits(target_lines):
        sm = difflib.SequenceMatcher(None, base_lines, target_lines, autojunk=False)
        edits = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag != "equal":
                edits.append((i1, i2, target_lines[j1:j2]))
        return edits

    remote_edits = _collect_edits(remote_lines)
    our_edits = _collect_edits(our_lines)

    # Vérifier qu'aucun bloc modifié ne se chevauche de façon incompatible
    out = []
    pos = 0
    ri = 0
    oi = 0

    while ri < len(remote_edits) or oi < len(our_edits):
        r_cur = remote_edits[ri] if ri < len(remote_edits) else None
        o_cur = our_edits[oi] if oi < len(our_edits) else None

        if r_cur and o_cur:
            r1, r2, r_rep = r_cur
            o1, o2, o_rep = o_cur

            # Cas d'insertion pure au même point
            if r1 == r2 and o1 == o2 and r1 == o1:
                if pos < r1:
                    out.extend(base_lines[pos:r1])
                if r_rep == o_rep:
                    out.extend(r_rep)
                else:
                    # Fusion d'insertions non identiques : conserver les deux blocs dans l'ordre si disjoints
                    seen = set(r_rep)
                    out.extend(r_rep)
                    out.extend([ln for ln in o_rep if ln not in seen])
                pos = r1
                ri += 1
                oi += 1
                continue

            # Chevauchement réel de modifications
            r_end = max(r2, r1 + 1) if r2 > r1 else r1
            o_end = max(o2, o1 + 1) if o2 > o1 else o1
            overlap = (
                (r1 < o2 and o1 < r2)
                or (r1 == r2 and o1 <= r1 < o2)
                or (o1 == o2 and r1 <= o1 < r2)
            )
            if overlap:
                if r1 == o1 and r2 == o2 and r_rep == o_rep:
                    if pos < r1:
                        out.extend(base_lines[pos:r1])
                    out.extend(r_rep)
                    pos = r2
                    ri += 1
                    oi += 1
                    continue
                return None, True

            if r1 <= o1:
                if pos < r1:
                    out.extend(base_lines[pos:r1])
                out.extend(r_rep)
                pos = r2
                ri += 1
            else:
                if pos < o1:
                    out.extend(base_lines[pos:o1])
                out.extend(o_rep)
                pos = o2
                oi += 1
        elif r_cur:
            r1, r2, r_rep = r_cur
            if pos < r1:
                out.extend(base_lines[pos:r1])
            out.extend(r_rep)
            pos = r2
            ri += 1
        elif o_cur:
            o1, o2, o_rep = o_cur
            if pos < o1:
                out.extend(base_lines[pos:o1])
            out.extend(o_rep)
            pos = o2
            oi += 1

    if pos < len(base_lines):
        out.extend(base_lines[pos:])

    return "".join(out), False


def _safe_json_loads(text: str):
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        s_idx = text.find('{')
        if s_idx != -1:
            try:
                obj, _ = json.JSONDecoder().raw_decode(text[s_idx:])
                return obj
            except Exception:
                pass
        raise


class BaseWikiInstance:
    def __init__(self, name: str, api_url: str, user: str, password: str, user_agent: str = "SaraHBot/2.0"):
        self.name = name
        self.api_url = api_url
        self.user = user
        self.password = password
        self.user_agent = user_agent
        self.cj = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))
        self.csrf_token = None

    def login(self) -> bool:
        for attempt in range(3):
            try:
                url_token = f"{self.api_url}?action=query&meta=tokens&type=login&format=json"
                req1 = urllib.request.Request(url_token, headers={"User-Agent": self.user_agent})
                with self.opener.open(req1, timeout=25) as r:
                    data1 = _safe_json_loads(r.read().decode("utf-8"))
                login_token = data1.get("query", {}).get("tokens", {}).get("logintoken")

                if not login_token:
                    print(f"[{self.name}] Erreur : Impossible d'obtenir le jeton de connexion.")
                    return False

                login_data = urllib.parse.urlencode({
                    "action": "login",
                    "lgname": self.user,
                    "lgpassword": self.password,
                    "lgtoken": login_token,
                    "format": "json"
                }).encode("utf-8")

                req2 = urllib.request.Request(self.api_url, data=login_data, headers={"User-Agent": self.user_agent})
                with self.opener.open(req2, timeout=25) as r:
                    data2 = _safe_json_loads(r.read().decode("utf-8"))
                if data2.get("login", {}).get("result") != "Success":
                    print(f"[{self.name}] Erreur de connexion : {data2}")
                    return False

                url_csrf = f"{self.api_url}?action=query&meta=tokens&format=json"
                req3 = urllib.request.Request(url_csrf, headers={"User-Agent": self.user_agent})
                with self.opener.open(req3, timeout=25) as r:
                    data3 = _safe_json_loads(r.read().decode("utf-8"))
                self.csrf_token = data3.get("query", {}).get("tokens", {}).get("csrftoken")

                return bool(self.csrf_token)
            except Exception as e:
                print(f"[{self.name}] Exception lors de la connexion (tentative {attempt + 1}/3) : {e}")
                if attempt < 2:
                    time.sleep(2 * (attempt + 1))
        return False

    def get_page_state(self, title: str) -> Dict:
        """
        Retourne l'état complet d'une page pour le verrouillage optimiste :
        {exists, title, pageid, revid, timestamp, curtimestamp, sha1, text}
        """
        params = urllib.parse.urlencode({
            "action": "query",
            "prop": "revisions",
            "rvprop": "content|ids|timestamp|sha1",
            "curtimestamp": "1",
            "titles": title,
            "format": "json"
        })
        url = f"{self.api_url}?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        state = {
            "exists": False,
            "title": title,
            "pageid": None,
            "revid": None,
            "timestamp": None,
            "curtimestamp": None,
            "sha1": None,
            "text": ""
        }
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
                with self.opener.open(req, timeout=45) as resp:
                    data = _safe_json_loads(resp.read().decode("utf-8"))
                state["curtimestamp"] = data.get("curtimestamp")
                pages = data.get("query", {}).get("pages", {})
                for pid, pdata in pages.items():
                    if pid == "-1" or "missing" in pdata:
                        return state
                    revs = pdata.get("revisions", [])
                    rev = revs[0] if revs else {}
                    state["exists"] = True
                    state["title"] = pdata.get("title", title)
                    state["pageid"] = int(pid)
                    state["revid"] = rev.get("revid")
                    state["timestamp"] = rev.get("timestamp")
                    state["sha1"] = rev.get("sha1")
                    state["text"] = rev.get("*", "")
                    return state
                return state
            except Exception as e:
                if attempt == 2:
                    print(f"[{self.name}] Erreur lecture état {title} : {e}")
                else:
                    time.sleep(1.5 * (attempt + 1))
        return state

    def get_revision_wikitext(self, revid: int) -> Optional[str]:
        """Récupère le wikitext exact d'une révision passée (utile comme ancêtre commun 3-voies)."""
        if not revid:
            return None
        params = urllib.parse.urlencode({
            "action": "query",
            "revids": str(revid),
            "prop": "revisions",
            "rvprop": "content",
            "format": "json"
        })
        url = f"{self.api_url}?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
                with self.opener.open(req, timeout=45) as resp:
                    data = _safe_json_loads(resp.read().decode("utf-8"))
                pages = data.get("query", {}).get("pages", {})
                for pid, pdata in pages.items():
                    if pid == "-1":
                        continue
                    revs = pdata.get("revisions", [])
                    if revs:
                        return revs[0].get("*")
                return None
            except Exception as e:
                if attempt == 1:
                    print(f"[{self.name}] Erreur lecture révision {revid} : {e}")
                else:
                    time.sleep(1.5)
        return None

    def get_article_wikitext(self, title: str) -> str:
        return self.get_page_state(title)["text"]

    def _resolve_conflict(
        self,
        title: str,
        base_text: Optional[str],
        latest_state: Dict,
        intended_text: str,
        transform_fn: Optional[Callable[[str, Dict], Optional[str]]],
        merge_fn: Optional[Callable[[Optional[str], str, str], Optional[str]]],
    ) -> Tuple[Optional[str], bool]:
        """
        Tente de résoudre un conflit en recalculant via `transform_fn`, `merge_fn` ou fusion 3-voies.
        Retourne `(new_text, ok_to_proceed)`.
        """
        latest_text = latest_state.get("text", "")
        if transform_fn is not None:
            recomputed = transform_fn(latest_text, latest_state)
            return recomputed, True

        if merge_fn is not None:
            merged = merge_fn(base_text, latest_text, intended_text)
            if merged is None:
                return None, False
            return merged, True

        if base_text is not None:
            merged, has_conflict = three_way_merge(base_text, latest_text, intended_text)
            if has_conflict or merged is None:
                print(
                    f"[{self.name}] CONFLIT NON RÉSOLU sur '{title}' : "
                    f"les mêmes lignes ont été modifiées entre-temps. Écriture annulée par sécurité."
                )
                return None, False
            print(f"[{self.name}] Fusion 3-voies réussie sur '{title}' (modifications externes préservées).")
            return merged, True

        print(
            f"[{self.name}] CONFLIT DÉTECTÉ sur '{title}' sans base de référence ni transform_fn : "
            f"annulation pour éviter d'écraser les modifications récentes."
        )
        return None, False

    def create_or_edit_page(
        self,
        title: str,
        text: str,
        summary: str = "Mise à jour via userscript",
        basetimestamp: Optional[str] = None,
        starttimestamp: Optional[str] = None,
        expected_revid: Optional[int] = None,
        expected_sha1: Optional[str] = None,
        base_text: Optional[str] = None,
        transform_fn: Optional[Callable[[str, Dict], Optional[str]]] = None,
        merge_fn: Optional[Callable[[Optional[str], str, str], Optional[str]]] = None,
        max_conflict_retries: int = 3,
        create_only: bool = False,
    ) -> bool:
        """
        Édite ou crée une page avec verrouillage optimiste strict :
        - Vérifie `expected_revid` / `expected_sha1` avant écriture si fournis.
        - Envoie systématiquement `basetimestamp` et `starttimestamp` à MediaWiki pour que le
          serveur rejette atomiquement toute écriture si la page a changé entre la vérification et l'envoi.
        - En cas de changement détecté ou `editconflict`, tente de fusionner les modifications puis réessaie.
        """
        cur_state = None
        if basetimestamp is None or starttimestamp is None or expected_revid is not None or expected_sha1 is not None:
            cur_state = self.get_page_state(title)

            # Vérification explicite contre la version attendue
            rev_mismatch = expected_revid is not None and cur_state.get("revid") != expected_revid
            sha_mismatch = expected_sha1 is not None and cur_state.get("sha1") != expected_sha1
            text_mismatch = (
                base_text is not None
                and cur_state.get("exists")
                and cur_state.get("text") != base_text
            )

            if rev_mismatch or sha_mismatch or text_mismatch:
                print(
                    f"[{self.name}] Version modifiée entre-temps sur '{title}' "
                    f"(attendu revid={expected_revid}/sha1={expected_sha1}, "
                    f"actuel revid={cur_state.get('revid')}/sha1={cur_state.get('sha1')})."
                )
                resolved_text, ok_merge = self._resolve_conflict(
                    title, base_text, cur_state, text, transform_fn, merge_fn
                )
                if not ok_merge:
                    return False
                if resolved_text is None:
                    return True
                text = resolved_text

            basetimestamp = cur_state.get("timestamp") if cur_state.get("exists") else None
            starttimestamp = cur_state.get("curtimestamp")
            if cur_state.get("exists"):
                base_text = cur_state.get("text")

        # Si rien n'a changé par rapport à la base connue et que la page existe
        if cur_state and cur_state.get("exists") and text == cur_state.get("text"):
            return True

        conflict_retries = 0
        rate_attempt = 0

        while True:
            if not self.csrf_token:
                if not self.login():
                    time.sleep(2)
                    rate_attempt += 1
                    if rate_attempt >= 5:
                        return False
                    continue

            payload = {
                "action": "edit",
                "title": title,
                "text": text,
                "summary": summary,
                "token": self.csrf_token,
                "format": "json"
            }
            if basetimestamp:
                payload["basetimestamp"] = basetimestamp
            if starttimestamp:
                payload["starttimestamp"] = starttimestamp
            if create_only:
                payload["createonly"] = "1"

            edit_data = urllib.parse.urlencode(payload).encode("utf-8")
            req_edit = urllib.request.Request(self.api_url, data=edit_data, headers={"User-Agent": self.user_agent})

            try:
                with self.opener.open(req_edit, timeout=35) as resp:
                    data = _safe_json_loads(resp.read().decode("utf-8"))

                if "error" in data:
                    err = data["error"]
                    code = err.get("code")

                    if code == "editconflict":
                        conflict_retries += 1
                        if conflict_retries > max_conflict_retries:
                            print(f"[{self.name}] Abandon après {max_conflict_retries} conflits d'édition successifs sur '{title}'.")
                            return False
                        print(
                            f"[{self.name}] Conflit d'édition atomique (editconflict) détecté sur '{title}' "
                            f"(tentative {conflict_retries}/{max_conflict_retries}) — relecture et fusion..."
                        )
                        latest_state = self.get_page_state(title)
                        resolved_text, ok_merge = self._resolve_conflict(
                            title, base_text, latest_state, text, transform_fn, merge_fn
                        )
                        if not ok_merge:
                            return False
                        if resolved_text is None or (latest_state.get("exists") and resolved_text == latest_state.get("text")):
                            return True
                        text = resolved_text
                        basetimestamp = latest_state.get("timestamp") if latest_state.get("exists") else None
                        starttimestamp = latest_state.get("curtimestamp")
                        base_text = latest_state.get("text")
                        continue

                    if code == "articleexists" and create_only:
                        print(f"[{self.name}] '{title}' a été créée entre-temps (createonly).")
                        return False

                    if code == "ratelimited" or "ratelimit" in str(err).lower():
                        rate_attempt += 1
                        if rate_attempt > 7:
                            return False
                        wait_s = min(30, 5 * rate_attempt)
                        print(f"[{self.name}] Rate limit atteint sur {title}, attente de {wait_s}s (tentative {rate_attempt}/7)...")
                        time.sleep(wait_s)
                        continue

                    if code in ("badtoken", "notoken"):
                        self.csrf_token = None
                        rate_attempt += 1
                        if rate_attempt > 5:
                            return False
                        time.sleep(1)
                        continue

                    print(f"[{self.name}] Erreur API lors de l'édition de {title}: {err}")
                    return False

                if self.name == "Local":
                    self.purge_cache([title])
                return True
            except Exception as e:
                rate_attempt += 1
                if rate_attempt > 5:
                    return False
                print(f"[{self.name}] Exception lors de l'édition de {title} (tentative {rate_attempt}): {e}")
                time.sleep(2)

    def safe_update_page(
        self,
        title: str,
        transform_fn: Callable[[str, Dict], Optional[str]],
        summary: str = "Mise à jour sécurisée avec vérification de version",
        max_conflict_retries: int = 3,
    ) -> bool:
        """
        Lit l'état courant de `title`, applique `transform_fn(current_text, state)`, et écrit
        avec `basetimestamp` + `starttimestamp` + réévaluation automatique en cas de conflit.
        """
        state = self.get_page_state(title)
        new_text = transform_fn(state["text"], state)
        if new_text is None or (state["exists"] and new_text == state["text"]):
            return True

        return self.create_or_edit_page(
            title=title,
            text=new_text,
            summary=summary,
            basetimestamp=state["timestamp"] if state["exists"] else None,
            starttimestamp=state["curtimestamp"],
            expected_revid=state["revid"],
            expected_sha1=state["sha1"],
            base_text=state["text"],
            transform_fn=transform_fn,
            max_conflict_retries=max_conflict_retries,
        )

    def delete_page(self, title: str, reason: str = "Suppression de page demandée") -> bool:
        if not self.csrf_token:
            if not self.login():
                return False

        del_data = urllib.parse.urlencode({
            "action": "delete",
            "title": title,
            "reason": reason,
            "token": self.csrf_token,
            "format": "json"
        }).encode("utf-8")

        req_del = urllib.request.Request(self.api_url, data=del_data, headers={"User-Agent": self.user_agent})
        try:
            with self.opener.open(req_del, timeout=30) as resp:
                data = _safe_json_loads(resp.read().decode("utf-8"))
                if "error" in data:
                    print(f"[{self.name}] Erreur API lors de la suppression de {title}: {data['error']}")
                    return False
                if self.name == "Local":
                    self.purge_cache([title])
                return True
        except Exception as e:
            print(f"[{self.name}] Exception lors de la suppression de {title}: {e}")
            return False

    def file_exists(self, filename: str) -> bool:
        if not filename:
            return False
        clean_name = filename.replace("Fichier:", "").replace("File:", "")
        url = f"{self.api_url}?action=query&titles=File:{urllib.parse.quote(clean_name)}&prop=imageinfo&format=json"
        req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        try:
            with self.opener.open(req, timeout=30) as resp:
                data = _safe_json_loads(resp.read().decode("utf-8"))
                pages = data.get("query", {}).get("pages", {})
                for pid, pinfo in pages.items():
                    if int(pid) > 0 and "imageinfo" in pinfo:
                        return True
        except Exception as e:
            print(f"[{self.name}] Exception file_exists ({filename}): {e}")
        return False

    def upload_file(self, filename: str, file_bytes: bytes, comment: str = "Upload de fichier", ignorewarnings: bool = True) -> bool:
        if not self.csrf_token:
            if not self.login():
                return False

        clean_name = filename.replace("Fichier:", "").replace("File:", "")
        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
        for attempt in range(4):
            if not self.csrf_token and not self.login():
                time.sleep(2)
                continue

            parts = [
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"action\"\r\n\r\nupload\r\n",
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"filename\"\r\n\r\n{clean_name}\r\n",
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"comment\"\r\n\r\n{comment}\r\n",
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"ignorewarnings\"\r\n\r\n{1 if ignorewarnings else 0}\r\n",
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"format\"\r\n\r\njson\r\n",
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"token\"\r\n\r\n{self.csrf_token}\r\n",
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{clean_name}\"\r\nContent-Type: image/jpeg\r\n\r\n"
            ]

            body = io.BytesIO()
            for p in parts:
                body.write(p.encode("utf-8"))
            body.write(file_bytes)
            body.write(f"\r\n--{boundary}--\r\n".encode("utf-8"))
            data = body.getvalue()

            headers = {
                "User-Agent": self.user_agent,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(data))
            }

            req = urllib.request.Request(self.api_url, data=data, headers=headers)
            try:
                with self.opener.open(req, timeout=45) as resp:
                    res = _safe_json_loads(resp.read().decode("utf-8"))
                    if res.get("upload", {}).get("result") == "Success":
                        print(f"[{self.name}] Upload réussi : {clean_name}")
                        return True
                    err = res.get("error", res.get("upload", {}))
                    code = err.get("code", "") if isinstance(err, dict) else ""
                    if code in ("badtoken", "notoken"):
                        self.csrf_token = None
                        time.sleep(1)
                        continue
                    if code == "ratelimited" or "ratelimit" in str(err).lower():
                        wait_s = 6 * (attempt + 1)
                        print(f"[{self.name}] Rate limit upload ({clean_name}), attente {wait_s}s...")
                        time.sleep(wait_s)
                        continue
                    print(f"[{self.name}] Erreur upload ({clean_name}): {err}")
                    return False
            except Exception as e:
                print(f"[{self.name}] Exception upload ({clean_name}) (tentative {attempt + 1}/4): {e}")
                if attempt < 3:
                    time.sleep(3 * (attempt + 1))
        return False

    def get_all_pages_metadata(self, namespace: int = 0) -> dict:
        """
        Retourne un dictionnaire {titre: {pageid, title, revid, timestamp, sha1, size}}
        utilisant l'API génératrice MediaWiki (rapide et paginé).
        """
        pages_dict = {}
        apcontinue = None
        while True:
            params = {
                "action": "query",
                "generator": "allpages",
                "gapnamespace": str(namespace),
                "gaplimit": "500",
                "prop": "revisions",
                "rvprop": "ids|timestamp|sha1|size",
                "format": "json"
            }
            if apcontinue:
                params["gapcontinue"] = apcontinue

            url = f"{self.api_url}?{urllib.parse.urlencode(params)}"
            page_ok = False
            data = {}
            for attempt in range(4):
                req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
                try:
                    with self.opener.open(req, timeout=30) as resp:
                        data = _safe_json_loads(resp.read().decode("utf-8"))
                    page_ok = True
                    break
                except Exception as e:
                    print(f"[{self.name}] Exception get_all_pages_metadata (tentative {attempt + 1}/4): {e}")
                    if attempt < 3:
                        time.sleep(2 * (attempt + 1))
            if not page_ok:
                break
            query_pages = data.get("query", {}).get("pages", {})
            for pid, pinfo in query_pages.items():
                title = pinfo.get("title")
                revs = pinfo.get("revisions", [])
                rev = revs[0] if revs else {}
                pages_dict[title] = {
                    "pageid": int(pid),
                    "title": title,
                    "revid": rev.get("revid"),
                    "timestamp": rev.get("timestamp"),
                    "sha1": rev.get("sha1"),
                    "size": rev.get("size", 0)
                }
            if "continue" in data and "gapcontinue" in data["continue"]:
                apcontinue = data["continue"]["gapcontinue"]
            else:
                break
        return pages_dict

    def purge_cache(self, titles: list) -> bool:
        if not titles:
            return True
        if not self.csrf_token:
            if not self.login():
                return False

        user_agents = [self.user_agent]
        if self.name == "Local":
            user_agents.append(
                "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
            )

        all_ok = True
        for i in range(0, len(titles), 30):
            batch = titles[i : i + 30]
            titles_str = "|".join(batch)
            data = urllib.parse.urlencode({
                "action": "purge",
                "titles": titles_str,
                "forcelinkupdate": "1",
                "format": "json"
            }).encode("utf-8")

            for ua in user_agents:
                req = urllib.request.Request(self.api_url, data=data, headers={"User-Agent": ua})
                try:
                    with self.opener.open(req, timeout=30) as resp:
                        res = _safe_json_loads(resp.read().decode("utf-8"))
                        if "purge" not in res:
                            all_ok = False
                except Exception as e:
                    print(f"[{self.name}] Erreur purge : {e}")
                    all_ok = False
        return all_ok


class MediaWikiClient:
    """
    Client unifié pour modifier les 2 wikis (Local et Fandom) simultanément
    avec vérification de version et fusion automatique en cas de conflit.
    """
    def __init__(self, dual_sync: bool = True):
        self.dual_sync = dual_sync
        self.local = BaseWikiInstance("Local", LOCAL_API_URL, LOCAL_USER, LOCAL_PASS)
        self.fandom = BaseWikiInstance("Fandom", FANDOM_API_URL, FANDOM_USER, FANDOM_PASS)
        # Compatibilité ascendante
        self.api_url = self.local.api_url
        self.user = self.local.user
        self.password = self.local.password
        self.opener = self.local.opener
        self.csrf_token = None

    def login(self) -> bool:
        ok_local = self.local.login()
        self.csrf_token = self.local.csrf_token
        if self.dual_sync:
            ok_fandom = self.fandom.login()
            return ok_local and ok_fandom
        return ok_local

    def _target_title(self, target_name: str, title: str) -> str:
        if target_name == "Fandom" and title == "Accueil":
            return "Wiki Sara'h"
        if target_name == "Local" and title == "Wiki Sara'h":
            return "Accueil"
        return title

    def get_page_state(self, title: str) -> Dict:
        state = self.local.get_page_state(self._target_title("Local", title))
        if not state["exists"] and self.dual_sync:
            state = self.fandom.get_page_state(self._target_title("Fandom", title))
        return state

    def get_article_wikitext(self, title: str) -> str:
        txt = self.local.get_article_wikitext(self._target_title("Local", title))
        if not txt and self.dual_sync:
            txt = self.fandom.get_article_wikitext(self._target_title("Fandom", title))
        return txt

    def safe_update_page(
        self,
        title: str,
        transform_fn: Callable[[str, Dict], Optional[str]],
        summary: str = "Mise à jour sécurisée simultanée des wikis",
        max_conflict_retries: int = 3,
    ) -> bool:
        """
        Applique `transform_fn` indépendamment sur Local et Fandom avec verrouillage optimiste
        (`basetimestamp` / `starttimestamp`) et recalcul automatique en cas de conflit sur l'un ou l'autre wiki.
        """
        local_title = self._target_title("Local", title)
        ok_local = self.local.safe_update_page(
            local_title, transform_fn, summary=summary, max_conflict_retries=max_conflict_retries
        )
        print(f"[Local] {'Succès' if ok_local else 'Échec'} : {local_title}")

        ok_fandom = True
        if self.dual_sync:
            fandom_title = self._target_title("Fandom", title)
            ok_fandom = self.fandom.safe_update_page(
                fandom_title, transform_fn, summary=summary, max_conflict_retries=max_conflict_retries
            )
            print(f"[Fandom] {'Succès' if ok_fandom else 'Échec'} : {fandom_title}")

        return ok_local and ok_fandom

    def create_or_edit_page(
        self,
        title: str,
        text: str,
        summary: str = "Mise à jour simultanée des wikis",
        base_text: Optional[str] = None,
        expected_revid: Optional[int] = None,
        expected_sha1: Optional[str] = None,
        create_only: bool = False,
        transform_fn: Optional[Callable[[str, Dict], Optional[str]]] = None,
        merge_fn: Optional[Callable[[Optional[str], str, str], Optional[str]]] = None,
    ) -> bool:
        if transform_fn is not None:
            return self.safe_update_page(title, transform_fn, summary=summary)

        local_title = self._target_title("Local", title)
        ok_local = self.local.create_or_edit_page(
            local_title,
            text,
            summary=summary,
            expected_revid=expected_revid,
            expected_sha1=expected_sha1,
            create_only=create_only,
            base_text=base_text,
            merge_fn=merge_fn,
        )
        print(f"[Local] {'Succès' if ok_local else 'Échec'} : {local_title}")

        ok_fandom = True
        if self.dual_sync:
            fandom_title = self._target_title("Fandom", title)
            fandom_text = re.sub(r'https?://bit\.ly/\S+', '', text)
            # Sur Fandom, ne pas appliquer expected_revid local (les revid diffèrent entre les deux wikis)
            ok_fandom = self.fandom.create_or_edit_page(
                fandom_title,
                fandom_text,
                summary=summary,
                create_only=create_only,
                base_text=base_text,
                merge_fn=merge_fn,
            )
            print(f"[Fandom] {'Succès' if ok_fandom else 'Échec'} : {fandom_title}")

        return ok_local and ok_fandom

    def edit_between_markers(
        self,
        title: str,
        start_marker: str,
        end_marker: str,
        new_content: str,
        summary: str = "Mise à jour automatique (section ciblée)",
    ) -> bool:
        """
        Remplace le contenu entre `start_marker` et `end_marker` avec verrouillage optimiste :
        si une autre modification survient entre la lecture et l'enregistrement, relit la page et
        réapplique le remplacement entre marqueurs en préservant le reste de la page.
        """
        targets = [self.local]
        if self.dual_sync:
            targets.append(self.fandom)

        all_ok = True
        for target in targets:
            target_title = self._target_title(target.name, title)

            def _apply_marker(current_text: str, _state: Dict) -> Optional[str]:
                if not current_text:
                    print(f"[{target.name}] Impossible de trouver l'article {target_title} pour modification par marqueurs.")
                    return None
                idx_start = current_text.find(start_marker)
                if idx_start == -1:
                    print(f"[{target.name}] Marqueur début {start_marker} non trouvé dans {target_title}.")
                    return None
                idx_end = current_text.find(end_marker, idx_start + len(start_marker))
                if idx_end == -1:
                    print(f"[{target.name}] Marqueur fin {end_marker} non trouvé dans {target_title}.")
                    return None
                updated_text = (
                    current_text[:idx_start + len(start_marker)]
                    + "\n"
                    + new_content.strip()
                    + "\n"
                    + current_text[idx_end:]
                )
                if updated_text.strip() == current_text.strip():
                    print(f"[{target.name}] {target_title} déjà à jour.")
                    return current_text
                return updated_text

            state = target.get_page_state(target_title)
            if not state["exists"] or state["text"].find(start_marker) == -1 or state["text"].find(end_marker) == -1:
                _apply_marker(state["text"], state)
                all_ok = False
                continue

            ok = target.safe_update_page(target_title, _apply_marker, summary=summary)
            print(f"[{target.name}] {'Succès' if ok else 'Échec'} : {target_title} (section)")
            if not ok:
                all_ok = False

        return all_ok

    def delete_page(self, title: str, reason: str = "Suppression de page demandée") -> bool:
        local_title = self._target_title("Local", title)
        ok_local = self.local.delete_page(local_title, reason)
        ok_fandom = True
        if self.dual_sync:
            fandom_title = self._target_title("Fandom", title)
            ok_fandom = self.fandom.delete_page(fandom_title, reason)
        return ok_local and ok_fandom

    def purge_cache(self, titles: list) -> bool:
        local_titles = [self._target_title("Local", t) for t in titles]
        ok_local = self.local.purge_cache(local_titles)
        ok_fandom = True
        if self.dual_sync:
            fandom_titles = [self._target_title("Fandom", t) for t in titles]
            ok_fandom = self.fandom.purge_cache(fandom_titles)
        return ok_local and ok_fandom

    def file_exists(self, filename: str) -> bool:
        exists_local = self.local.file_exists(filename)
        if not self.dual_sync:
            return exists_local
        exists_fandom = self.fandom.file_exists(filename)
        return exists_local and exists_fandom

    def upload_file(self, filename: str, file_bytes: bytes, comment: str = "Upload de fichier", ignorewarnings: bool = True) -> bool:
        ok_local = self.local.upload_file(filename, file_bytes, comment, ignorewarnings)
        ok_fandom = True
        if self.dual_sync:
            ok_fandom = self.fandom.upload_file(filename, file_bytes, comment, ignorewarnings)
        return ok_local and ok_fandom
