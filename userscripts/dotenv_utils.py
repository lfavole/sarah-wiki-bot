# -*- coding: utf-8 -*-
"""
dotenv_utils.py - Utilitaire centralisé de chargement du fichier .env à la racine du projet.
"""

import glob
import os

_RUNTIME_PREFIXES = ("YTPTUBE_", "WIKI_", "FANDOM_", "GITHUB_")


def _load_runtime_proc_env():
    """Charge en priorité les secrets injectés dans les processus runtime (ex: Node AI Studio)."""
    for proc_path in sorted(glob.glob("/proc/[0-9]*/environ")):
        try:
            with open(proc_path, "rb") as f:
                raw = f.read()
        except Exception:
            continue
        for entry in raw.split(b"\x00"):
            if b"=" not in entry:
                continue
            k_b, v_b = entry.split(b"=", 1)
            k = k_b.decode("utf-8", errors="ignore").strip()
            v = v_b.decode("utf-8", errors="ignore").strip()
            if k and v and k.startswith(_RUNTIME_PREFIXES) and not os.environ.get(k):
                os.environ[k] = v


def load_dotenv():
    """Charge les variables d'environnement runtime puis celles du fichier .env à la racine."""
    _load_runtime_proc_env()
    current_dir = os.path.dirname(os.path.abspath(__file__))
    for _ in range(3):
        env_path = os.path.join(current_dir, ".env")
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    if k and not os.environ.get(k):
                        os.environ[k] = v
            break
        parent = os.path.dirname(current_dir)
        if parent == current_dir:
            break
        current_dir = parent
