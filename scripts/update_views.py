#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/update_views.py

Script périodique de mise à jour des vues YouTube.
"""

import os
import sys

parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

import update_views_cache

if __name__ == "__main__":
    update_views_cache.main()
