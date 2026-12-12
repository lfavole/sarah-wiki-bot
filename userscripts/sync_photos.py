#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
userscripts/sync_photos.py
Synchronise les fichiers images (Fichier:*) manquants entre le Wiki local et Fandom
(téléchargement depuis le wiki source et téléversement via l'API MediaWiki).

Note : Fandom bloque généralement les téléversements directs depuis des IP cloud (HTTP 403).
Ce script est conçu pour être exécuté soit depuis une machine locale, soit via le workflow
GitHub Actions `.github/workflows/sync_photos_vpn.yml` connecté au VPN WireGuard.
"""

import json
import os
import sys
import urllib.parse
import urllib.request
from typing import Dict, Set

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

try:
    from client import MediaWikiClient, _safe_json_loads
except ImportError:
    from userscripts.client import MediaWikiClient, _safe_json_loads

FANDOM_SYSTEM_PREFIXES = ("Site-",)
FANDOM_SYSTEM_FILES = {"Wiki.png"}


def get_all_images(inst) -> Dict[str, str]:
    """Retourne {nom_fichier: url_directe} pour tous les fichiers du wiki."""
    import time
    files: Dict[str, str] = {}
    aicont = ""
    while True:
        params = {
            "action": "query",
            "list": "allimages",
            "ailimit": "500",
            "format": "json",
        }
        if aicont:
            params["aicontinue"] = aicont
        url = f"{inst.api_url}?{urllib.parse.urlencode(params)}"
        data = {}
        for attempt in range(4):
            req = urllib.request.Request(url, headers={"User-Agent": inst.user_agent})
            try:
                with inst.opener.open(req, timeout=45) as resp:
                    data = _safe_json_loads(resp.read().decode("utf-8"))
                break
            except Exception as e:
                if attempt == 3:
                    raise
                print(f"[{inst.name}] Retry allimages ({attempt + 1}/4): {e}")
                time.sleep(2 * (attempt + 1))
        for im in data.get("query", {}).get("allimages", []):
            name = im.get("name", "")
            im_url = im.get("url", "")
            if name and im_url:
                files[name] = im_url
        aicont = data.get("continue", {}).get("aicontinue", "")
        if not aicont:
            break
    return files


def download_bytes(url: str, inst, referer: str) -> bytes:
    import time
    user_agents = [
        inst.user_agent,
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    ]
    last_err = None
    for idx, ua in enumerate(user_agents):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": ua,
                "Referer": referer,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            },
        )
        try:
            with inst.opener.open(req, timeout=45) as resp:
                return resp.read()
        except Exception as e:
            last_err = e
            if idx < len(user_agents) - 1:
                time.sleep(2 * (idx + 1))
    raise last_err


def main():
    dry_run = "--dry-run" in sys.argv
    client = MediaWikiClient(dual_sync=True)
    if not client.login():
        print("[!] Échec d'authentification MediaWiki.")
        sys.exit(1)

    loc_imgs = get_all_images(client.local)
    fan_imgs = get_all_images(client.fandom)
    loc_lower = {k.lower() for k in loc_imgs}
    fan_lower = {k.lower() for k in fan_imgs}

    print(f"Fichiers recensés — Local : {len(loc_imgs)} | Fandom : {len(fan_imgs)}")

    missing_on_fandom = sorted(
        f for f in (set(loc_imgs.keys()) - set(fan_imgs.keys()))
        if f.lower() not in fan_lower
    )
    missing_on_local = sorted(
        f for f in (set(fan_imgs.keys()) - set(loc_imgs.keys()))
        if not f.startswith(FANDOM_SYSTEM_PREFIXES)
        and f not in FANDOM_SYSTEM_FILES
        and f.lower() not in loc_lower
    )

    print(f"Manquants sur Fandom : {len(missing_on_fandom)}")
    print(f"Manquants sur Local  : {len(missing_on_local)}")

    errors = 0

    for fname in missing_on_fandom:
        src_url = loc_imgs[fname]
        print(f"-> [Local -> Fandom] {fname}")
        if dry_run:
            continue
        try:
            img_bytes = download_bytes(src_url, client.local, "https://sarah-wiki.lfavole.fr/")
            ok = client.fandom.upload_file(fname, img_bytes, comment="Synchronisation photo depuis Wiki local")
            if not ok:
                errors += 1
        except Exception as e:
            print(f"  [Erreur] {fname} : {e}")
            errors += 1

    for fname in missing_on_local:
        src_url = fan_imgs[fname]
        print(f"-> [Fandom -> Local] {fname}")
        if dry_run:
            continue
        try:
            img_bytes = download_bytes(src_url, client.fandom, "https://sarah.fandom.com/")
            ok = client.local.upload_file(fname, img_bytes, comment="Synchronisation photo depuis Fandom")
            if not ok:
                errors += 1
        except Exception as e:
            print(f"  [Erreur] {fname} : {e}")
            errors += 1

    if errors:
        print(f"[!] Synchronisation terminée avec {errors} erreur(s).")
        sys.exit(1)
    print("✓ Synchronisation des photos terminée sans erreur.")


if __name__ == "__main__":
    main()
