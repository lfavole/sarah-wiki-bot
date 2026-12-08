#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
userscripts/normalize_lyrics_spacing.py
Normalise la mise en page des blocs <div class="sarah-lyrics"> sur les deux wikis :
- Supprime les lignes vides et <br /> superflus en début/fin de bloc et en fin de strophe
  (évite le double interligne <br /></p> sous MediaWiki).
- Ajoute une ligne vide autour du refrain (balises explicites ou blocs répétés >= 3 lignes)
  pour les paroles qui formaient un bloc compact unique.
"""

import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
from client import MediaWikiClient


def _norm_line(s: str) -> str:
    s = re.sub(r"<[^>]+>|\[[0-9:.]+\]", "", s).strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]+", "", s).strip()


def _similar_line(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    wa, wb = set(a.split()), set(b.split())
    if not wa or not wb:
        return False
    return len(wa & wb) / max(len(wa), len(wb)) >= 0.78


def format_sarah_lyrics(body: str) -> str:
    raw_lines = [l.rstrip() for l in body.splitlines()]
    while raw_lines and not re.sub(r"<br\s*/?>", "", raw_lines[0]).strip():
        raw_lines.pop(0)
    while raw_lines and not re.sub(r"<br\s*/?>", "", raw_lines[-1]).strip():
        raw_lines.pop()
    if not raw_lines:
        return body.strip()

    cleaned = []
    for l in raw_lines:
        s = re.sub(r"<br\s*/?>$", "", l.strip()).strip()
        if not s:
            if cleaned and cleaned[-1] is not None:
                cleaned.append(None)
        else:
            cleaned.append(s)
    while cleaned and cleaned[0] is None:
        cleaned.pop(0)
    while cleaned and cleaned[-1] is None:
        cleaned.pop()

    has_stanzas = any(x is None for x in cleaned)
    if not has_stanzas and len(cleaned) >= 8:
        marker_idxs = [
            i
            for i, l in enumerate(cleaned)
            if re.match(
                r"^\[?(couplet|refrain|pont|intro|outro|pré-refrain|pre-refrain|chorus|verse|bridge)\b",
                re.sub(r"<[^>]+>|\[[0-9:.]+\]", "", l).strip(),
                re.I,
            )
        ]
        breaks = set()
        if marker_idxs:
            for idx in marker_idxs:
                if idx > 0:
                    breaks.add(idx)
        else:
            norms = [_norm_line(l) for l in cleaned]
            n = len(norms)
            best_block = None
            for blen in range(min(14, n // 2), 2, -1):
                found = False
                for start in range(n - blen + 1):
                    if any(len(norms[start + k]) < 5 for k in range(blen)):
                        continue
                    occ = [start]
                    j = start + blen
                    while j <= n - blen:
                        if all(_similar_line(norms[start + k], norms[j + k]) for k in range(blen)):
                            occ.append(j)
                            j += blen
                        else:
                            j += 1
                    if len(occ) >= 2:
                        best_block = (blen, occ)
                        found = True
                        break
                if found:
                    break
            if best_block:
                blen, occ = best_block
                for pos in occ:
                    if pos > 0:
                        breaks.add(pos)
                    if pos + blen < n:
                        breaks.add(pos + blen)
        if breaks:
            rebuilt = []
            for i, l in enumerate(cleaned):
                if i in breaks and rebuilt and rebuilt[-1] is not None:
                    rebuilt.append(None)
                rebuilt.append(l)
            cleaned = rebuilt

    out = []
    for i, l in enumerate(cleaned):
        if l is None:
            out.append("")
        else:
            next_is_line = i + 1 < len(cleaned) and cleaned[i + 1] is not None
            out.append(f"{l}<br />" if next_is_line else l)
    return "\n".join(out)


def main():
    dry_run = "--dry-run" in sys.argv
    offset = 0
    limit = 0
    for a in sys.argv[1:]:
        if a.startswith("--offset="):
            offset = int(a.split("=", 1)[1])
        elif a.startswith("--limit="):
            limit = int(a.split("=", 1)[1])

    client = MediaWikiClient(dual_sync=not dry_run)
    if not client.login():
        print("[!] Échec d'authentification MediaWiki.")
        sys.exit(1)

    pages = []
    apcont = ""
    while True:
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "list": "allpages",
                "apnamespace": "0",
                "apfilterredir": "nonredirects",
                "aplimit": "500",
                "apcontinue": apcont,
                "format": "json",
            }
        )
        req = urllib.request.Request(
            f"{client.local.api_url}?{params}",
            headers={"User-Agent": client.local.user_agent},
        )
        res = json.loads(client.local.opener.open(req, timeout=30).read().decode("utf-8"))
        pages.extend([x["title"] for x in res.get("query", {}).get("allpages", [])])
        apcont = res.get("continue", {}).get("apcontinue", "")
        if not apcont:
            break

    to_update = []
    for i in range(0, len(pages), 15):
        batch = pages[i : i + 15]
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "prop": "revisions",
                "rvprop": "content",
                "titles": "|".join(batch),
                "format": "json",
            }
        )
        req = urllib.request.Request(
            f"{client.local.api_url}?{params}",
            headers={"User-Agent": client.local.user_agent},
        )
        res = json.loads(client.local.opener.open(req, timeout=45).read().decode("utf-8"))
        for pd in res.get("query", {}).get("pages", {}).values():
            title = pd.get("title", "")
            wt = pd.get("revisions", [{}])[0].get("*", "")
            m = re.search(r'(<div\s+class=["\']sarah-lyrics["\']>)(.*?)(</div>)', wt, re.DOTALL)
            if not m:
                continue
            cur_inner = m.group(2)
            new_inner = "\n" + format_sarah_lyrics(cur_inner) + "\n"
            if new_inner != cur_inner:
                to_update.append(title)

    to_update.sort()
    total_found = len(to_update)
    if offset or limit:
        to_update = to_update[offset : (offset + limit if limit else None)]

    print(f"Pages <div class='sarah-lyrics'> à normaliser : {len(to_update)} (sur {total_found})")
    if dry_run:
        print("Aperçu :", to_update[:20])
        return

    updated = 0
    for title in to_update:
        def _apply(latest_wt: str, _st: dict) -> str:
            if not latest_wt:
                return latest_wt
            m = re.search(r'(<div\s+class=["\']sarah-lyrics["\']>)(.*?)(</div>)', latest_wt, re.DOTALL)
            if not m:
                return latest_wt
            new_inner = "\n" + format_sarah_lyrics(m.group(2)) + "\n"
            if new_inner == m.group(2):
                return latest_wt
            return latest_wt[: m.start(2)] + new_inner + latest_wt[m.end(2) :]

        if client.safe_update_page(
            title,
            _apply,
            summary="Normalisation espacement paroles et séparation du refrain (ligne vide sans <br /> parasite)",
        ):
            updated += 1

    print(f"✓ Paroles normalisées sur {updated}/{len(to_update)} pages.")


if __name__ == "__main__":
    main()
