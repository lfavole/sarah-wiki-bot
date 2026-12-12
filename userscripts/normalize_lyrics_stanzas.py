#!/usr/bin/env python3
"""
userscripts/normalize_lyrics_stanzas.py
Restructure et normalise les strophes et refrains des chansons du Wiki Sara'h.
Sépare les strophes par \n\n et relie les vers intra-strophe par <br />.
Validation stricte : aucun vers, mot, ponctuation ou tag LRC altéré, omis ou dupliqué.
"""

import os
import sys
import re
import json
import time
import urllib.request
import urllib.error

sys.path.insert(0, os.path.dirname(__file__))
from client import MediaWikiClient

MODELS = ("gemini-2.5-flash", "gemini-3-flash-preview", "gemini-flash-latest")


def call_gemini_stanzas(title: str, lines: list, api_key: str):
    numbered = "\n".join(f"{i+1}: {l}" for i, l in enumerate(lines))
    prompt = f"""Tu es un éditeur musical francophone expert de l'œuvre de la chanteuse Sara'h.
Voici les {len(lines)} vers de la chanson « {title} », numérotés de 1 à {len(lines)} :

{numbered}

Détermine le découpage exact en strophes (couplets, pré-refrains, refrains, ponts, outros) selon la structure poétique et musicale de la chanson.
Règles impératives :
1. Chaque vers du numéro 1 au numéro {len(lines)} doit appartenir à EXACTEMENT UNE strophe.
2. Couverture totale et continue : la première strophe commence à 1, la dernière termine à {len(lines)}, chaque strophe suivante commence à (end de la précédente + 1). Aucun vers sauté, aucun doublon.
3. Vise des strophes équilibrées de 2 à 8 vers (par exemple un couplet de 4 vers, un refrain de 4 à 6 vers, un pré-refrain de 2 à 4 vers).
4. Renvoie UNIQUEMENT un objet JSON avec la clé "stanzas" :
{{
  "stanzas": [
    {{"type": "couplet", "start": 1, "end": 4}},
    {{"type": "pre-refrain", "start": 5, "end": 8}},
    {{"type": "refrain", "start": 9, "end": 14}}
  ]
}}"""

    parts = [{"text": prompt}]
    last_err = None

    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        body_req = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        for attempt in range(3):
            req = urllib.request.Request(
                url,
                data=json.dumps(body_req).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                txt = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(txt)
                return parsed, model
            except urllib.error.HTTPError as e:
                last_err = f"{model} HTTP {e.code}"
                if e.code in (429, 500, 502, 503, 504):
                    time.sleep(3 * (attempt + 1))
                    continue
                break
            except (TimeoutError, urllib.error.URLError) as e:
                last_err = f"{model} {e}"
                time.sleep(3 * (attempt + 1))
            except Exception as e:
                last_err = f"{model} {e}"
                time.sleep(2)
    raise RuntimeError(f"Gemini failed for '{title}': {last_err}")


def validate_and_build_lyrics(lines: list, stanzas_spec: list) -> str:
    """Vérifie la couverture 1..N stricte et construit le texte des paroles."""
    if not stanzas_spec:
        raise ValueError("Liste de strophes vide")

    n = len(lines)
    expected_start = 1
    blocks = []

    for idx, s in enumerate(stanzas_spec):
        start = int(s.get("start", 0))
        end = int(s.get("end", 0))

        if start != expected_start:
            raise ValueError(f"Strophe {idx+1} invalide : commence à {start}, attendu {expected_start}")
        if end < start or end > n:
            raise ValueError(f"Strophe {idx+1} invalide : fin {end} hors bornes [{start}, {n}]")

        stanza_lines = lines[start - 1 : end]
        # intra-strophe : vers reliés par <br />
        block_text = "<br />\n".join(stanza_lines)
        blocks.append(block_text)
        expected_start = end + 1

    if expected_start != n + 1:
        raise ValueError(f"Dernière strophe termine à {expected_start-1}, attendu {n}")

    # strophes séparées par une ligne vide
    return "\n\n".join(blocks)


def process_song(client: MediaWikiClient, title: str, api_key: str, dry_run: bool = False):
    page = client.local.get_page_state(title)
    if not page.get("exists"):
        return False, "page non trouvée sur le wiki local"

    text = page.get("text", "")
    m = re.search(r'(<div class=[\"\']sarah-lyrics[\"\']>)(.*?)(</div>)', text, flags=re.DOTALL)
    if not m:
        return False, "balise sarah-lyrics absente"

    opening = m.group(1)
    body = m.group(2).strip()
    closing = m.group(3)

    lines = [l.strip() for l in re.split(r'<br\s*/?>|\n', body) if l.strip()]
    if len(lines) < 6:
        return False, f"trop peu de vers ({len(lines)})"

    # Appel Gemini
    spec, model = call_gemini_stanzas(title, lines, api_key)
    stanzas = spec.get("stanzas", [])

    # Validation et construction
    new_body = validate_and_build_lyrics(lines, stanzas)

    # Vérification d'intégrité absolue : même séquence de vers
    old_raw = [l.strip() for l in re.split(r'<br\s*/?>|\n', body) if l.strip()]
    new_raw = [l.strip() for l in re.split(r'<br\s*/?>|\n', new_body) if l.strip()]
    if old_raw != new_raw:
        raise AssertionError(f"Divergence de vers pour {title} ! Anciens={len(old_raw)}, Nouveaux={len(new_raw)}")

    new_lyrics_tag = f"{opening}\n{new_body}\n{closing}"
    new_text = text[:m.start()] + new_lyrics_tag + text[m.end():]

    if dry_run:
        return True, f"OK (dry-run, {len(stanzas)} strophes via {model})"

    def _transform(cur_text, cur_state=None):
        m2 = re.search(r'(<div class=[\"\']sarah-lyrics[\"\']>)(.*?)(</div>)', cur_text, flags=re.DOTALL)
        if not m2:
            return cur_text
        return cur_text[:m2.start()] + new_lyrics_tag + cur_text[m2.end():]

    ok = client.safe_update_page(
        title,
        _transform,
        summary=f"Structuration des strophes et refrains ({len(stanzas)} strophes)",
    )
    return ok, f"OK ({len(stanzas)} strophes via {model})"


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--titles", type=str, default="")
    args = parser.parse_args()

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("Erreur: GEMINI_API_KEY requis")
        sys.exit(1)

    client = MediaWikiClient(dual_sync=True)

    if args.titles:
        targets = [t.strip() for t in args.titles.split(",") if t.strip()]
    else:
        # Charger sync_index.json pour trouver les chansons nécessitant une restructuration
        with open("userscripts/sync_index.json") as f:
            idx = json.load(f)

        candidates = []
        for t in idx.keys():
            if ":" in t and not t.startswith("Catégorie:"):
                continue
            if t in ("Accueil", "Wiki Sara'h", "Sara'h", "Princess Sarah", "Nico Staf", "Layah"):
                continue
            p = client.local.get_page_state(t)
            if not p.get("exists"):
                continue
            txt = p.get("text", "")
            m = re.search(r'<div class=[\"\']sarah-lyrics[\"\']>(.*?)</div>', txt, flags=re.DOTALL)
            if not m:
                continue
            body = m.group(1).strip()
            paras = [p.strip() for p in re.split(r'\n\s*\n', body) if p.strip()]
            lines = [l.strip() for l in re.split(r'<br\s*/?>|\n', body) if l.strip()]
            l_cnt = len(lines)
            p_cnt = len(paras)
            if l_cnt < 12:
                continue
            if p_cnt >= 10 and p_cnt >= l_cnt * 0.75:
                candidates.append((t, "every_line", l_cnt, p_cnt))
            elif p_cnt <= 2:
                candidates.append((t, "giant_blocks_<=2", l_cnt, p_cnt))
            elif p_cnt == 3 and l_cnt >= 25:
                candidates.append((t, "giant_blocks_3", l_cnt, p_cnt))
            elif p_cnt == 4 and l_cnt >= 40:
                candidates.append((t, "giant_blocks_4", l_cnt, p_cnt))

        # Trier en priorisant every_line puis giant_blocks
        candidates.sort(key=lambda x: (0 if x[1] == "every_line" else (1 if "2" in x[1] else 2), -x[2]))
        targets = [c[0] for c in candidates]

    if args.limit > 0:
        targets = targets[:args.limit]

    print(f"Chansons à traiter : {len(targets)}")
    success_count = 0
    fail_count = 0

    for i, title in enumerate(targets):
        print(f"[{i+1}/{len(targets)}] {title} ...", end=" ", flush=True)
        try:
            ok, msg = process_song(client, title, api_key, dry_run=args.dry_run)
            if ok:
                print(f"SUCCÈS: {msg}")
                success_count += 1
            else:
                print(f"ÉCHEC: {msg}")
                fail_count += 1
        except Exception as e:
            print(f"ERREUR: {e}")
            fail_count += 1
        time.sleep(0.5)

    print(f"\nTerminé: {success_count} réussis, {fail_count} échecs sur {len(targets)}")
