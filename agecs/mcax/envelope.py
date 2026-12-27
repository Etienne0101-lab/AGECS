"""MetadataEnvelope v1.0 — byte-compatible with MCA-X.

Every embedding row carries the full envelope (epistemic, temporal,
provenance, ACL, embedding-space) plus denormalized filter columns, so
search can filter/rerank/cite from the carried metadata alone.
``metadata_hash`` is sha256 over the MCA-X canonical JSON of the
envelope without the hash field; tampering or staleness is detectable
by recomputation. Provenance derivation is append-only.
"""
from __future__ import annotations

import copy

from ..canonical import canonical_json
from ..hashing import sha256_hex

ENVELOPE_SCHEMA_VERSION = "1.0"
ENVELOPE_FIELDS = (
    "envelope_schema_version", "kind", "record_id", "tenant_id", "domain_id",
    "entity_ids", "record_type", "epistemic_status", "confidence", "temporal",
    "provenance", "relationships", "abstraction", "memory_layer",
    "importance", "acl", "schema_version", "record_version", "content_hash",
    "archived", "created_at", "updated_at", "embedding_space", "metadata_hash",
)
TEMPORAL_FIELDS = ("valid_from", "valid_until", "recorded_at", "superseded_by")
PROVENANCE_FIELDS = ("source_id", "source_type", "source_uri", "author",
                     "retrieved_at", "derivation")


def content_hash(content: str) -> str:
    return sha256_hex(content or "")


def normalize_provenance(prov: dict | None) -> dict:
    prov = dict(prov or {})
    out = {
        "source_id": prov.pop("source_id", None) or prov.pop("source", None),
        "source_type": prov.pop("source_type", None),
        "source_uri": (prov.pop("source_uri", None) or prov.pop("uri", None)
                       or prov.pop("url", None)),
        "author": prov.pop("author", None),
        "retrieved_at": prov.pop("retrieved_at", None),
        "derivation": list(prov.pop("derivation", None) or []),
    }
    out.update(prov)  # preserve extra provenance keys verbatim
    return out


def _abstraction_level(record: dict):
    dims = record.get("dimensions") or {}
    ab = dims.get("abstraction",
                  (record.get("attributes") or {}).get("abstraction", "instance"))
    if isinstance(ab, dict):
        return ab.get("level", "instance")
    return ab


def build_envelope(record: dict, space: dict, kind: str = "record_embedding",
                   derivation_event: dict | None = None) -> dict:
    prov = normalize_provenance(record.get("provenance"))
    if derivation_event:
        prov["derivation"] = prov["derivation"] + [derivation_event]
    attrs = record.get("attributes") or {}
    env = {
        "envelope_schema_version": ENVELOPE_SCHEMA_VERSION,
        "kind": kind,
        "record_id": record.get("record_id"),
        "tenant_id": record.get("tenant_id", "default"),
        "domain_id": record.get("domain_id"),
        "entity_ids": list(record.get("entity_ids") or []),
        "record_type": record.get("record_type"),
        "epistemic_status": record.get("epistemic_status", "UNKNOWN"),
        "confidence": record.get("confidence"),
        "temporal": {
            "valid_from": record.get("valid_from"),
            "valid_until": record.get("valid_until"),
            "recorded_at": record.get("created_at"),
            "superseded_by": record.get("superseded_by") or attrs.get("superseded_by"),
        },
        "provenance": prov,
        "relationships": copy.deepcopy(record.get("relationships") or []),
        "abstraction": _abstraction_level(record),
        "memory_layer": record.get("layer", 3),
        "importance": record.get("importance", 0.5),
        "acl": copy.deepcopy(record.get("acl") or {}),
        "schema_version": str(record.get("schema_version", "1.0")),
        "record_version": record.get("version", 1),
        "content_hash": content_hash(record.get("content", "")),
        "archived": bool(record.get("archived")),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "embedding_space": {
            "space_id": space.get("space_id"),
            "geometry": space.get("geometry"),
            "model": space.get("model"),
            "version": str(space.get("version", "1")),
            "dim": space.get("dim"),
        },
    }
    env["metadata_hash"] = metadata_hash(env)
    return env


def metadata_hash(env: dict) -> str:
    body = {k: v for k, v in env.items() if k != "metadata_hash"}
    return sha256_hex(canonical_json(body))


def verify_envelope(env: dict) -> list:
    """Integrity/schema errors ([] = valid). Detects tampering."""
    if not isinstance(env, dict):
        return ["envelope is not an object"]
    errors = [f"missing field: {f}" for f in ENVELOPE_FIELDS if f not in env]
    temporal = env.get("temporal") or {}
    errors += [f"missing temporal field: {f}" for f in TEMPORAL_FIELDS
               if f not in temporal]
    prov = env.get("provenance") or {}
    errors += [f"missing provenance field: {f}" for f in PROVENANCE_FIELDS
               if f not in prov]
    if env.get("metadata_hash") != metadata_hash(env):
        errors.append("metadata_hash mismatch (tampered or stale envelope)")
    return errors


def with_derivation(env: dict, event: dict, at: str) -> dict:
    """Append a derivation event (provenance is append-only); re-hash."""
    out = copy.deepcopy(env)
    prov = out.setdefault("provenance", {})
    prov["derivation"] = list(prov.get("derivation") or []) + [{"at": at, **event}]
    out["metadata_hash"] = metadata_hash(out)
    return out


def citation(env: dict) -> dict:
    prov = env.get("provenance") or {}
    temporal = env.get("temporal") or {}
    return {"record_id": env.get("record_id"),
            "source_id": prov.get("source_id"),
            "source_type": prov.get("source_type"),
            "source_uri": prov.get("source_uri"),
            "domain_id": env.get("domain_id"),
            "epistemic_status": env.get("epistemic_status"),
            "valid_from": temporal.get("valid_from"),
            "valid_until": temporal.get("valid_until"),
            "metadata_hash": env.get("metadata_hash")}
