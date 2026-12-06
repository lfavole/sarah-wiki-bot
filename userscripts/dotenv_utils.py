# -*- coding: utf-8 -*-
"""
dotenv_utils.py - Utilitaire centralisé de chargement du fichier .env à la racine du projet.
"""

import os

def load_dotenv():
    """Charge les variables du fichier .env à la racine dans os.environ si elles n'y sont pas déjà."""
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
                    if k and k not in os.environ:
                        os.environ[k] = v
            break
        parent = os.path.dirname(current_dir)
        if parent == current_dir:
            break
        current_dir = parent
