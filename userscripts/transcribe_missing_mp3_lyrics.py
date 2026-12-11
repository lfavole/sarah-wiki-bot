#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
userscripts/transcribe_missing_mp3_lyrics.py
Télécharge l'audio en MP3 (YTPTube, yt-dlp, ou archive vidéo Wayback Machine)
pour les chansons encore sans paroles sur le wiki, découpe en segments courts
et envoie l'audio à Gemini pour transcription horodatée puis publication sur
les deux wikis (Local <-> Fandom).
"""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
from client import MediaWikiClient
from dotenv_utils import load_dotenv
from ocr_youtube_lyrics import extract_yt_id, is_placeholder_lyrics
from clean_and_apply_ocr_lyrics import (
    MODELS,
    download_ytptube_mp3,
    fetch_ytptube_audio_index,
    lines_to_wikitext,
)

load_dotenv()


def fetch_missing_songs_all(client: MediaWikiClient, canon_vids: dict):
    all_titles = []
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
        all_titles.extend([x["title"] for x in res.get("query", {}).get("allpages", [])])
        apcont = res.get("continue", {}).get("apcontinue", "")
        if not apcont:
            break

    missing = []
    for i in range(0, len(all_titles), 50):
        batch = all_titles[i : i + 50]
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "prop": "revisions",
                "rvprop": "content",
                "rvslots": "main",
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
            if title == "Règles de contribution":
                continue
            revs = pd.get("revisions") or []
            if not revs:
                continue
            wt = revs[0].get("slots", {}).get("main", {}).get("*", "")
            if wt.lstrip().upper().startswith("#REDIRECT"):
                continue
            cleaned = re.sub(r"<nowiki>.*?</nowiki>", "", wt, flags=re.S | re.I)
            if not re.search(r"\{\{\s*Infobox\s+Chanson|\[\[\s*Catégorie:\s*(Chansons|Reprises)", cleaned, re.I):
                continue
            if not is_placeholder_lyrics(wt):
                continue
            vid = extract_yt_id(wt, title, canon_vids)
            wb_ids = re.findall(r"wayback-fakeurl\.archive\.org/yt/([A-Za-z0-9_-]{11})", wt)
            missing.append({"title": title, "vid": vid, "wb_ids": list(dict.fromkeys(wb_ids))})

    missing.sort(key=lambda x: x["title"])
    return missing


def download_mp3_any_source(vid: str, wb_ids: list, ytp_index: dict, workdir: str) -> str:
    mp3_path = os.path.join(workdir, "audio.mp3")
    if vid and vid in ytp_index:
        data = download_ytptube_mp3(vid, ytp_index)
        if data:
            with open(mp3_path, "wb") as f:
                f.write(data)
            return mp3_path

    if vid and shutil.which("yt-dlp"):
        out_tpl = os.path.join(workdir, "ytdl.%(ext)s")
        subprocess.run(
            ["yt-dlp", "-x", "--audio-format", "mp3", "--audio-quality", "2", "-o", out_tpl, f"https://www.youtube.com/watch?v={vid}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=90,
        )
        dl_mp3 = os.path.join(workdir, "ytdl.mp3")
        if os.path.exists(dl_mp3) and os.path.getsize(dl_mp3) > 10_000:
            shutil.move(dl_mp3, mp3_path)
            return mp3_path

    if shutil.which("ffmpeg"):
        for wvid in ([vid] if vid else []) + wb_ids:
            if not wvid:
                continue
            cdx_url = f"https://web.archive.org/cdx/search/cdx?output=json&limit=2&url=wayback-fakeurl.archive.org/yt/{wvid}"
            try:
                rows = json.loads(
                    urllib.request.urlopen(
                        urllib.request.Request(cdx_url, headers={"User-Agent": "SarahWikiBot/1.0"}),
                        timeout=15,
                    )
                    .read()
                    .decode("utf-8")
                )
                if len(rows) <= 1:
                    continue
                wb_media = f"https://web.archive.org/web/2oe_/http://wayback-fakeurl.archive.org/yt/{wvid}"
                raw_path = os.path.join(workdir, "wb_media")
                with urllib.request.urlopen(urllib.request.Request(wb_media, headers={"User-Agent": "SarahWikiBot/1.0"}), timeout=60) as r:
                    with open(raw_path, "wb") as f:
                        f.write(r.read())
                subprocess.run(
                    ["ffmpeg", "-y", "-i", raw_path, "-vn", "-acodec", "libmp3lame", "-q:a", "2", mp3_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True,
                )
                if os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 10_000:
                    return mp3_path
            except Exception:
                continue
    return ""


def get_audio_duration(mp3_path: str) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", mp3_path],
        text=True,
    ).strip()
    return float(out)


def transcribe_mp3_with_gemini(title: str, mp3_path: str, api_key: str) -> list:
    dur = get_audio_duration(mp3_path)
    chunk_s = 65
    all_lines = []
    with tempfile.TemporaryDirectory() as tmpd:
        start = 0
        while start < dur:
            span = min(chunk_s, dur - start)
            seg_path = os.path.join(tmpd, f"seg_{start}.mp3")
            subprocess.run(
                ["ffmpeg", "-y", "-i", mp3_path, "-ss", str(start), "-t", str(span), "-c", "copy", seg_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            b64 = base64.b64encode(open(seg_path, "rb").read()).decode("ascii")
            prompt = (
                f"Extrait audio de {span:.1f} secondes (de 0.0 à {span:.1f}) de la chanson « {title} » par Sara'h.\n"
                "Transcris MOT À MOT UNIQUEMENT les paroles réellement chantées dans cet extrait, sans rien inventer.\n"
                f"Indique pour chaque vers `t_s` (float en secondes RELATIVES entre 0.0 et {span:.1f}, strictement < {span:.1f}) et `text`.\n"
                "Retourne un JSON strict : {\"lines\": [{\"t_s\": 0.0, \"text\": \"...\"}]}"
            )
            parsed = None
            for model in MODELS:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                body = {
                    "contents": [{"parts": [{"inlineData": {"mimeType": "audio/mpeg", "data": b64}}, {"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                }
                for att in range(3):
                    try:
                        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
                        with urllib.request.urlopen(req, timeout=60) as resp:
                            data = json.loads(resp.read().decode("utf-8"))
                        parsed = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
                        break
                    except urllib.error.HTTPError as e:
                        if e.code in (429, 500, 502, 503, 504):
                            time.sleep(4 * (att + 1))
                            continue
                        break
                    except Exception:
                        time.sleep(2)
                if parsed is not None:
                    break
            items = parsed.get("lines", []) if isinstance(parsed, dict) else (parsed or [])
            for it in items:
                txt = (it.get("text") or "").strip()
                t_rel = it.get("t_s")
                if not txt:
                    continue
                if t_rel is not None and 0 <= float(t_rel) <= span:
                    all_lines.append({"t_s": round(start + float(t_rel), 2), "text": txt})
            start += chunk_s
    return all_lines


def main():
    apply_changes = "--apply" in sys.argv
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if apply_changes and not api_key:
        raise RuntimeError("GEMINI_API_KEY manquant")

    canon = json.load(open("canonical_songs_ready.json", "r", encoding="utf-8"))
    canon_vids = {
        c.get("title"): c.get("youtube_id")
        for c in (canon if isinstance(canon, list) else canon.get("songs", []))
        if isinstance(c, dict)
    }

    client = MediaWikiClient(dual_sync=apply_changes)
    if not client.login():
        raise RuntimeError("Échec de connexion aux wikis")

    ytp_index = fetch_ytptube_audio_index()
    missing = fetch_missing_songs_all(client, canon_vids)
    print(f"Chansons encore sans paroles : {len(missing)} | Index YTPTube : {len(ytp_index)} MP3")

    updated = 0
    for item in missing:
        title = item["title"]
        vid = item["vid"]
        wb_ids = item["wb_ids"]
        print(f"-> {title} (vid={vid or 'aucun'}, wayback={wb_ids})")
        if not apply_changes:
            continue
        with tempfile.TemporaryDirectory() as tmpd:
            mp3_path = download_mp3_any_source(vid, wb_ids, ytp_index, tmpd)
            if not mp3_path:
                print("   Aucun MP3 téléchargeable.")
                continue
            lines = transcribe_mp3_with_gemini(title, mp3_path, api_key)
            if len(lines) < 8:
                print(f"   Transcription trop courte ({len(lines)} vers), ignorée.")
                continue
            body = lines_to_wikitext(lines)

            def _apply(latest_wt: str, _st: dict, b=body):
                if not latest_wt or not is_placeholder_lyrics(latest_wt):
                    return latest_wt
                m_div = re.search(r'(==\s*Paroles\s*==\s*<div[^>]*>)(.*?)(</div>)', latest_wt, re.DOTALL)
                if m_div:
                    return latest_wt[: m_div.start(2)] + "\n" + b + "\n" + latest_wt[m_div.end(2) :]
                return latest_wt

            if client.safe_update_page(title, _apply, summary=f"Ajout des paroles transcrites par Gemini depuis MP3 ({len(lines)} vers)"):
                updated += 1

    print(f"Terminé : {updated}/{len(missing)} pages mises à jour.")


if __name__ == "__main__":
    main()
