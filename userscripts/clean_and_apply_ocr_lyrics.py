#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
userscripts/clean_and_apply_ocr_lyrics.py
Normalise les paroles extraites par OCR Tesseract (et complétées si besoin par les
sous-titres YouTube capturés en parallèle) puis les publie de façon sécurisée sur les deux wikis.
"""

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
from client import MediaWikiClient
from dotenv_utils import load_dotenv
from normalize_lyrics_spacing import format_sarah_lyrics
from ocr_youtube_lyrics import is_placeholder_lyrics
from sync_lyrics_batch import format_time

load_dotenv()

CACHE_FILE = os.path.join(os.path.dirname(__file__), "..", "cache", "ocr_lyrics_results.json")
CLEAN_CACHE_FILE = os.path.join(os.path.dirname(__file__), "..", "cache", "ocr_lyrics_cleaned.json")

MODELS = ("gemini-2.5-flash", "gemini-3-flash-preview", "gemini-flash-latest")


def fetch_ytptube_audio_index():
    """Récupère l'index vid -> (folder, filename) des MP3 déjà archivés sur YTPTube."""
    yt_url = os.environ.get("YTPTUBE_URL", "").rstrip("/")
    yt_user = os.environ.get("YTPTUBE_USER", "lfavole")
    yt_key = os.environ.get("YTPTUBE_API_KEY", "")
    if not yt_url or not yt_key:
        return {}
    auth = base64.b64encode(f"{yt_user}:{yt_key}".encode("utf-8")).decode("ascii")
    hdrs = {"Authorization": f"Basic {auth}", "User-Agent": "SarahWikiBot/1.0"}
    index = {}
    for pg in range(1, 15):
        try:
            req = urllib.request.Request(f"{yt_url}/api/history?type=done&per_page=50&page={pg}", headers=hdrs)
            with urllib.request.urlopen(req, timeout=15) as resp:
                hd = json.loads(resp.read().decode("utf-8"))
        except Exception:
            break
        for it in hd.get("items", []):
            fn = it.get("filename")
            vid = it.get("id")
            if fn and vid:
                index[vid] = (it.get("folder", "/sarah").strip("/"), fn)
        if not hd.get("pagination", {}).get("has_next"):
            break
    return index


def download_ytptube_mp3(vid: str, ytp_index: dict) -> bytes:
    info = ytp_index.get(vid)
    if not info:
        return b""
    yt_url = os.environ.get("YTPTUBE_URL", "").rstrip("/")
    yt_user = os.environ.get("YTPTUBE_USER", "lfavole")
    yt_key = os.environ.get("YTPTUBE_API_KEY", "")
    auth = base64.b64encode(f"{yt_user}:{yt_key}".encode("utf-8")).decode("ascii")
    hdrs = {"Authorization": f"Basic {auth}", "User-Agent": "SarahWikiBot/1.0"}
    folder, fn = info
    rel = f"{folder}/{fn}" if folder else fn
    dl_url = f"{yt_url}/api/download/{urllib.parse.quote(rel)}"
    try:
        req = urllib.request.Request(dl_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
        if 10_000 <= len(data) <= 18_000_000:
            return data
    except Exception:
        pass
    return b""


def call_gemini_json(prompt: str, api_key: str, audio_bytes: bytes = b"", audio_mime: str = "audio/mpeg"):
    last_err = None
    parts = []
    if audio_bytes:
        parts.append({"inlineData": {"mimeType": audio_mime, "data": base64.b64encode(audio_bytes).decode("ascii")}})
    parts.append({"text": prompt})

    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        body = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        for attempt in range(4):
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                txt = data["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(txt), model
            except urllib.error.HTTPError as e:
                last_err = f"{model} HTTP {e.code}"
                if e.code in (429, 500, 502, 503, 504):
                    time.sleep(5 * (attempt + 1))
                    continue
                break
            except Exception as e:
                last_err = f"{model} {e}"
                time.sleep(3)
    raise RuntimeError(f"Gemini failed: {last_err}")


def clean_song_lyrics_with_gemini(entry: dict, api_key: str, ytp_index: dict = None) -> dict:
    title = entry["title"]
    vid = entry.get("vid")
    dur_s = int(entry.get("duration_s") or entry.get("duration") or 0)
    ocr_lines = entry.get("extracted_lines") or []
    yt_caps = entry.get("yt_captions") or []
    ref_txt = entry.get("reference_text") or ""

    audio_bytes = b""
    if ytp_index and vid and (len(yt_caps) < 10 or len(ocr_lines) < 15):
        audio_bytes = download_ytptube_mp3(vid, ytp_index)

    ocr_txt = "\n".join(f"[{x['t_ms']/1000:.2f}s] {x['text']}" for x in ocr_lines)
    caps_txt = "\n".join(f"[{x['t_ms']/1000:.2f}s] {x['text']}" for x in yt_caps) if yt_caps else "(aucun sous-titre YouTube disponible)"

    audio_note = (
        "3) L'audio MP3 complet de la chanson (joint en pièce audio) : écoute-le pour retrouver tout mot coupé/manquant en bord d'écran ou entre deux captures OCR, vérifier les refrains complets et caler le timecode exact.\n"
        if audio_bytes
        else ""
    )
    ref_section = f"\n=== RÉFÉRENCE TEXTUELLE COMPLÉMENTAIRE (paroles fan/Smule) ===\n{ref_txt}\n" if ref_txt else ""
    dur_rule = (
        f"- CONTRAINTE TEMPORELLE : la chanson dure {dur_s}s au total. Tous les `t_s` doivent provenir des repères OCR/sous-titres (ou de l'audio) et rester STRICTEMENT inférieurs à {max(dur_s - 1, 10)}s.\n"
        if dur_s > 0
        else ""
    )

    prompt = (
        f"Tu reconstitues fidèlement les paroles de Sara'h pour « {title} » à partir :\n"
        "1) Des captures OCR Tesseract prises sur la vidéo YouTube (source visuelle PRIORITAIRE pour l'orthographe exacte et les timecodes réels),\n"
        "2) Des sous-titres YouTube disponibles (pour repérer un mot coupé en bord d'écran ou confirmer un mot OCR corrompu),\n"
        f"{audio_note}\n"
        "RÈGLES ABSOLUES :\n"
        "- Conserve UNIQUEMENT les paroles réellement chantées présentes dans les sources fournies. N'invente JAMAIS de vers.\n"
        "- RÈGLE D'OR : quand un mot est clairement lisible dans l'OCR, privilégie son orthographe visuelle (ex: 'Mettons nos âmes ensemble' plutôt qu'une confusion homophone) ; utilise les sous-titres/l'audio pour compléter les mots manquants ou coupés (ex: 'partager avec [toi]', 'en train de [m'effondrer]').\n"
        "- Supprime TOUS les cartons d'intro/outro non chantés, y compris le titre de la chanson ou sa traduction française affiché en carton titre au début (t < 8s), les noms d'artistes originaux, 'Sara'h', 'Cover', 'French Version', 'Remix', abonnements/réseaux, ainsi que les marqueurs `[Musique]` / `[chant]`.\n"
        "- Corrige les coquilles évidentes d'OCR/ASR (accentuation française, apostrophes, casse naturelle en phrase, mots collés).\n"
        "- Supprime les résidus tronqués de fondu qui répètent un bout du vers précédent.\n"
        "- Regroupe les fragments coupés sur plusieurs lignes courtes en vers naturels complets.\n"
        f"{dur_rule}"
        "- Pour chaque vers, indique `t_s` (en secondes, float, correspondant au timecode de début du vers chanté) et `text`.\n"
        "- Insère un élément `{\"t_s\": null, \"text\": \"\"}` entre les strophes/refrains pour une présentation claire.\n"
        "- Retourne un JSON strict : {\"valid\": true/false, \"lines\": [{\"t_s\": 7.46, \"text\": \"...\"}, ...]}\n"
        "  (mets `valid: false` si les données ne contiennent pas de vraies paroles exploitables).\n\n"
        f"=== OCR TESSERACT ===\n{ocr_txt or '(vide)'}\n\n"
        f"=== SOUS-TITRES YOUTUBE ===\n{caps_txt}\n"
        f"{ref_section}"
    )
    parsed, model_used = call_gemini_json(prompt, api_key, audio_bytes=audio_bytes)
    if isinstance(parsed, list):
        parsed = {"valid": len(parsed) >= 10, "lines": parsed}
    return {
        "title": title,
        "vid": vid,
        "model": model_used,
        "used_audio": bool(audio_bytes),
        "valid": bool(parsed.get("valid", True)),
        "lines": parsed.get("lines") or [],
    }


def lines_to_wikitext(lines_list) -> str:
    raw = []
    for item in lines_list:
        txt = (item.get("text") or "").strip()
        if not txt:
            if raw and raw[-1] != "":
                raw.append("")
            continue
        t_s = item.get("t_s")
        if t_s is not None:
            t_ms = max(0, int(round(float(t_s) * 1000)))
            raw.append(f'<span class="lrc-tag">{format_time(t_ms)}</span> {txt}')
        else:
            raw.append(txt)
    while raw and raw[-1] == "":
        raw.pop()
    return format_sarah_lyrics("\n".join(raw))


def main():
    apply_changes = "--apply" in sys.argv
    refresh_cache = "--refresh" in sys.argv
    limit = 0
    offset = 0
    workers = 4
    titles_filter = []
    include_caps_only = "--include-caps-only" in sys.argv

    for arg in sys.argv[1:]:
        if arg.startswith("--limit="):
            limit = int(arg.split("=", 1)[1])
        elif arg.startswith("--offset="):
            offset = int(arg.split("=", 1)[1])
        elif arg.startswith("--workers="):
            workers = max(1, int(arg.split("=", 1)[1]))
        elif arg.startswith("--titles="):
            titles_filter = [x.strip() for x in arg.split("=", 1)[1].split("||") if x.strip()]

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY manquant")

    ytp_index = fetch_ytptube_audio_index()
    print(f"Index audio YTPTube chargé : {len(ytp_index)} fichiers MP3 disponibles")

    cache = json.load(open(CACHE_FILE, "r", encoding="utf-8"))
    candidates = []
    for r in cache.get("results", []):
        if r.get("status") == "OCR_OK":
            candidates.append(r)
        elif include_caps_only and (len(r.get("yt_captions") or []) >= 20 or r.get("vid") in ytp_index):
            candidates.append(r)

    if titles_filter:
        wanted = set(titles_filter)
        candidates = [c for c in candidates if c["title"] in wanted]
    else:
        candidates = candidates[offset : (offset + limit if limit > 0 else None)]

    clean_cache = {}
    if os.path.exists(CLEAN_CACHE_FILE):
        try:
            clean_cache = json.load(open(CLEAN_CACHE_FILE, "r", encoding="utf-8"))
        except Exception:
            clean_cache = {}

    client = MediaWikiClient(dual_sync=apply_changes)
    if apply_changes and not client.login():
        raise RuntimeError("Échec de connexion aux wikis")

    print(f"=== Nettoyage/Application OCR sur {len(candidates)} chansons | apply={apply_changes} | workers={workers} ===")

    to_process = [
        entry for entry in candidates
        if refresh_cache or not clean_cache.get(entry["title"]) or not clean_cache[entry["title"]].get("lines")
    ]
    if to_process:
        cache_lock = threading.Lock()
        done_n = 0

        def _worker(ent):
            return ent["title"], clean_song_lyrics_with_gemini(ent, api_key, ytp_index=ytp_index)

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_worker, ent) for ent in to_process]
            for fut in as_completed(futs):
                try:
                    t_res, cln = fut.result()
                except Exception as err:
                    print(f"[!] Erreur Gemini: {err}", flush=True)
                    continue
                with cache_lock:
                    done_n += 1
                    clean_cache[t_res] = cln
                    with open(CLEAN_CACHE_FILE, "w", encoding="utf-8") as f:
                        json.dump(clean_cache, f, ensure_ascii=False, indent=2)
                    nl = sum(1 for x in (cln.get("lines") or []) if (x.get("text") or "").strip())
                    tag = "+AUDIO" if cln.get("used_audio") else ""
                    print(f"  [Gemini {done_n}/{len(to_process)}] {t_res} -> valid={cln.get('valid')} | {nl} vers ({cln.get('model')}{tag})", flush=True)

    applied = 0
    for i, entry in enumerate(candidates, 1):
        title = entry["title"]
        cleaned = clean_cache.get(title)
        if not cleaned:
            print(f"[{i}/{len(candidates)}] {title} -> MANQUANT", flush=True)
            continue

        lyric_lines = [x for x in cleaned.get("lines", []) if (x.get("text") or "").strip()]
        tag_audio = "+AUDIO" if cleaned.get("used_audio") else ""
        print(f"[{i}/{len(candidates)}] {title} -> valid={cleaned.get('valid')} | {len(lyric_lines)} vers ({cleaned.get('model')}{tag_audio})", flush=True)
        if not cleaned.get("valid") or len(lyric_lines) < 10:
            continue

        new_div_body = lines_to_wikitext(cleaned["lines"])
        if not apply_changes:
            if i <= 3:
                print("--- APERÇU ---")
                print("\n".join(new_div_body.splitlines()[:12]))
            continue

        def _apply(latest_wt: str, _st: dict, body=new_div_body):
            if not latest_wt or not is_placeholder_lyrics(latest_wt):
                return latest_wt
            m_div = re.search(r'(==\s*Paroles\s*==\s*<div[^>]*>)(.*?)(</div>)', latest_wt, re.DOTALL)
            if m_div:
                return latest_wt[: m_div.start(2)] + "\n" + body + "\n" + latest_wt[m_div.end(2) :]
            cat_match = re.search(r"(\n\[\[Catégorie:)", latest_wt)
            paroles_block = f'\n== Paroles ==\n<div class="sarah-lyrics">\n{body}\n</div>\n'
            if cat_match:
                pos = cat_match.start()
                return latest_wt[:pos] + paroles_block + latest_wt[pos:]
            return latest_wt + "\n" + paroles_block

        if client.safe_update_page(
            title,
            _apply,
            summary=f"Ajout des paroles synchronisées par OCR vidéo Tesseract ({len(lyric_lines)} vers)",
        ):
            applied += 1

    print(f"Terminé : {applied}/{len(candidates)} pages mises à jour.")


if __name__ == "__main__":
    main()
