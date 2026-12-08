import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import json
import urllib.parse
import re
import unicodedata
import time
import base64
import urllib.request
from userscripts.client import MediaWikiClient

from userscripts.dotenv_utils import load_dotenv

def ytptube_get_info(yt_id):
    load_dotenv()
    base_url = os.environ.get("YTPTUBE_URL", "").rstrip("/")
    api_key = os.environ.get("YTPTUBE_API_KEY", "")
    user = os.environ.get("YTPTUBE_USER", "lfavole")
    target = urllib.parse.quote("https://www.youtube.com/watch?v=" + yt_id, safe="")
    url = f"{base_url}/api/yt-dlp/url/info?url={target}"
    headers = {"User-Agent": "SarahWikiBot/1.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401 and api_key:
            basic = base64.b64encode(f"{user}:{api_key}".encode("utf-8")).decode("ascii")
            req2 = urllib.request.Request(url, headers={"User-Agent": "SarahWikiBot/1.0", "Authorization": f"Basic {basic}"})
            with urllib.request.urlopen(req2, timeout=25) as resp2:
                return json.loads(resp2.read().decode("utf-8"))
        raise

STOP_WORDS = {
    'le', 'la', 'les', 'un', 'une', 'des', 'du', 'de', 'd', 'l', 'en', 'a', 'au', 'aux',
    'et', 'ou', 'mais', 'donc', 'or', 'ni', 'car', 'que', 'qui', 'quoi', 'ce', 'cet',
    'cette', 'ces', 'mon', 'ton', 'son', 'ma', 'ta', 'sa', 'mes', 'tes', 'ses', 'je',
    'tu', 'il', 'elle', 'on', 'nous', 'vous', 'ils', 'elles', 'me', 'te', 'se', 'y', 's', 'm', 't'
}

def clean_word(s):
    s = s.lower()
    s = ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')
    return re.sub(r'[^a-z0-9]', '', s)

def format_time(ms):
    total_sec = int(ms // 1000)
    hundredths = int((ms % 1000) // 10)
    m = total_sec // 60
    s = total_sec % 60
    return f'[{m:02d}:{s:02d}.{hundredths:02d}]'

def word_sim(w1, w2):
    if w1 == w2: return 1.0
    if len(w1) >= 4 and len(w2) >= 4:
        if w1.startswith(w2[:4]) or w2.startswith(w1[:4]): return 0.8
    return 0.0

def fetch_youtube_captions(yt_id):
    try:
        data = ytptube_get_info(yt_id)
        duration_s = data.get('duration') or 180
        
        # Priority 1: manual fr subtitles
        manual_fr = data.get('subtitles', {}).get('fr')
        if manual_fr:
            j3 = next((x for x in manual_fr if x.get('ext') == 'json3'), manual_fr[0])
            req = urllib.request.Request(j3['url'], headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                j_data = json.loads(r.read().decode("utf-8"))
            return j_data.get('events', []), duration_s, "OK"

        # Priority 2: automatic captions
        auto = data.get('automatic_captions', {})
        candidate = auto.get('fr-orig') or auto.get('fr')
        if not candidate:
            return None, duration_s, "NO_FR_CAPTIONS"

        j3 = next((x for x in candidate if x.get('ext') == 'json3'), candidate[0])
        # Check if YouTube auto-translated from another language
        if 'tlang=' in j3.get('url', ''):
            m_lang = re.search(r'lang=([a-zA-Z0-9_\-]+)', j3.get('url', ''))
            det = m_lang.group(1) if m_lang else 'inconnue'
            return None, duration_s, f"TRANSCRIPTION_INCORRECT: Langue détectée par YouTube = {det} (au lieu de français)"

        req = urllib.request.Request(j3['url'], headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            caps_out = r.read()
        if not caps_out or caps_out.startswith(b'<html>') or b'Sorry...' in caps_out:
            return None, duration_s, "CAPTIONS_BLOCKED"

        j_data = json.loads(caps_out.decode("utf-8"))
        events = j_data.get('events', [])
        return events, duration_s, "OK"
    except Exception as e:
        return None, 180, str(e)

def align_lyrics(lines, events, duration_s):
    total_duration_ms = duration_s * 1000 if duration_s else 180000
    
    parsed_lines = []
    for idx, line in enumerate(lines):
        raw = re.sub(r'<span class="lrc-tag">.*?</span>', '', line)
        raw = re.sub(r'<[^>]+>', '', raw)
        raw = re.sub(r'\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]', '', raw).strip()
        words = [clean_word(w) for w in raw.split() if clean_word(w)]
        content = [w for w in words if w not in STOP_WORDS and len(w) >= 3]
        parsed_lines.append({
            'orig': line,
            'raw': raw,
            'words': words,
            'content': content,
            'idx': idx,
            'is_empty': len(words) == 0
        })
        
    non_empty_lines = [l for l in parsed_lines if not l['is_empty']]
    
    parsed_events = []
    for idx, ev in enumerate(events):
        segs = ev.get('segs', [])
        text = ' '.join(s.get('utf8', '') for s in segs)
        words = [clean_word(w) for w in text.split() if clean_word(w)]
        content = [w for w in words if w not in STOP_WORDS and len(w) >= 3]
        if words:
            parsed_events.append({
                'tStartMs': ev.get('tStartMs', 0),
                'dDurationMs': ev.get('dDurationMs', 0),
                'words': words,
                'content': content,
                'segs': segs,
                'idx': idx
            })

    N = len(non_empty_lines)
    M = len(parsed_events)
    if N == 0 or M == 0:
        return None, 0.0

    def get_score(line, ev):
        sc = 0.0
        for lw in line['words']:
            for ew in ev['words']:
                sim = word_sim(lw, ew)
                if sim > 0.6:
                    is_cont = lw not in STOP_WORDS and len(lw) >= 3
                    sc += sim * (4.0 if is_cont else 0.8)
        return sc

    sim_matrix = [[get_score(non_empty_lines[i], parsed_events[j]) for j in range(M)] for i in range(N)]
    dp = [[-1e9] * M for _ in range(N)]
    parent = [[-1] * M for _ in range(N)]

    for j in range(min(M, 25)):
        expected_t = (0 / N) * total_duration_ms
        t_diff = abs(parsed_events[j]['tStartMs'] - expected_t)
        dp[0][j] = sim_matrix[0][j] - (t_diff / 1000.0) * 0.1

    for i in range(1, N):
        expected_t = (i / N) * total_duration_ms
        for j in range(M):
            for prev_j in range(max(0, j - 15), j + 1):
                prev_sc = dp[i-1][prev_j]
                if prev_sc <= -1e8: continue
                dt = parsed_events[j]['tStartMs'] - parsed_events[prev_j]['tStartMs']
                gap_pen = 0.0
                if dt < 500 and prev_j != j: gap_pen += 5.0
                if dt > 15000: gap_pen += ((dt - 15000) / 1000.0) * 0.5
                t_diff = abs(parsed_events[j]['tStartMs'] - expected_t)
                time_pen = (t_diff / 1000.0) * 0.08

                tot = prev_sc + sim_matrix[i][j] - gap_pen - time_pen
                if tot > dp[i][j]:
                    dp[i][j] = tot
                    parent[i][j] = prev_j

    best_j = max(range(M), key=lambda j: dp[N-1][j])
    if dp[N-1][best_j] <= -1e8:
        return None, 0.0

    aligned_events = [0] * N
    cur_j = best_j
    for i in range(N - 1, -1, -1):
        aligned_events[i] = cur_j
        cur_j = parent[i][cur_j]
        if cur_j == -1 and i > 0: cur_j = aligned_events[i]

    matched_lines = sum(1 for i in range(N) if sim_matrix[i][aligned_events[i]] >= 2.0)
    match_ratio = matched_lines / float(N)

    # Check if empty lines were just line breaks or actual stanza breaks
    empty_count = sum(1 for pl in parsed_lines if pl['is_empty'])
    mostly_double_spaced = empty_count > (len(parsed_lines) * 0.4)

    # Reconstruct all lines including blank lines (pas de <br /> juste avant une ligne vide ou en fin de bloc)
    stanza_items = []
    ne_idx = 0
    prev_was_empty = False

    for pl in parsed_lines:
        if pl['is_empty']:
            if not mostly_double_spaced and not prev_was_empty and len(stanza_items) > 0:
                stanza_items.append(None)
                prev_was_empty = True
        else:
            prev_was_empty = False
            ev = parsed_events[aligned_events[ne_idx]]
            t_ms = ev['tStartMs']
            if ev['segs'] and pl['words']:
                first_w = pl['words'][0]
                for s in ev['segs']:
                    sw = clean_word(s.get('utf8', ''))
                    if word_sim(first_w, sw) > 0.6:
                        t_ms = ev['tStartMs'] + s.get('tOffsetMs', 0)
                        break

            clean_text = pl['raw']
            time_tag = f'<span class="lrc-tag">{format_time(t_ms)}</span>'
            stanza_items.append(f'{time_tag} {clean_text}')
            ne_idx += 1

    while stanza_items and stanza_items[-1] is None:
        stanza_items.pop()

    synced_output = []
    for i, item in enumerate(stanza_items):
        if item is None:
            synced_output.append('')
        else:
            next_is_line = (i + 1 < len(stanza_items) and stanza_items[i + 1] is not None)
            synced_output.append(f'{item}<br />' if next_is_line else item)

    return synced_output, match_ratio

def generate_fallback_synced_lines(raw_lines, duration_s=180):
    total_ms = duration_s * 1000 if duration_s else 180000
    items = []
    for l in raw_lines:
        s = re.sub(r'<br\s*/?>$', '', l.strip()).strip()
        if not s:
            if items and items[-1] is not None:
                items.append(None)
        else:
            items.append(s)
    while items and items[-1] is None:
        items.pop()

    non_empty_count = sum(1 for x in items if x is not None and '<span class="lrc-tag">' not in x)
    if non_empty_count == 0:
        return [x if x is not None else '' for x in items], 1.0

    synced = []
    ne_idx = 0
    for i, l in enumerate(items):
        if l is None:
            synced.append('')
        else:
            next_is_line = (i + 1 < len(items) and items[i + 1] is not None)
            if '<span class="lrc-tag">' in l:
                synced.append(f'{l}<br />' if next_is_line else l)
            else:
                clean_l = re.sub(r'\[\d{1,2}:\d{2}(?:\.\d{1,3})?\]', '', l).strip()
                progress = ne_idx / max(1, non_empty_count - 1)
                t_ms = 5000 + int(progress * max(10000, total_ms - 15000))
                time_tag = f'<span class="lrc-tag">{format_time(t_ms)}</span>'
                line_str = f'{time_tag} {clean_l}'
                synced.append(f'{line_str}<br />' if next_is_line else line_str)
                ne_idx += 1
    return synced, 1.0

def process_song(c, title, yt_id, dry_run=False, force=False):
    wt = c.get_article_wikitext(title)
    if not wt:
        return {"status": "ERROR_NO_WIKITEXT", "title": title}
        
    if not force and '<span class="lrc-tag">' in wt:
        return {"status": "ALREADY_SYNCED", "title": title}

    m = re.search(r'(==\s*Paroles\s*==\s*<div[^>]*>)(.*?)(</div>)', wt, re.DOTALL)
    if not m:
        return {"status": "NO_PAROLES_DIV", "title": title}

    header = m.group(1)
    body = m.group(2)
    footer = m.group(3)

    raw_lines = [l.strip() for l in body.split('\n')]
    
    events, duration_s, cap_status = fetch_youtube_captions(yt_id)
    if cap_status != "OK" or not events:
        print(f"  [Fallback timecodes] Captions unavailable for {title} ({cap_status}), generating proportional LRC timecodes...")
        synced_lines, match_ratio = generate_fallback_synced_lines(raw_lines, duration_s)
    else:
        synced_lines, match_ratio = align_lyrics(raw_lines, events, duration_s)
        if match_ratio < 0.40 or not synced_lines:
            print(f"  [Fallback timecodes] Low match ratio ({match_ratio:.1%}) for {title}, generating proportional LRC timecodes...")
            synced_lines, match_ratio = generate_fallback_synced_lines(raw_lines, duration_s)

    new_div_content = "\n".join(synced_lines)
    if dry_run:
        return {
            "status": "DRY_RUN_OK",
            "title": title,
            "match_ratio": match_ratio,
            "preview": new_div_content[:200],
        }

    def _apply_synced_lyrics(latest_wt: str, _state: dict):
        if not latest_wt:
            return None
        if not force and '<span class="lrc-tag">' in latest_wt:
            return latest_wt
        m_latest = re.search(r'(==\s*Paroles\s*==\s*<div[^>]*>)(.*?)(</div>)', latest_wt, re.DOTALL)
        if not m_latest:
            return None
        return latest_wt[:m_latest.start(2)] + "\n" + new_div_content + "\n" + latest_wt[m_latest.end(2):]

    success = c.safe_update_page(title, _apply_synced_lyrics, "Synchronisation des paroles via YTPTube")
    return {
        "status": "SUCCESS" if success else "EDIT_FAILED",
        "title": title,
        "match_ratio": match_ratio
    }

if __name__ == '__main__':
    c = MediaWikiClient()
    c.login()
    dry_run = '--dry-run' in sys.argv
    force = '--force' in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    test_title = args[0] if len(args) > 0 else '2002 (French Version)'
    test_yt = args[1] if len(args) > 1 else 'OVH9iagwqI8'
    res = process_song(c, test_title, test_yt, dry_run=dry_run, force=force)
    print("Result:", res)
