"""Entity normalization, deterministic IDs, alias resolution."""
from __future__ import annotations

import json
import re
import unicodedata

from ..canonical import canonical_json
from ..hashing import sha256_hex

ENTITY_TYPES = ("person", "org", "place", "artifact", "concept", "event", "other")
# Capitalized multi-word phrases, e.g. "Roosevelt Island", "Summit Street Dam".
_PHRASE = re.compile(r"\b(?:[A-Z][a-z]+)(?:\s+(?:[A-Z][a-z]+|of|the|de))+\b")
_SENTENCE_START = re.compile(r"(?:^|[.!?]\s+)([A-Z][a-z]+)\b")


def normalize_name(name: str) -> str:
    return unicodedata.normalize("NFC", name or "").strip().casefold()


def entity_id(canonical_name: str, entity_type: str = "other") -> str:
    digest = sha256_hex(canonical_json(
        {"name": normalize_name(canonical_name), "type": entity_type}))
    return "ent_" + digest[:16]


def extract_entities(text: str) -> list:
    """Deterministic capitalized-phrase extraction -> [(name, type)]."""
    found = {}
    for match in _PHRASE.finditer(text or ""):
        name = match.group(0).strip()
        # Trim trailing connector words captured by the pattern.
        name = re.sub(r"\s+(?:of|the|de)$", "", name)
        if len(name) > 2:
            found[normalize_name(name)] = name
    return [(found[k], "other") for k in sorted(found)]


def upsert_entity(conn, clock, name: str, entity_type: str = "other",
                  aliases: list | None = None) -> str:
    if entity_type not in ENTITY_TYPES:
        entity_type = "other"
    canonical = normalize_name(name)
    eid = entity_id(canonical, entity_type)
    row = conn.execute("SELECT aliases_json FROM entities WHERE id = ?",
                       (eid,)).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO entities (id, entity_type, canonical_name,"
            " aliases_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (eid, entity_type, canonical,
             canonical_json(sorted(set(aliases or []))), clock.now_utc()))
    elif aliases:
        merged = sorted(set(json.loads(row[0])) | set(aliases))
        conn.execute("UPDATE entities SET aliases_json = ? WHERE id = ?",
                     (canonical_json(merged), eid))
    return eid


def resolve_alias(conn, name: str) -> str | None:
    """Resolve a name or alias to an entity id, or None."""
    canonical = normalize_name(name)
    row = conn.execute(
        "SELECT id FROM entities WHERE canonical_name = ?"
        " ORDER BY entity_type ASC, id ASC LIMIT 1", (canonical,)).fetchone()
    if row:
        return row[0]
    for eid, aliases_json in conn.execute(
            "SELECT id, aliases_json FROM entities ORDER BY id ASC"):
        if canonical in {normalize_name(a) for a in json.loads(aliases_json)}:
            return eid
    return None
