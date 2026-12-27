"""MCA-X record shape: export / import with byte-stable round-trip.

Export lines are canonical JSON (MCA-X byte-compatible), sorted by
record_id, carrying embeddings with their metadata envelopes verbatim.
Import preserves record_id, timestamps and version, so
export -> import into a fresh DB -> export is byte-identical.
"""
from __future__ import annotations

import json

from ..canonical import canonical_json
from ..validator import ValidationError, load_schema, validate
from .domains import DOMAIN_IDS, EPISTEMIC_STATUSES

# Fields MCA-X edge sync posts to /api/v1/memory/records.
SYNC_FIELDS = ("record_id", "domain_id", "record_type", "content",
               "entity_ids", "epistemic_status", "confidence", "provenance",
               "attributes", "relationships", "dimensions", "schema_version",
               "acl", "layer", "importance", "valid_from", "valid_until",
               "archived", "superseded_by", "created_at")


def validate_record_shape(record: dict) -> list:
    """MCA-X-aligned record validation. Returns error strings."""
    errors = [f"{e['path']}: {e['message']}"
              for e in validate(record, load_schema("mca_x_record"))]
    if record.get("domain_id") not in DOMAIN_IDS:
        errors.append(f"domain_id: unknown domain {record.get('domain_id')!r}")
    status = record.get("epistemic_status", "UNKNOWN")
    if status not in EPISTEMIC_STATUSES:
        errors.append(f"epistemic_status: must be one of {EPISTEMIC_STATUSES}")
    prov = record.get("provenance") or {}
    if status == "VERIFIED" and not (prov.get("source_id") or prov.get("source")):
        errors.append("provenance: VERIFIED records require source provenance")
    vf, vu = record.get("valid_from"), record.get("valid_until")
    if vf and vu and str(vf) > str(vu):
        errors.append("temporal validity: valid_from must be <= valid_until")
    if record.get("domain_id") == "legal_regulatory":
        attrs = record.get("attributes") or {}
        if not attrs.get("jurisdiction"):
            errors.append("jurisdiction: required for legal records")
    if record.get("domain_id") == "causal_reasoning" and status == "VERIFIED":
        if not (record.get("attributes") or {}).get("mechanism"):
            errors.append("causal evidence: VERIFIED causal claim requires "
                          "a mechanism")
    return errors


def export_records(store, include_archived: bool = True,
                   limit: int = 100000) -> list:
    records = store.list_records(limit=limit,
                                 include_archived=include_archived)
    out = []
    for record in sorted(records, key=lambda r: r["record_id"]):
        out.append({**record,
                    "embeddings": store.embedding_rows(record["record_id"])})
    return out


def export_ndjson(store, include_archived: bool = True) -> str:
    lines = [canonical_json(r) for r in export_records(store, include_archived)]
    return "\n".join(lines) + ("\n" if lines else "")


def record_to_kwargs(record: dict) -> dict:
    return {
        "record_id": record["record_id"],
        "tenant_id": record.get("tenant_id", "default"),
        "domain_id": record["domain_id"],
        "record_type": record.get("record_type", "note"),
        "kind": record.get("kind", "fact"),
        "content": record["content"],
        "entity_ids": list(record.get("entity_ids") or []),
        "evidence_refs": list(record.get("evidence_refs") or []),
        "epistemic_status": record.get("epistemic_status", "UNKNOWN"),
        "confidence": record.get("confidence"),
        "provenance": record.get("provenance") or {},
        "attributes": record.get("attributes") or {},
        "relationships": record.get("relationships") or [],
        "dimensions": record.get("dimensions") or {},
        "schema_version": str(record.get("schema_version", "1.0")),
        "acl": record.get("acl") or {},
        "layer": record.get("layer", 3),
        "importance": record.get("importance", 0.5),
        "valid_from": record.get("valid_from"),
        "valid_until": record.get("valid_until"),
        "archived": bool(record.get("archived")),
        "superseded_by": record.get("superseded_by"),
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "record_version": record.get("version", 1),
        "ledger_type": "record.import",
    }


def import_records(store, records: list) -> list:
    """Validate then batch-import MCA-X records (idempotent by id)."""
    for record in records:
        errors = validate_record_shape(record)
        if errors:
            raise ValidationError(
                f"invalid MCA-X record {record.get('record_id')!r}: "
                + "; ".join(errors))
    return store.batch_create([record_to_kwargs(r) for r in records])


def import_ndjson(store, text: str) -> list:
    records = [json.loads(line) for line in text.splitlines() if line.strip()]
    return import_records(store, records)
