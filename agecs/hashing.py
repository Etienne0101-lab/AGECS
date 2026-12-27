"""Hashing helpers. Content-addressed IDs only; no ambient entropy."""
from __future__ import annotations

import hashlib

from .canonical import canonical_json


def sha256_hex(data) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def chain_hash(prev_hash: str, payload) -> str:
    """Hash-chain link: sha256(prev_hash + canonical_json(payload))."""
    return sha256_hex(prev_hash + canonical_json(payload))


def content_id(prefix: str, obj, length: int = 24) -> str:
    """Deterministic content-addressed identifier, e.g. ``rec_<hex>``."""
    return prefix + sha256_hex(canonical_json(obj))[:length]
