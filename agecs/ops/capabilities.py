"""Runtime capability detection (edge boxes vary; detect, do not assume).

Optional extras are probed with importlib.util.find_spec only — never
imported — so the zero-dependency core guarantee is untouched.
"""
from __future__ import annotations

import importlib.util
import platform
import sqlite3
import sys

from .. import __version__
from ..db import fts5_available
from ..embeddings import SPACES
from ..inference.registry import REGISTRY

OPTIONAL_EXTRAS = ("zstandard", "cryptography", "numpy")


def capabilities(conn=None, config=None) -> dict:
    caps = {
        "agecs_version": __version__,
        "python": platform.python_version(),
        "machine": platform.machine(),
        "system": platform.system(),
        "sqlite": sqlite3.sqlite_version,
        "fts5": fts5_available(conn) if conn is not None else None,
        "embedding_spaces": sorted(SPACES),
        "optional_extras_present": {
            name: importlib.util.find_spec(name) is not None
            for name in OPTIONAL_EXTRAS},
        "models": REGISTRY.list_models(),
        "backend_configured": bool(config and config.backend_url),
        "llm_configured": bool(config and config.llm_base_url),
        "network_default": "air-gapped (opt-in only)",
        "note": ("Runtime-detect RAM/SoC on device; device RAM is not "
                 "model-available RAM. Android target: Galaxy S24 FE, "
                 "Exynos 2400e, ARM64, 8 GB (llama.cpp KleidiAI path)."),
    }
    if conn is not None:
        caps["records"] = conn.execute(
            "SELECT COUNT(*) FROM memories").fetchone()[0]
        caps["ledger_entries"] = conn.execute(
            "SELECT COUNT(*) FROM provenance_ledger").fetchone()[0]
    return caps
