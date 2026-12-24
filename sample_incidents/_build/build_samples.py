#!/usr/bin/env python3
"""Regenerate sample_incidents/inc_00* (classes 1-5 and the unseen queue-backlog case).
Deterministic: same output every run.

    python sample_incidents/_build/build_samples.py
"""
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

for name in ("s1", "s2", "s3", "s4", "s5", "s6"):
    importlib.import_module(name).build()
    print("built", name)