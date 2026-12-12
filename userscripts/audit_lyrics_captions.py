#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
userscripts/audit_lyrics_captions.py
Vérifie la cohérence des paroles du wiki avec les sous-titres YouTube (manuels ou automatiques)
en utilisant yt-dlp --dump-single-json (exécutable localement ou via le workflow VPN GitHub Actions).
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
from client import MediaWikiClient, _safe_json_loads
from sync_lyrics_batch import align_lyrics, clean_word


def extract_yt_ids_from_wikitext(wt: str):
    ids = []
    for pat in (
        r"\|\s*youtube_clip\s*=\s*\[https?://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})",
        r"\|\s*youtube_music\s*=\s*\[https?://(?:music\.)?youtube\.com/watch\?v=([A-Za-z0-9_-]{11})",
        r"watch\?v=([A-Za-z0-9_-]{11})",
    ):
        for m in re.finditer(pat, wt):
            vid = m.group(1)
            if vid not in ids:
                ids.append(vid)
    return ids


def _pick_json3_url(tracks):
    if not tracks:
        return None
    for tr in tracks:
        if tr.get("ext") == "json3" and tr.get("url"):
            return tr["url"]
    for tr in tracks:
        if tr.get("url"):
            return tr["url"]
    return None


def _download_json3(url: str):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Accept-Language": "fr-FR,fr;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
    if not raw or raw.lstrip().startswith(b"<"):
        raise ValueError("HTML_OR_EMPTY_CAPTION_RESPONSE")
    return json.loads(raw.decode("utf-8"))


def fetch_captions_via_ytdlp(vid: str):
    """Récupère les sous-titres (fr manuel puis auto fr-orig/fr) et la durée via yt-dlp --dump-single-json."""
    url = f"https://www.youtube.com/watch?v={vid}"
    cmd = [
        "yt-dlp",
        "--skip-download",
        "--dump-single-json",
        "--no-warnings",
        "--ignore-no-formats-error",
        "--no-playlist",
        url,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    except Exception as e:
        return None, 180, f"YTDLP_ERR:{e}"

    if proc.returncode != 0 or not (proc.stdout or "").strip():
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = err[-1][:140] if err else f"rc={proc.returncode}"
        return None, 180, f"YTDLP_ERR:{msg}"

    try:
        info = json.loads(proc.stdout)
    except Exception as e:
        return None, 180, f"JSON_ERR:{e}"

    duration_s = int(info.get("duration") or 180)
    subtitles = info.get("subtitles") or {}
    auto_caps = info.get("automatic_captions") or {}

    # 1. Sous-titres manuels FR
    for lang in ("fr", "fr-FR", "fr-orig"):
        if lang in subtitles:
            cap_url = _pick_json3_url(subtitles[lang])
            if cap_url:
                try:
                    data = _download_json3(cap_url)
                    return data.get("events", []), duration_s, f"OK:manual:{lang}"
                except Exception as e:
                    return None, duration_s, f"CAP_DL_ERR:{e}"

    # 2. Sous-titres automatiques FR natifs (sans tlang=)
    for lang in ("fr-orig", "fr", "fr-FR"):
        if lang in auto_caps:
            cap_url = _pick_json3_url(auto_caps[lang])
            if cap_url and "tlang=" not in cap_url:
                try:
                    data = _download_json3(cap_url)
                    return data.get("events", []), duration_s, f"OK:auto:{lang}"
                except Exception as e:
                    return None, duration_s, f"CAP_DL_ERR:{e}"

    # 3. Autres sous-titres manuels ou auto natifs disponibles (ex: en-orig, es-orig) pour diagnostic
    native_auto = [
        k
        for k, tracks in auto_caps.items()
        if k.endswith("-orig") or (_pick_json3_url(tracks) and "tlang=" not in (_pick_json3_url(tracks) or ""))
    ]
    avail = {
        "manual": sorted(k for k in subtitles.keys() if k != "live_chat"),
        "auto_orig": sorted(native_auto)[:5],
    }
    return None, duration_s, f"NO_FR_CAPTIONS:{json.dumps(avail, ensure_ascii=False)}"


def events_to_text_words(events):
    words = []
    lines = []
    for ev in events or []:
        txt = "".join(s.get("utf8", "") for s in ev.get("segs", [])).strip()
        if txt:
            lines.append(txt)
            for w in txt.split():
                cw = clean_word(w)
                if cw:
                    words.append(cw)
    return words, lines


def _audit_one(item):
    idx, total, title, vid, body = item
    clean_body = re.sub(r"<[^>]+>|\[[0-9:.]+\]", "", body).strip()
    is_placeholder = (
        any(
            k in clean_body.lower()
            for k in (
                "en cours d'indexation",
                "attente de transcription",
                "paroles officielles de ",
            )
        )
        or len(clean_body) < 120
    )
    events, dur, status = fetch_captions_via_ytdlp(vid)
    if not status.startswith("OK") or not events:
        return idx, title, vid, {"title": title, "vid": vid, "status": status, "placeholder": is_placeholder}, None, None

    cap_words, cap_lines = events_to_text_words(events)
    if len(cap_words) < 25:
        return idx, title, vid, {"title": title, "vid": vid, "status": "CAPTIONS_TOO_SHORT", "source": status, "cap_words": len(cap_words), "placeholder": is_placeholder}, None, None

    if is_placeholder:
        ph = {
            "title": title,
            "vid": vid,
            "source": status,
            "cap_words": len(cap_words),
            "sample": " / ".join(cap_lines[:6]),
        }
        return idx, title, vid, {"title": title, "vid": vid, "status": "PLACEHOLDER_HAS_CAPTIONS", "source": status, "cap_words": len(cap_words)}, None, ph

    raw_lines = [l.strip() for l in body.splitlines() if l.strip()]
    wiki_words = [
        clean_word(w)
        for l in raw_lines
        for w in re.sub(r"<[^>]+>|\[[0-9:.]+\]", "", l).split()
        if clean_word(w)
    ]
    _, match_ratio = align_lyrics(raw_lines, events, dur)
    cap_set = set(cap_words)
    wiki_in_cap = sum(1 for w in wiki_words if w in cap_set) / max(1, len(wiki_words))
    len_ratio = len(wiki_words) / max(1, len(cap_words))

    entry = {
        "title": title,
        "vid": vid,
        "status": "CHECKED",
        "source": status,
        "match_ratio": round(match_ratio or 0.0, 3),
        "word_overlap": round(wiki_in_cap, 3),
        "len_ratio": round(len_ratio, 3),
        "wiki_words": len(wiki_words),
        "cap_words": len(cap_words),
        "cap_sample": " / ".join(cap_lines[:5]),
    }
    mismatch = entry if ((match_ratio or 0.0) < 0.50 or wiki_in_cap < 0.50 or len_ratio < 0.45) else None
    return idx, title, vid, entry, mismatch, None


def dump_targeted_videos(vids_csv: str):
    vids = [v.strip() for v in vids_csv.split(",") if v.strip()]
    out = {}
    for vid in vids:
        url = f"https://www.youtube.com/watch?v={vid}"
        cmd = [
            "yt-dlp",
            "--skip-download",
            "--dump-single-json",
            "--no-warnings",
            "--ignore-no-formats-error",
            "--no-playlist",
            url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
            if proc.returncode != 0 or not (proc.stdout or "").strip():
                out[vid] = {"error": (proc.stderr or proc.stdout or "").strip()[-200:]}
                continue
            info = json.loads(proc.stdout)
        except Exception as e:
            out[vid] = {"error": str(e)}
            continue

        subs = info.get("subtitles") or {}
        auto = info.get("automatic_captions") or {}
        entry = {
            "title": info.get("title"),
            "duration": info.get("duration"),
            "description": info.get("description") or "",
            "sub_langs": sorted(k for k in subs.keys() if k != "live_chat"),
            "auto_orig_langs": sorted(
                k for k, tracks in auto.items()
                if k.endswith("-orig") or (_pick_json3_url(tracks) and "tlang=" not in (_pick_json3_url(tracks) or ""))
            ),
            "tracks": {},
        }
        # Collect manual fr/en and native auto tracks (fr-orig, fr, en-orig, etc.)
        candidates = []
        for l in ("fr", "fr-FR", "fr-orig", "en", "en-orig"):
            if l in subs:
                candidates.append((f"manual:{l}", subs[l]))
        for l in ("fr-orig", "fr", "fr-FR", "en-orig", "en"):
            if l in auto:
                candidates.append((f"auto:{l}", auto[l]))
        for label, tracks in candidates:
            j3 = _pick_json3_url(tracks)
            if not j3:
                continue
            if label.startswith("auto:") and "tlang=" in j3:
                continue
            try:
                data = _download_json3(j3)
                evs = data.get("events", [])
                lines = []
                for ev in evs:
                    txt = "".join(s.get("utf8", "") for s in ev.get("segs", [])).strip()
                    if txt:
                        lines.append({"tStartMs": ev.get("tStartMs", 0), "text": txt})
                entry["tracks"][label] = lines
            except Exception as e:
                entry["tracks"][label] = {"error": str(e)}
        out[vid] = entry
        print(f"  [DUMP] {vid} ({entry['title']}): dur={entry['duration']}s, tracks={list(entry['tracks'].keys())}")

    os.makedirs("cache", exist_ok=True)
    with open("cache/targeted_captions_dump.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("Dump enregistré dans cache/targeted_captions_dump.json")


def main():
    limit = 0
    workers = 2
    dump_vids = ""
    for a in sys.argv[1:]:
        if a.startswith("--limit="):
            limit = int(a.split("=", 1)[1])
        elif a.startswith("--workers="):
            workers = max(1, int(a.split("=", 1)[1]))
        elif a.startswith("--dump-vids="):
            dump_vids = a.split("=", 1)[1].strip()

    if dump_vids:
        print(f"Dump ciblé sur {dump_vids}...")
        dump_targeted_videos(dump_vids)
        return

    client = MediaWikiClient(dual_sync=False)
    canon_vids = {}
    if os.path.exists("canonical_songs_ready.json"):
        for s in json.load(open("canonical_songs_ready.json", "r", encoding="utf-8")):
            t = s.get("canonicalTitle")
            vid = s.get("videoId") or (s.get("videos", [{}])[0].get("videoId") if s.get("videos") else None)
            if t and vid:
                canon_vids[t] = vid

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
        res = {}
        for attempt in range(3):
            try:
                req = urllib.request.Request(f"{client.local.api_url}?{params}", headers={"User-Agent": client.local.user_agent})
                res = _safe_json_loads(client.local.opener.open(req, timeout=30).read().decode("utf-8"))
                break
            except Exception:
                if attempt == 2:
                    raise
        pages.extend([x["title"] for x in res.get("query", {}).get("allpages", [])])
        apcont = res.get("continue", {}).get("apcontinue", "")
        if not apcont:
            break

    songs = []
    for i in range(0, len(pages), 15):
        batch = pages[i : i + 15]
        params = urllib.parse.urlencode(
            {"action": "query", "prop": "revisions", "rvprop": "content", "titles": "|".join(batch), "format": "json"}
        )
        res = {}
        for attempt in range(3):
            try:
                req = urllib.request.Request(f"{client.local.api_url}?{params}", headers={"User-Agent": client.local.user_agent})
                res = _safe_json_loads(client.local.opener.open(req, timeout=45).read().decode("utf-8"))
                break
            except Exception:
                if attempt == 2:
                    raise
        for pd in res.get("query", {}).get("pages", {}).values():
            title = pd.get("title", "")
            wt = pd.get("revisions", [{}])[0].get("*", "")
            if "{{Infobox Chanson" not in wt and "{{Infobox Song" not in wt:
                continue
            m = re.search(r'<div\s+class=["\']sarah-lyrics["\']>(.*?)</div>', wt, re.DOTALL)
            if not m:
                continue
            body = m.group(1)
            vids = extract_yt_ids_from_wikitext(wt)
            if not vids and title in canon_vids:
                vids = [canon_vids[title]]
            if not vids:
                continue
            songs.append((title, vids[0], body))

    songs.sort(key=lambda x: x[0])
    if limit > 0:
        songs = songs[:limit]

    print(f"Audit de cohérence paroles <-> sous-titres YouTube sur {len(songs)} chansons (workers={workers})...")
    tasks = [(idx, len(songs), title, vid, body) for idx, (title, vid, body) in enumerate(songs, 1)]
    results_map = {}
    mismatches = []
    placeholders_with_caps = []
    errors_sample = []

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_audit_one, t) for t in tasks]
        for fut in as_completed(futs):
            idx, title, vid, entry, mismatch, ph = fut.result()
            results_map[idx] = entry
            if mismatch:
                mismatches.append(mismatch)
                print(
                    f"  [ALERTE {idx}/{len(songs)}] {title} ({vid}) : "
                    f"align={mismatch['match_ratio']:.2f}, overlap={mismatch['word_overlap']:.2f}, "
                    f"len_ratio={mismatch['len_ratio']:.2f} ({mismatch['wiki_words']} vs {mismatch['cap_words']} mots)"
                )
            elif ph:
                placeholders_with_caps.append(ph)
                print(f"  [PLACEHOLDER+CAPS {idx}/{len(songs)}] {title} ({vid}) : {ph['cap_words']} mots ({ph['source']})")
            elif entry["status"].startswith(("YTDLP_ERR", "CAP_DL_ERR", "JSON_ERR")) and len(errors_sample) < 8:
                errors_sample.append(entry)
                print(f"  [ERR {idx}/{len(songs)}] {title} ({vid}) : {entry['status']}")

    results = [results_map[i] for i in sorted(results_map)]
    mismatches.sort(key=lambda x: x["title"])
    placeholders_with_caps.sort(key=lambda x: x["title"])

    checked_songs = sorted(
        [r for r in results if r["status"] == "CHECKED"],
        key=lambda x: min(x.get("match_ratio", 1.0), x.get("word_overlap", 1.0), x.get("len_ratio", 1.0)),
    )
    warnings_list = [
        r for r in checked_songs
        if r.get("match_ratio", 1.0) < 0.72 or r.get("word_overlap", 1.0) < 0.72 or r.get("len_ratio", 1.0) < 0.72
    ]

    summary = {
        "total_with_video": len(songs),
        "checked_real_lyrics": len(checked_songs),
        "no_fr_captions": sum(1 for r in results if str(r["status"]).startswith("NO_FR_CAPTIONS")),
        "errors_count": sum(1 for r in results if str(r["status"]).startswith(("YTDLP_ERR", "CAP_DL_ERR", "JSON_ERR"))),
        "captions_too_short": sum(1 for r in results if r["status"] == "CAPTIONS_TOO_SHORT"),
        "placeholders_with_captions": len(placeholders_with_caps),
        "mismatch_alerts": len(mismatches),
        "warning_alerts": len(warnings_list),
        "mismatches": mismatches,
        "warnings": warnings_list,
        "checked_songs": checked_songs,
        "placeholders_with_caps_list": placeholders_with_caps,
        "errors_sample": errors_sample,
        "no_fr_sample": [r for r in results if str(r["status"]).startswith("NO_FR_CAPTIONS")][:20],
    }
    os.makedirs("cache", exist_ok=True)
    with open("cache/lyrics_captions_audit.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print("\n=== SYNTHÈSE AUDIT PAROLES <-> SOUS-TITRES ===")
    print(
        json.dumps(
            {
                k: v
                for k, v in summary.items()
                if k not in ("mismatches", "warnings", "checked_songs", "placeholders_with_caps_list", "errors_sample", "no_fr_sample")
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    print(f"Alertes détectées ({len(mismatches)}) -> enregistrées dans cache/lyrics_captions_audit.json")


if __name__ == "__main__":
    main()
