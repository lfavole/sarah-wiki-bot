#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
userscripts/audit_lyrics_captions.py
Vérifie la cohérence des paroles du wiki avec les sous-titres YouTube (manuels ou automatiques)
en utilisant yt-dlp (exécutable localement ou via le workflow VPN GitHub Actions).
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
from client import MediaWikiClient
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


def fetch_captions_via_ytdlp(vid: str):
    """Récupère les sous-titres (fr manuel puis auto fr-orig/fr) et la durée via yt-dlp."""
    url = f"https://www.youtube.com/watch?v={vid}"
    with tempfile.TemporaryDirectory() as tmpdir:
        out_tmpl = os.path.join(tmpdir, "%(id)s")
        cmd = [
            "yt-dlp",
            "--skip-download",
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs",
            "fr,fr-orig,fr-FR",
            "--sub-format",
            "json3",
            "--no-warnings",
            "--quiet",
            "--print",
            "%(duration)s",
            "-o",
            out_tmpl,
            url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        except Exception as e:
            return None, 180, f"YTDLP_ERR:{e}"

        duration_s = 180
        for line in (proc.stdout or "").splitlines():
            line = line.strip()
            if line.isdigit():
                duration_s = int(line)
                break

        json3_files = sorted(f for f in os.listdir(tmpdir) if f.endswith(".json3"))
        if not json3_files:
            return None, duration_s, "NO_FR_CAPTIONS"

        # Prioriser fr exact (non auto) / fr-orig / fr
        chosen = None
        for pref in (f"{vid}.fr.json3", f"{vid}.fr-orig.json3", f"{vid}.fr-FR.json3"):
            if pref in json3_files:
                chosen = pref
                break
        if not chosen:
            chosen = json3_files[0]

        with open(os.path.join(tmpdir, chosen), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("events", []), duration_s, f"OK:{chosen}"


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


def main():
    limit = 0
    for a in sys.argv[1:]:
        if a.startswith("--limit="):
            limit = int(a.split("=", 1)[1])

    client = MediaWikiClient(dual_sync=False)
    canon_vids = {}
    if os.path.exists("canonical_songs_ready.json"):
        for s in json.load(open("canonical_songs_ready.json", "r", encoding="utf-8")):
            t = s.get("canonicalTitle")
            vid = s.get("videoId") or (s.get("videos", [{}])[0].get("videoId") if s.get("videos") else None)
            if t and vid:
                canon_vids[t] = vid

    # Charger toutes les pages chansons du wiki local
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
        req = urllib.request.Request(f"{client.local.api_url}?{params}", headers={"User-Agent": client.local.user_agent})
        res = json.loads(client.local.opener.open(req, timeout=30).read().decode("utf-8"))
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
        req = urllib.request.Request(f"{client.local.api_url}?{params}", headers={"User-Agent": client.local.user_agent})
        res = json.loads(client.local.opener.open(req, timeout=45).read().decode("utf-8"))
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

    print(f"Audit de cohérence paroles <-> sous-titres YouTube sur {len(songs)} chansons...")
    results = []
    mismatches = []
    placeholders_with_caps = []

    for idx, (title, vid, body) in enumerate(songs, 1):
        clean_body = re.sub(r"<[^>]+>|\[[0-9:.]+\]", "", body).strip()
        is_placeholder = (
            any(k in clean_body.lower() for k in ("en cours d'indexation", "attente de transcription", "paroles officielles de "))
            or len(clean_body) < 120
        )
        events, dur, status = fetch_captions_via_ytdlp(vid)
        if not status.startswith("OK") or not events:
            results.append({"title": title, "vid": vid, "status": status, "placeholder": is_placeholder})
            continue

        cap_words, cap_lines = events_to_text_words(events)
        if len(cap_words) < 25:
            results.append({"title": title, "vid": vid, "status": "CAPTIONS_TOO_SHORT", "placeholder": is_placeholder})
            continue

        if is_placeholder:
            placeholders_with_caps.append(
                {
                    "title": title,
                    "vid": vid,
                    "cap_words": len(cap_words),
                    "sample": " / ".join(cap_lines[:6]),
                }
            )
            results.append({"title": title, "vid": vid, "status": "PLACEHOLDER_HAS_CAPTIONS", "cap_words": len(cap_words)})
            continue

        raw_lines = [l.strip() for l in body.splitlines() if l.strip()]
        wiki_words = [clean_word(w) for l in raw_lines for w in re.sub(r"<[^>]+>|\[[0-9:.]+\]", "", l).split() if clean_word(w)]
        _, match_ratio = align_lyrics(raw_lines, events, dur)
        cap_set = set(cap_words)
        wiki_in_cap = sum(1 for w in wiki_words if w in cap_set) / max(1, len(wiki_words))
        len_ratio = len(wiki_words) / max(1, len(cap_words))

        entry = {
            "title": title,
            "vid": vid,
            "status": "CHECKED",
            "match_ratio": round(match_ratio or 0.0, 3),
            "word_overlap": round(wiki_in_cap, 3),
            "len_ratio": round(len_ratio, 3),
            "wiki_words": len(wiki_words),
            "cap_words": len(cap_words),
            "cap_sample": " / ".join(cap_lines[:5]),
        }
        results.append(entry)
        if (match_ratio or 0.0) < 0.50 or wiki_in_cap < 0.50 or len_ratio < 0.45:
            mismatches.append(entry)
            print(
                f"  [ALERTE {idx}/{len(songs)}] {title} ({vid}) : "
                f"align={entry['match_ratio']:.2f}, overlap={entry['word_overlap']:.2f}, "
                f"len_ratio={entry['len_ratio']:.2f} ({len(wiki_words)} vs {len(cap_words)} mots)"
            )

    summary = {
        "total_with_video": len(songs),
        "checked_real_lyrics": sum(1 for r in results if r["status"] == "CHECKED"),
        "no_fr_captions": sum(1 for r in results if r["status"] == "NO_FR_CAPTIONS"),
        "placeholders_with_captions": len(placeholders_with_caps),
        "mismatch_alerts": len(mismatches),
        "mismatches": mismatches,
        "placeholders_with_caps_list": placeholders_with_caps[:50],
    }
    os.makedirs("cache", exist_ok=True)
    with open("cache/lyrics_captions_audit.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print("\n=== SYNTHÈSE AUDIT PAROLES <-> SOUS-TITRES ===")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("mismatches", "placeholders_with_caps_list")}, indent=2, ensure_ascii=False))
    print(f"Alertes détectées ({len(mismatches)}) -> enregistrées dans cache/lyrics_captions_audit.json")


if __name__ == "__main__":
    main()
