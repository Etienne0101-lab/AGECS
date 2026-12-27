"""Canonical JSON serialization.

Byte-compatible with MCA-X: ``json.dumps(obj, sort_keys=True,
separators=(",", ":"), default=str)``. Note ``ensure_ascii`` therefore
defaults to True (a deliberate modification of the original directive,
which specified False) so that envelope ``metadata_hash`` values and
exported records are byte-identical across AGECS and MCA-X.
All hashing and all persisted JSON pass through :func:`canonical_json`.
"""
from __future__ import annotations

import json


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def canonical_bytes(obj) -> bytes:
    return canonical_json(obj).encode("utf-8")
