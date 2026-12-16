#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
userscripts/ocr_youtube_lyrics.py
Télécharge les vidéos YouTube des chansons sans paroles (via yt-dlp sous tunnel WireGuard),
extrait des captures régulières via ffmpeg, lance Tesseract OCR (fra+eng) avec prétraitement
adaptatif texte clair/sombre, déduplique les trames et reconstruit les paroles (avec timecodes).

Par défaut (sans --apply), enregistre uniquement les résultats dans cache/ocr_lyrics_results.json.
"""

from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
from client import MediaWikiClient, _safe_json_loads
from dotenv_utils import load_dotenv
from normalize_lyrics_spacing import format_sarah_lyrics
from sync_lyrics_batch import clean_word, format_time, ytptube_get_info

np = None
Image = None
ImageOps = None
pytesseract = None


def _ensure_ocr_deps():
    global np, Image, ImageOps, pytesseract
    if np is None:
        import numpy as _np
        from PIL import Image as _Image, ImageOps as _ImageOps
        import pytesseract as _pytesseract
        np = _np
        Image = _Image
        ImageOps = _ImageOps
        pytesseract = _pytesseract

os.environ.setdefault("OMP_THREAD_LIMIT", "1")
load_dotenv()

CANONICAL_SONGS_FILE = os.path.join(os.path.dirname(__file__), "..", "canonical_songs_ready.json")
OUTPUT_FILE = os.path.join(os.path.dirname(__file__), "..", "cache", "ocr_lyrics_results.json")

PLACEHOLDER_MARKERS = (
    "en cours d'indexation",
    "paroles officielles de ",
    "en attente de transcription",
    "à compléter",
    "paroles manquantes",
)

NOISE_LINE_PATTERNS = [
    re.compile(r"^\s*https?://", re.I),
    re.compile(r"\b(abonnez[- ]?vous|s['’]abonner|subscribe|cliquez|cloche|playlist|rejoignez)\b", re.I),
    re.compile(r"\b(instagram|tiktok|snapchat|facebook|twitter|spotify|deezer|apple music|soundcloud|itunes)\b", re.I),
    re.compile(r"@[a-z0-9_.\-]{3,}", re.I),
    re.compile(r"^\s*(sara['’]?h(\s+officiel)?|princess\s+sarah)\s*$", re.I),
    re.compile(r"^\s*(paroles|lyrics|adaptation|instrumental|reprise|cover)\s*[:\-]?\s*$", re.I),
    re.compile(r"^\s*(french\s+version|version\s+(française|francaise|acoustique)|acoustic\s+version|official\s+(video|audio)|clip\s+officiel)\s*$", re.I),
    re.compile(r"\b(tous droits réservés|all rights reserved|miscendo studio|records music france)\b", re.I),
]

COMMON_FR_WORDS = {
    "je", "tu", "il", "elle", "on", "nous", "vous", "ils", "elles",
    "le", "la", "les", "un", "une", "des", "du", "de", "d", "l",
    "et", "ou", "mais", "donc", "que", "qui", "quoi", "quand", "comme",
    "mon", "ton", "son", "ma", "ta", "sa", "mes", "tes", "ses", "notre", "votre",
    "dans", "sur", "sous", "avec", "sans", "pour", "par", "vers", "chez",
    "ne", "pas", "plus", "jamais", "rien", "tout", "tous", "toute",
    "est", "suis", "es", "sommes", "etes", "sont", "ai", "as", "a", "avons", "ont",
    "ce", "cet", "cette", "ces", "ca", "moi", "toi", "lui", "eux",
    "si", "bien", "mal", "encore", "toujours", "monde", "vie", "coeur", "amour",
    "nuit", "jour", "yeux", "temps", "peur", "faut", "veux", "peux", "sais", "vois",
}


def strip_accents_lower(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")


def is_placeholder_lyrics(wt: str) -> bool:
    m = re.search(r'<div\s+class=["\']sarah-lyrics["\'][^>]*>(.*?)</div>', wt, re.S)
    if not m:
        m = re.search(r"==+\s*Paroles\s*==+(.*?)(?:\n==[^=]|\[\[Catégorie:|$)", wt, re.S | re.I)
    if not m:
        return True
    body = m.group(1)
    clean = re.sub(r"<[^>]+>|\[[0-9:.]+\]", "", body).strip()
    if len(clean) < 100:
        return True
    low = clean.lower()
    return any(marker in low for marker in PLACEHOLDER_MARKERS)


def extract_yt_id(wt: str, title: str, canon_vids: dict) -> str:
    for pat in (
        r"\|\s*youtube_clip\s*=\s*\[?https?://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})",
        r"\|\s*youtube_music\s*=\s*\[?https?://(?:music\.)?youtube\.com/watch\?v=([A-Za-z0-9_-]{11})",
        r"(?:youtube\.com/watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})",
    ):
        m = re.search(pat, wt)
        if m:
            return m.group(1)
    return canon_vids.get(title, "")


def fetch_missing_songs(client: MediaWikiClient, canon_vids: dict):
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
        res = {}
        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    f"{client.local.api_url}?{params}",
                    headers={"User-Agent": client.local.user_agent},
                )
                res = _safe_json_loads(client.local.opener.open(req, timeout=30).read().decode("utf-8"))
                break
            except Exception:
                if attempt == 2:
                    raise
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
        res = {}
        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    f"{client.local.api_url}?{params}",
                    headers={"User-Agent": client.local.user_agent},
                )
                res = _safe_json_loads(client.local.opener.open(req, timeout=45).read().decode("utf-8"))
                break
            except Exception:
                if attempt == 2:
                    raise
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
            if vid:
                missing.append((title, vid))

    missing.sort(key=lambda x: x[0])
    return missing


def _extract_captions_from_info(info: dict):
    yt_captions = []
    subs = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    cap_tracks = None
    for l in ("fr", "fr-FR", "fr-orig", "en"):
        if l in subs:
            cap_tracks = subs[l]
            break
    if not cap_tracks:
        for l in ("fr-orig", "fr", "fr-FR", "en-orig", "en"):
            if l in auto:
                cap_tracks = auto[l]
                break
    if cap_tracks:
        j3 = next((t for t in cap_tracks if t.get("ext") == "json3" and t.get("url")), None)
        if j3 and "tlang=" not in j3["url"]:
            try:
                req = urllib.request.Request(j3["url"], headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=12) as resp:
                    j_data = json.loads(resp.read().decode("utf-8"))
                for ev in j_data.get("events", []):
                    txt = "".join(s.get("utf8", "") for s in ev.get("segs", [])).strip()
                    if txt:
                        yt_captions.append({"t_ms": ev.get("tStartMs", 0), "text": txt})
            except Exception:
                pass
    return yt_captions


def download_video_for_ocr(vid: str, work_dir: str):
    """Télécharge la vidéo (<=480p MP4 sans flux audio inutile si disponible) via YTPTube ou yt-dlp."""
    duration_s = 0
    yt_title = ""
    yt_captions = []
    video_path = None

    # 1. Essai rapide via YTPTube /api/yt-dlp/url/info + téléchargement direct du flux MP4
    try:
        info = ytptube_get_info(vid)
        if info:
            duration_s = int(info.get("duration") or 0)
            yt_title = info.get("title") or ""
            yt_captions = _extract_captions_from_info(info)
            fmts = [
                f for f in (info.get("formats") or [])
                if f.get("vcodec") not in (None, "none") and f.get("url")
            ]
            mp4_low = [f for f in fmts if f.get("ext") == "mp4" and 140 <= (f.get("height") or 0) <= 480]
            mp4_mid = [f for f in fmts if f.get("ext") == "mp4" and (f.get("height") or 0) <= 720]
            candidates = sorted(mp4_low, key=lambda f: f.get("height") or 0, reverse=True) or sorted(
                mp4_mid, key=lambda f: f.get("height") or 0, reverse=True
            ) or fmts
            for cand in candidates[:2]:
                ext = cand.get("ext") or "mp4"
                out_file = os.path.join(work_dir, f"{vid}.{ext}")
                hdrs = dict(cand.get("http_headers") or {})
                hdrs.setdefault("User-Agent", "Mozilla/5.0")
                try:
                    req = urllib.request.Request(cand["url"], headers=hdrs)
                    with urllib.request.urlopen(req, timeout=60) as resp, open(out_file, "wb") as fh:
                        shutil.copyfileobj(resp, fh)
                    if os.path.exists(out_file) and os.path.getsize(out_file) > 50_000:
                        video_path = out_file
                        break
                except Exception:
                    if os.path.exists(out_file):
                        os.remove(out_file)
    except Exception:
        pass

    if video_path and os.path.exists(video_path):
        return video_path, duration_s, yt_title, yt_captions, ""

    # 2. Repli yt-dlp local (ex: sous VPN WireGuard)
    out_tmpl = os.path.join(work_dir, f"{vid}.%(ext)s")
    url = f"https://www.youtube.com/watch?v={vid}"
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--no-warnings",
        "--socket-timeout",
        "20",
        "--write-info-json",
        "-f",
        "bestvideo[height<=480][ext=mp4]/best[height<=480][ext=mp4]/bestvideo[height<=720][ext=mp4]/best[height<=720]/best",
        "-o",
        out_tmpl,
        url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        err_lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        return None, duration_s, yt_title, yt_captions, (err_lines[-1][:180] if err_lines else f"yt-dlp rc={proc.returncode}")

    info_path = None
    for fn in os.listdir(work_dir):
        full = os.path.join(work_dir, fn)
        if fn.endswith(".info.json"):
            info_path = full
        elif fn.startswith(f"{vid}.") and not fn.endswith((".part", ".ytdl", ".json")):
            video_path = full

    if info_path and os.path.exists(info_path):
        try:
            info = json.load(open(info_path, "r", encoding="utf-8"))
            duration_s = int(info.get("duration") or duration_s or 0)
            yt_title = info.get("title") or yt_title or ""
            if not yt_captions:
                yt_captions = _extract_captions_from_info(info)
        except Exception:
            pass

    if not video_path or not os.path.exists(video_path):
        return None, duration_s, yt_title, yt_captions, "VIDEO_FILE_NOT_FOUND"
    return video_path, duration_s, yt_title, yt_captions, ""


def extract_frames(video_path: str, frames_dir: str, fps: float = 0.67):
    os.makedirs(frames_dir, exist_ok=True)
    out_pattern = os.path.join(frames_dir, "frame_%05d.jpg")
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        video_path,
        "-vf",
        f"fps={fps},scale='min(960,iw)':-2",
        "-q:v",
        "3",
        out_pattern,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "ffmpeg error")[:200])
    files = sorted(f for f in os.listdir(frames_dir) if f.endswith(".jpg"))
    return [os.path.join(frames_dir, f) for f in files]


def _clean_ocr_line(line: str) -> str:
    line = line.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    line = re.sub(r"[|_~`^*•■□◆◇►▶◄\\{}\[\]]+", " ", line)
    line = re.sub(r"^[\s:;.,/+\-=]+|[\s:;/+\-=]+$", "", line)
    line = re.sub(r"\s+", " ", line).strip()
    if len(line) < 2:
        return ""
    alnum = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]", line)
    if len(alnum) < 2:
        return ""
    if len(alnum) / max(1, len(line.replace(" ", ""))) < 0.55:
        return ""
    tokens = line.split()
    if len(tokens) >= 3 and sum(1 for t in tokens if len(t) == 1 and t.lower() not in {"a", "à", "y", "l", "d", "n", "s", "t", "j", "c", "m"}) > len(tokens) * 0.5:
        return ""
    for pat in NOISE_LINE_PATTERNS:
        if pat.search(line):
            return ""
    return line


def _despeckle_binary(mask_bool):
    """Supprime les pixels blancs isolés (1-2 pixels) sans éroder les lettres."""
    _ensure_ocr_deps()
    padded = np.pad(mask_bool.astype(np.uint8), 1, mode="constant")
    neighbors = (
        padded[:-2, :-2] + padded[:-2, 1:-1] + padded[:-2, 2:]
        + padded[1:-1, :-2] + padded[1:-1, 2:]
        + padded[2:, :-2] + padded[2:, 1:-1] + padded[2:, 2:]
    )
    return mask_bool & (neighbors >= 2)


def _ocr_image_lines(pil_img, min_word_conf: int = 52, min_height_px: int = 13):
    _ensure_ocr_deps()
    data = pytesseract.image_to_data(
        pil_img,
        lang="fra+eng",
        config="--oem 1 --psm 6",
        output_type=pytesseract.Output.DICT,
        timeout=10,
    )
    grouped = {}
    n = len(data["text"])
    for i in range(n):
        raw_txt = (data["text"][i] or "").strip()
        if not raw_txt:
            continue
        try:
            conf = float(data["conf"][i])
        except (ValueError, TypeError):
            conf = -1.0
        h = int(data["height"][i] or 0)
        if conf < min_word_conf or h < min_height_px:
            continue
        # Écarter les tokens isolés d'un caractère peu fiables (hors apostrophes/mots courants)
        if len(raw_txt) == 1 and conf < 72 and raw_txt.lower() not in {"a", "à", "y", "l", "d", "n", "s", "t", "j", "c", "m", "i"}:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        grouped.setdefault(key, []).append((raw_txt, conf))

    results = []
    for key in sorted(grouped.keys()):
        items = grouped[key]
        # Retirer d'éventuels micro-tokens bruités en tout début ou toute fin de ligne
        while items and len(items[0][0]) <= 2 and items[0][1] < 68 and items[0][0].lower() not in {"je", "tu", "il", "on", "un", "le", "la", "de", "du", "et", "ou", "en", "à", "a", "y", "si", "ce", "ma", "ta", "sa", "ne", "me", "te", "se"}:
            items.pop(0)
        while items and len(items[-1][0]) <= 2 and items[-1][1] < 68 and items[-1][0].lower() not in {"je", "tu", "il", "on", "un", "le", "la", "de", "du", "et", "ou", "en", "à", "a", "y", "si", "ce", "ma", "ta", "sa", "ne", "me", "te", "se"}:
            items.pop()
        if not items:
            continue
        avg_conf = sum(c for _, c in items) / len(items)
        if avg_conf < 60:
            continue
        line = _clean_ocr_line(" ".join(w for w, _ in items))
        if not line:
            continue
        # Exiger soit >= 2 mots soit >= 4 lettres
        if len(line.split()) == 1 and len(re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ]", "", line)) < 4:
            continue
        results.append((line, avg_conf))
    return results


def ocr_frame_file(args):
    _ensure_ocr_deps()
    idx, path, fps = args
    t_ms = int(round((idx / fps) * 1000))
    img = Image.open(path).convert("RGB")
    w, h = img.size
    if w < 720:
        scale = 960.0 / w
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.BILINEAR)

    arr = np.asarray(img, dtype=np.uint8)
    gray = np.dot(arr[..., :3], [0.299, 0.587, 0.114]).astype(np.uint8)

    # Passe 1 : masque texte blanc/clair dépoussiéré
    white_bool = (gray >= 205) & ((np.max(arr, axis=2) - np.min(arr, axis=2)) <= 50)
    white_bool = _despeckle_binary(white_bool)
    white_ratio = float(np.mean(white_bool))
    best_items = []

    if 0.002 <= white_ratio <= 0.35:
        inv_white = Image.fromarray((~white_bool).astype(np.uint8) * 255, mode="L")
        best_items = _ocr_image_lines(inv_white)

    # Passe 2 : texte coloré vif sur fond sombre (ex: jaune/cyan/rose Movie Maker)
    if sum(len(t) for t, _ in best_items) < 10 and float(np.mean(gray)) <= 115.0:
        bright_bool = np.max(arr, axis=2) >= 175
        bright_bool = _despeckle_binary(bright_bool)
        br_ratio = float(np.mean(bright_bool))
        if 0.002 <= br_ratio <= 0.35:
            inv_bright = Image.fromarray((~bright_bool).astype(np.uint8) * 255, mode="L")
            items_c = _ocr_image_lines(inv_bright, min_word_conf=55)
            if sum(len(t) for t, _ in items_c) > sum(len(t) for t, _ in best_items):
                best_items = items_c

    # Passe 3 uniquement si passe 1/2 faible et image suffisamment lumineuse
    if sum(len(t) for t, _ in best_items) < 10 and float(np.mean(gray)) > 100.0:
        pil_gray = ImageOps.autocontrast(Image.fromarray(gray, mode="L"), cutoff=2)
        items2 = _ocr_image_lines(pil_gray, min_word_conf=60)
        if sum(len(t) for t, _ in items2) > sum(len(t) for t, _ in best_items):
            best_items = items2

    return {
        "idx": idx,
        "t_ms": t_ms,
        "lines": [t for t, _ in best_items],
        "confs": [round(c, 1) for _, c in best_items],
    }


def filter_static_frames(frame_paths, mad_threshold: float = 0.45):
    """Évite de lancer Tesseract sur des images consécutives quasi identiques."""
    _ensure_ocr_deps()
    kept = []
    prev_thumb = None
    for idx, p in enumerate(frame_paths):
        try:
            thumb = np.asarray(Image.open(p).convert("L").resize((160, 90)), dtype=np.int16)
        except Exception:
            continue
        if prev_thumb is not None:
            mad = float(np.mean(np.abs(thumb - prev_thumb)))
            if mad < mad_threshold:
                continue
        prev_thumb = thumb
        kept.append((idx, p))
    return kept


def _norm_for_dedup(s: str) -> str:
    s = strip_accents_lower(s)
    return re.sub(r"[^a-z0-9 ]+", "", s).strip()


def _line_sim(a: str, b: str) -> float:
    na, nb = _norm_for_dedup(a), _norm_for_dedup(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def _format_lyric_case(line: str) -> str:
    """Convertit les lignes entièrement en majuscules en casse phrase lisible."""
    letters = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]", line)
    if not letters:
        return line
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    if upper_ratio >= 0.75 and len(letters) >= 4:
        low = line.lower()
        # Capitaliser la première lettre et les pronoms anglais 'I' isolés
        low = re.sub(r"\bi\b", "I", low)
        for idx, ch in enumerate(low):
            if ch.isalpha():
                return low[:idx] + ch.upper() + low[idx + 1 :]
        return low
    return line


def _is_subset_fragment(short_line: str, longer_line: str) -> bool:
    ws = [w for w in _norm_for_dedup(short_line).split() if len(w) >= 2]
    wl = set(_norm_for_dedup(longer_line).split())
    if not ws or not wl or len(ws) >= len(wl):
        return False
    hits = sum(1 for w in ws if w in wl)
    return hits / len(ws) >= 0.75


def _build_intro_meta_sets(title: str, original_artist: str = "", original_title: str = "", yt_title: str = ""):
    """Construit les ensembles normalisés d'artistes/titres pour filtrer les cartons non chantés."""
    base_title = _norm_for_dedup(re.sub(r"\([^)]*\)", "", title))
    orig_title = _norm_for_dedup(re.sub(r"\([^)]*\)", "", original_title or ""))
    artist_clean = re.sub(r"\[\[|\]\]", "", original_artist or "")
    # Retirer d'éventuelles mentions entre parenthèses type "(Sara'H Cover)"
    artist_no_paren = re.sub(r"\([^)]*\)", " ", artist_clean)

    artist_tokens = set()
    for raw_part in [artist_no_paren] + re.split(r"[,&/]|\b(?:feat\.?|ft\.?|featuring|with|avec|x)\b", artist_no_paren, flags=re.I):
        np = _norm_for_dedup(raw_part)
        if np and len(np) >= 3 and np not in {"sara h", "sarah", "cover", "french version"}:
            artist_tokens.add(np)

    title_cards = {x for x in (base_title, orig_title) if x}
    for t in list(title_cards):
        for a in list(artist_tokens):
            title_cards.add(f"{a} {t}".strip())
            title_cards.add(f"{t} {a}".strip())

    # Extraire d'éventuels segments titre/artiste depuis le titre YouTube (ex: "ARTISTE - TITRE (French Version)")
    yt_clean = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", yt_title or "")
    for seg in re.split(r"\s+[-–—|]\s+", yt_clean):
        ns = _norm_for_dedup(seg)
        if ns and len(ns) >= 3 and ns not in {"sara h", "sarah", "cover", "french version", "paroles", "lyrics"}:
            if any(a in ns for a in artist_tokens) or ns == base_title or ns == orig_title:
                title_cards.add(ns)

    return base_title, title_cards, artist_tokens


def _is_non_sung_overlay_line(nl: str, t_ms: int, base_title: str, title_cards: set, artist_tokens: set) -> bool:
    if not nl:
        return True
    if nl == base_title and t_ms <= 10000:
        return True
    # Noms d'artistes originaux isolés (ex: "Gims", "Justin bieber") : jamais des paroles chantées isolées
    if nl in artist_tokens and (t_ms <= 15000 or len(nl.split()) <= 4):
        return True
    if nl in title_cards and t_ms <= 12000:
        return True
    if t_ms <= 10000:
        if any(k in nl for k in ("french version", "version francaise", "sara h", "sarah", "cover", "reprise")):
            return True
        if base_title and base_title in nl and (any(a in nl for a in artist_tokens) or len(nl) <= len(base_title) + 12):
            return True
    return False


def deduplicate_timeline_lines(frame_results, title: str, original_artist: str = "", original_title: str = "", yt_title: str = ""):
    """
    Transforme la suite des captures OCR horodatées en liste de lignes (t_ms, line)
    sans répétitions dues au maintien ou au défilement multi-images des mêmes vers.
    """
    base_title, title_cards, artist_tokens = _build_intro_meta_sets(
        title, original_artist=original_artist, original_title=original_title, yt_title=yt_title
    )
    merged_frames = []
    for fr in frame_results:
        confs = fr.get("confs") or [70.0] * len(fr["lines"])
        kept_pairs = []
        for l, c in zip(fr["lines"], confs):
            nl = _norm_for_dedup(l)
            if _is_non_sung_overlay_line(nl, fr["t_ms"], base_title, title_cards, artist_tokens):
                continue
            kept_pairs.append((l, c))
        if not kept_pairs:
            continue
        lines = [l for l, _ in kept_pairs]
        avg_c = sum(c for _, c in kept_pairs) / len(kept_pairs)
        joined = "\n".join(lines)
        if merged_frames and SequenceMatcher(None, _norm_for_dedup(merged_frames[-1]["joined"]), _norm_for_dedup(joined)).ratio() >= 0.80:
            if avg_c > merged_frames[-1]["avg_conf"] or len(joined) > len(merged_frames[-1]["joined"]):
                merged_frames[-1]["lines"] = lines
                merged_frames[-1]["confs"] = [c for _, c in kept_pairs]
                merged_frames[-1]["avg_conf"] = avg_c
                merged_frames[-1]["joined"] = joined
            continue
        merged_frames.append(
            {
                "t_ms": fr["t_ms"],
                "lines": lines,
                "confs": [c for _, c in kept_pairs],
                "avg_conf": avg_c,
                "joined": joined,
            }
        )

    extracted = []
    for mf in merged_frames:
        confs = mf.get("confs") or [70.0] * len(mf["lines"])
        for l, c in zip(mf["lines"], confs):
            matched_idx = None
            skip_subset = False
            for idx_prev in range(max(0, len(extracted) - 6), len(extracted)):
                prev_txt = extracted[idx_prev]["text"]
                if _line_sim(l, prev_txt) >= 0.72:
                    matched_idx = idx_prev
                    break
                if idx_prev >= len(extracted) - 3 and _is_subset_fragment(l, prev_txt):
                    skip_subset = True
                    break
            if skip_subset:
                continue
            if matched_idx is not None:
                if c > extracted[matched_idx]["conf"] + 3 and len(l) >= len(extracted[matched_idx]["text"]) - 2:
                    extracted[matched_idx]["text"] = _format_lyric_case(l)
                    extracted[matched_idx]["conf"] = round(c, 1)
                continue
            extracted.append({"t_ms": mf["t_ms"], "text": _format_lyric_case(l), "conf": round(c, 1)})

    return extracted, merged_frames


def score_ocr_quality(extracted_lines) -> dict:
    total_lines = len(extracted_lines)
    all_words = []
    fr_hits = 0
    for item in extracted_lines:
        for w in item["text"].split():
            cw = clean_word(w)
            if cw:
                all_words.append(cw)
                if cw in COMMON_FR_WORDS:
                    fr_hits += 1
    unique_lines = len({_norm_for_dedup(x["text"]) for x in extracted_lines})
    fr_ratio = fr_hits / max(1, len(all_words))
    is_valid_lyrics = total_lines >= 10 and len(all_words) >= 45 and unique_lines >= 6 and fr_ratio >= 0.14
    return {
        "line_count": total_lines,
        "unique_lines": unique_lines,
        "word_count": len(all_words),
        "fr_word_ratio": round(fr_ratio, 3),
        "is_valid_lyrics": is_valid_lyrics,
    }


def build_wikitext_lyrics(extracted_lines) -> str:
    raw_lines = [f'<span class="lrc-tag">{format_time(item["t_ms"])}</span> {item["text"]}' for item in extracted_lines]
    return format_sarah_lyrics("\n".join(raw_lines))


def process_one_song(title: str, vid: str, fps: float, workers: int, original_artist: str = "", original_title: str = ""):
    import time
    work_dir = tempfile.mkdtemp(prefix=f"ocr_{vid}_")
    try:
        t0 = time.time()
        video_path, dur_s, yt_title, yt_captions, dl_err = download_video_for_ocr(vid, work_dir)
        t_dl = time.time() - t0
        if not video_path:
            return {
                "title": title,
                "vid": vid,
                "status": "DOWNLOAD_FAILED",
                "error": dl_err,
                "timing": {"dl_s": round(t_dl, 1)},
            }

        t1 = time.time()
        frames_dir = os.path.join(work_dir, "frames")
        all_frames = extract_frames(video_path, frames_dir, fps=fps)
        t_ff = time.time() - t1
        try:
            os.remove(video_path)
        except OSError:
            pass

        t2 = time.time()
        kept_frames = filter_static_frames(all_frames)
        tasks = [(idx, path, fps) for idx, path in kept_frames]
        with ThreadPoolExecutor(max_workers=workers) as ex:
            frame_results = list(ex.map(ocr_frame_file, tasks))
        frame_results.sort(key=lambda x: x["idx"])
        t_ocr = time.time() - t2

        extracted, merged_frames = deduplicate_timeline_lines(
            frame_results,
            title,
            original_artist=original_artist,
            original_title=original_title,
            yt_title=yt_title,
        )
        quality = score_ocr_quality(extracted)

        return {
            "title": title,
            "vid": vid,
            "yt_title": yt_title,
            "duration_s": dur_s,
            "total_frames": len(all_frames),
            "ocr_frames_run": len(kept_frames),
            "merged_captures": len(merged_frames),
            "timing": {"dl_s": round(t_dl, 1), "ffmpeg_s": round(t_ff, 1), "ocr_s": round(t_ocr, 1)},
            "quality": quality,
            "status": "OCR_OK" if quality["is_valid_lyrics"] else "NO_ONSCREEN_LYRICS",
            "extracted_lines": extracted,
            "yt_captions": yt_captions,
        }
    except Exception as e:
        return {
            "title": title,
            "vid": vid,
            "status": "ERROR",
            "error": str(e)[:200],
        }
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main():
    apply_changes = "--apply" in sys.argv
    offset = 0
    limit = 0
    fps = 0.67
    workers = 4
    titles_filter = []

    for arg in sys.argv[1:]:
        if arg.startswith("--offset="):
            offset = int(arg.split("=", 1)[1])
        elif arg.startswith("--limit="):
            limit = int(arg.split("=", 1)[1])
        elif arg.startswith("--fps="):
            fps = float(arg.split("=", 1)[1])
        elif arg.startswith("--workers="):
            workers = max(1, int(arg.split("=", 1)[1]))
        elif arg.startswith("--titles="):
            raw_t = arg.split("=", 1)[1].strip()
            if raw_t:
                titles_filter = [x.strip() for x in raw_t.split("||") if x.strip()]

    canon_vids = {}
    canon_meta = {}
    if os.path.exists(CANONICAL_SONGS_FILE):
        for s in json.load(open(CANONICAL_SONGS_FILE, "r", encoding="utf-8")):
            t = s.get("canonicalTitle")
            vid = s.get("videoId") or (s["videos"][0].get("videoId") if s.get("videos") else None)
            if t and vid:
                canon_vids[t] = vid
            if t:
                canon_meta[t] = (s.get("originalArtist") or "", s.get("originalTitle") or "")

    client = MediaWikiClient(dual_sync=apply_changes)
    if apply_changes and not client.login():
        print("[!] Échec de connexion aux wikis.")
        sys.exit(1)

    missing = fetch_missing_songs(client, canon_vids)
    total_missing = len(missing)

    if titles_filter:
        wanted = set(titles_filter)
        missing = [x for x in missing if x[0] in wanted]
    else:
        missing = missing[offset : (offset + limit if limit > 0 else None)]

    print(
        f"=== OCR Tesseract vidéos YouTube : {len(missing)} chansons sélectionnées "
        f"(sur {total_missing} sans paroles avec vidéo) | apply={apply_changes} | fps={fps} ==="
    )

    existing_cache = {}
    if os.path.exists(OUTPUT_FILE):
        try:
            prev = json.load(open(OUTPUT_FILE, "r", encoding="utf-8"))
            for item in prev.get("results", []):
                if item.get("title"):
                    existing_cache[item["title"]] = item
        except Exception:
            pass

    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)
    batch_results = []
    updated_wiki = 0
    summary = {
        "total_missing_with_video": total_missing,
        "cached_results_count": len(existing_cache),
        "last_batch_count": 0,
        "last_batch_ocr_ok": 0,
        "last_batch_no_onscreen": 0,
        "last_batch_failed": 0,
        "applied_to_wiki_count": 0,
        "results": [existing_cache[k] for k in sorted(existing_cache.keys())],
    }
    for i, (title, vid) in enumerate(missing, 1):
        print(f"[{i}/{len(missing)}] {title} ({vid})...", flush=True)
        oa, ot = canon_meta.get(title, ("", ""))
        res = process_one_song(title, vid, fps=fps, workers=workers, original_artist=oa, original_title=ot)
        q = res.get("quality", {})
        tm = res.get("timing", {})
        print(
            f"  -> {res['status']} | frames={res.get('ocr_frames_run', 0)}/{res.get('total_frames', 0)} "
            f"| lines={q.get('line_count', 0)} | words={q.get('word_count', 0)} | fr={q.get('fr_word_ratio', 0)} "
            f"| t(dl={tm.get('dl_s', 0)}s, ff={tm.get('ffmpeg_s', 0)}s, ocr={tm.get('ocr_s', 0)}s)",
            flush=True,
        )

        if apply_changes and res["status"] == "OCR_OK":
            new_div_body = build_wikitext_lyrics(res["extracted_lines"])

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
                summary=f"Ajout des paroles extraites par OCR Tesseract depuis la vidéo YouTube ({q.get('line_count', 0)} lignes)",
            ):
                res["applied_to_wiki"] = True
                updated_wiki += 1

        existing_cache[title] = res
        batch_results.append(res)

        merged_list = [existing_cache[k] for k in sorted(existing_cache.keys())]
        summary = {
            "total_missing_with_video": total_missing,
            "cached_results_count": len(merged_list),
            "last_batch_count": len(batch_results),
            "last_batch_ocr_ok": sum(1 for r in batch_results if r["status"] == "OCR_OK"),
            "last_batch_no_onscreen": sum(1 for r in batch_results if r["status"] == "NO_ONSCREEN_LYRICS"),
            "last_batch_failed": sum(1 for r in batch_results if r["status"] in ("DOWNLOAD_FAILED", "ERROR")),
            "applied_to_wiki_count": updated_wiki,
            "results": merged_list,
        }
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)

    print(
        f"\n=== BILAN OCR ===\n"
        f"Lot: {summary['last_batch_count']} | OCR_OK: {summary['last_batch_ocr_ok']} | "
        f"Sans texte écran: {summary['last_batch_no_onscreen']} | Échecs: {summary['last_batch_failed']} | "
        f"Appliqués au wiki: {updated_wiki}"
    )


if __name__ == "__main__":
    main()
