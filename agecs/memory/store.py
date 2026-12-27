"""Typed persistent memory store (MCA-X record shape).

Writes are content-addressed and idempotent: the record id is
``rec_<sha256(canonical{content, domain_id, tenant_id, source_id})[:24]>``
unless an explicit id is supplied (MCA-X import). Re-creating the same
record returns the existing row with no duplicate ledger entry — this
is what makes bridge sync and re-ingest safe.

Every create/update appends a provenance-ledger entry in the same
transaction, (re)builds both MCA-X embedding spaces as int8 BLOBs
with full metadata envelopes, maintains the FTS5 index when present,
and enqueues the record for opt-in bridge sync. Batch ingest prepares
all rows in Python and writes with executemany in ONE transaction.
"""
from __future__ import annotations

import json

from .. import embeddings as emb
from ..canonical import canonical_json
from ..db import fts5_available, transaction
from ..hashing import content_id, sha256_hex
from ..ledger import append_entry, head, prepare_entry
from ..mcax.domains import (DOMAIN_IDS, EPISTEMIC_STATUSES, MEMORY_KINDS,
                            classify_domain)
from ..mcax.envelope import build_envelope, content_hash, normalize_provenance
from ..validator import ValidationError, load_schema, validate
from .entities import extract_entities, upsert_entity

_MEMORY_SCHEMA = None


def _memory_schema():
    global _MEMORY_SCHEMA
    if _MEMORY_SCHEMA is None:
        _MEMORY_SCHEMA = load_schema("memory")
    return _MEMORY_SCHEMA


def row_to_record(row) -> dict:
    """SQLite memories row -> MCA-X record dict."""
    return {
        "record_id": row["id"],
        "tenant_id": row["tenant_id"],
        "domain_id": row["domain_id"],
        "record_type": row["record_type"],
        "kind": row["kind"],
        "content": row["content_text"],
        "entity_ids": json.loads(row["entity_refs_json"]),
        "evidence_refs": json.loads(row["evidence_refs_json"]),
        "epistemic_status": row["epistemic_status"],
        "confidence": row["confidence"],
        "provenance": json.loads(row["provenance_json"]),
        "attributes": json.loads(row["attributes_json"]),
        "relationships": json.loads(row["relationships_json"]),
        "dimensions": json.loads(row["dimensions_json"]),
        "schema_version": row["schema_version"],
        "acl": json.loads(row["acl_json"]),
        "layer": row["layer"],
        "importance": row["importance"],
        "valid_from": row["valid_from"],
        "valid_until": row["valid_until"],
        "archived": bool(row["archived"]),
        "superseded_by": row["superseded_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "version": row["record_version"],
    }


class MemoryStore:
    __slots__ = ("conn", "clock", "tenant_id", "_fts")

    def __init__(self, conn, clock, tenant_id: str = "default"):
        self.conn = conn
        self.clock = clock
        self.tenant_id = tenant_id
        self._fts = fts5_available(conn)

    # -- preparation ----------------------------------------------------
    def _prepare(self, kw: dict) -> dict:
        content = kw.get("content", "")
        if not isinstance(content, str) or not content.strip():
            raise ValidationError("content: non-empty string required")
        domain_id = kw.get("domain_id") or classify_domain(content)[0]
        if domain_id not in DOMAIN_IDS:
            raise ValidationError(f"unknown domain_id {domain_id!r}")
        kind = kw.get("kind", "fact")
        if kind not in MEMORY_KINDS:
            raise ValidationError(f"kind must be one of {MEMORY_KINDS}")
        status = kw.get("epistemic_status", "UNKNOWN")
        if status not in EPISTEMIC_STATUSES:
            raise ValidationError(f"epistemic_status must be one of {EPISTEMIC_STATUSES}")
        confidence = kw.get("confidence")
        if confidence is not None and not (isinstance(confidence, (int, float))
                                           and 0.0 <= confidence <= 1.0):
            raise ValidationError("confidence: null (uncalibrated) or number in [0,1]")
        layer = kw.get("layer", 3)
        if layer not in range(6):
            raise ValidationError("layer: must be 0..5")
        provenance = normalize_provenance(kw.get("provenance"))
        if status == "VERIFIED" and not provenance.get("source_id"):
            raise ValidationError("provenance: VERIFIED records require source_id")
        valid_from, valid_until = kw.get("valid_from"), kw.get("valid_until")
        if valid_from and valid_until and str(valid_from) > str(valid_until):
            raise ValidationError("temporal validity: valid_from must be <= valid_until")
        tenant_id = kw.get("tenant_id", self.tenant_id)
        record_id = kw.get("record_id") or content_id("rec_", {
            "content": content, "domain_id": domain_id,
            "tenant_id": tenant_id, "source_id": provenance.get("source_id")})
        now = self.clock.now_utc()
        created_at = kw.get("created_at") or now
        updated_at = kw.get("updated_at") or created_at
        entity_refs = kw.get("entity_ids")
        entity_names = []
        if entity_refs is None:
            entity_names = extract_entities(content)
            entity_refs = []  # filled during insert (needs DB for upsert)
        dimensions = kw.get("dimensions") or {
            "semantic": {"domain_id": domain_id},
            "temporal": {"valid_from": valid_from, "valid_until": valid_until},
            "relational": {"entity_ids": list(entity_refs)},
            "causal": None,
            "epistemic": {"status": status},
            "abstraction": "instance",
        }
        record = {
            "record_id": record_id, "tenant_id": tenant_id,
            "domain_id": domain_id, "record_type": kw.get("record_type", "note"),
            "kind": kind, "content": content,
            "entity_ids": list(entity_refs),
            "evidence_refs": list(kw.get("evidence_refs") or []),
            "epistemic_status": status, "confidence": confidence,
            "provenance": provenance,
            "attributes": kw.get("attributes") or {},
            "relationships": kw.get("relationships") or [],
            "dimensions": dimensions,
            "schema_version": str(kw.get("schema_version", "1.0")),
            "acl": kw.get("acl") or {}, "layer": layer,
            "importance": float(kw.get("importance", 0.5)),
            "valid_from": valid_from, "valid_until": valid_until,
            "archived": bool(kw.get("archived", False)),
            "superseded_by": kw.get("superseded_by"),
            "created_at": created_at, "updated_at": updated_at,
            "version": int(kw.get("record_version", kw.get("version", 1))),
        }
        return {"record": record, "entity_names": entity_names,
                "enqueue_sync": kw.get("enqueue_sync", True),
                "ledger_type": kw.get("ledger_type", "memory.create")}

    def _finalize_entities(self, prepared: dict) -> None:
        record = prepared["record"]
        if prepared["entity_names"]:
            ids = [upsert_entity(self.conn, self.clock, name, etype)
                   for name, etype in prepared["entity_names"]]
            record["entity_ids"] = sorted(set(ids))
            rel = record["dimensions"].get("relational")
            if isinstance(rel, dict) and not rel.get("entity_ids"):
                rel["entity_ids"] = list(record["entity_ids"])

    def _rows_for(self, prepared: dict):
        record = prepared["record"]
        content_json = {"kind": record["kind"], "text": record["content"],
                        "confidence": record["confidence"],
                        "entity_refs": record["entity_ids"],
                        "evidence_refs": record["evidence_refs"],
                        "domain": record["domain_id"]}
        errors = validate(content_json, _memory_schema())
        if errors:
            raise ValidationError("memory schema validation failed", errors)
        memory_row = (
            record["record_id"], record["tenant_id"], record["domain_id"],
            record["domain_id"], record["kind"], record["record_type"],
            canonical_json(content_json), record["content"],
            canonical_json(record["entity_ids"]), record["confidence"],
            canonical_json(record["evidence_refs"]), record["epistemic_status"],
            record["layer"], record["importance"],
            canonical_json(record["dimensions"]),
            canonical_json(record["attributes"]),
            canonical_json(record["relationships"]),
            canonical_json(record["acl"]),
            canonical_json(record["provenance"]), record["schema_version"],
            record["version"], record["valid_from"], record["valid_until"],
            record["superseded_by"], 1 if record["archived"] else 0,
            content_hash(record["content"]), record["created_at"],
            record["updated_at"],
            "archived" if record["archived"] else "active")
        embedding_rows = []
        for space_id in sorted(emb.SPACES):
            result = emb.embed(record["content"], space_id)
            blob, norm = emb.quantize_int8(result["vector"])
            env = build_envelope(record, result["space"])
            embedding_rows.append((
                record["record_id"], space_id, blob, norm,
                canonical_json(env), env["metadata_hash"], record["domain_id"],
                record["epistemic_status"], record["valid_from"],
                record["valid_until"], 1 if record["archived"] else 0))
        return memory_row, embedding_rows

    # -- writes -----------------------------------------------------------
    def batch_create(self, items: list) -> list:
        """Create many records in ONE transaction (executemany).

        Existing content-addressed ids are returned as-is (idempotent).
        Returns MCA-X record dicts in input order.
        """
        prepared = [self._prepare(kw) for kw in items]
        results: list = [None] * len(prepared)
        with transaction(self.conn):
            for i, p in enumerate(prepared):
                existing = self.get_record(p["record"]["record_id"])
                if existing is not None:
                    results[i] = existing
                    p["skip"] = True
                else:
                    self._finalize_entities(p)
            fresh = [p for p in prepared if not p.get("skip")]
            # Dedupe within the batch itself (same content-addressed id).
            seen, unique = set(), []
            for p in fresh:
                rid = p["record"]["record_id"]
                if rid not in seen:
                    seen.add(rid)
                    unique.append(p)
            memory_rows, embedding_rows, fts_rows, sync_rows = [], [], [], []
            ledger_rows = []
            prev = head(self.conn)
            now = self.clock.now_utc()
            for p in unique:
                mrow, erows = self._rows_for(p)
                memory_rows.append(mrow)
                embedding_rows.extend(erows)
                fts_rows.append((p["record"]["record_id"],
                                 p["record"]["content"],
                                 p["record"]["domain_id"]))
                if p["enqueue_sync"]:
                    sync_rows.append((p["record"]["record_id"], now))
                row, prev = prepare_entry(
                    self.conn, p["ledger_type"],
                    {"record_id": p["record"]["record_id"],
                     "domain_id": p["record"]["domain_id"],
                     "epistemic_status": p["record"]["epistemic_status"],
                     "content_hash": content_hash(p["record"]["content"])},
                    now, prev=prev)
                ledger_rows.append(row)
            self.conn.executemany(
                "INSERT INTO memories (id, tenant_id, domain_id, domain, kind,"
                " record_type, content_json, content_text, entity_refs_json,"
                " confidence, evidence_refs_json, epistemic_status, layer,"
                " importance, dimensions_json, attributes_json,"
                " relationships_json, acl_json, provenance_json, schema_version,"
                " record_version, valid_from, valid_until, superseded_by,"
                " archived, content_hash, created_at, updated_at,"
                " compaction_state) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,"
                "?,?,?,?,?,?,?,?,?,?,?,?)", memory_rows)
            self.conn.executemany(
                "INSERT INTO embeddings (record_id, space_id, vector_int8, norm,"
                " metadata_envelope_json, metadata_hash, domain_id,"
                " epistemic_status, valid_from, valid_until, archived)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)", embedding_rows)
            if self._fts and fts_rows:
                self.conn.executemany(
                    "INSERT INTO memories_fts (id, content_text, domain_id)"
                    " VALUES (?, ?, ?)", fts_rows)
            if sync_rows:
                self.conn.executemany(
                    "INSERT OR IGNORE INTO sync_queue (record_id, enqueued_at)"
                    " VALUES (?, ?)", sync_rows)
            self.conn.executemany(
                "INSERT INTO provenance_ledger (seq, prev_hash, entry_hash,"
                " entry_type, payload_json, created_at) VALUES (?,?,?,?,?,?)",
                ledger_rows)
            for i, p in enumerate(prepared):
                if results[i] is None:
                    results[i] = p["record"]
        return results

    def create_memory(self, **kw) -> dict:
        return self.batch_create([kw])[0]

    def update_memory(self, record_id: str, **fields) -> dict:
        """Update mutable fields; re-embeds and re-envelopes atomically."""
        with transaction(self.conn):
            current = self.get_record(record_id)
            if current is None:
                raise ValidationError(f"unknown record {record_id!r}")
            merged = {**current, **fields}
            merged["record_id"] = record_id
            merged["record_version"] = current["version"] + 1
            merged["updated_at"] = self.clock.now_utc()
            merged["created_at"] = current["created_at"]
            prepared = self._prepare(merged)
            prepared["record"]["entity_ids"] = list(merged["entity_ids"])
            mrow, erows = self._rows_for(prepared)
            self.conn.execute("DELETE FROM embeddings WHERE record_id = ?",
                              (record_id,))
            if self._fts:
                self.conn.execute("DELETE FROM memories_fts WHERE id = ?",
                                  (record_id,))
            cols = ("tenant_id","domain_id","domain","kind","record_type",
                    "content_json","content_text","entity_refs_json",
                    "confidence","evidence_refs_json","epistemic_status",
                    "layer","importance","dimensions_json","attributes_json",
                    "relationships_json","acl_json","provenance_json",
                    "schema_version","record_version","valid_from",
                    "valid_until","superseded_by","archived","content_hash",
                    "created_at","updated_at","compaction_state")
            self.conn.execute(
                "UPDATE memories SET " + ", ".join(f"{c} = ?" for c in cols)
                + " WHERE id = ?", (*mrow[1:], record_id))
            self.conn.executemany(
                "INSERT INTO embeddings (record_id, space_id, vector_int8, norm,"
                " metadata_envelope_json, metadata_hash, domain_id,"
                " epistemic_status, valid_from, valid_until, archived)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)", erows)
            if self._fts:
                self.conn.execute(
                    "INSERT INTO memories_fts (id, content_text, domain_id)"
                    " VALUES (?, ?, ?)",
                    (record_id, prepared["record"]["content"],
                     prepared["record"]["domain_id"]))
            self.conn.execute(
                "INSERT INTO sync_queue (record_id, enqueued_at, status)"
                " VALUES (?, ?, 'queued')"
                " ON CONFLICT(record_id) DO UPDATE SET status='queued',"
                " enqueued_at=excluded.enqueued_at",
                (record_id, self.clock.now_utc()))
            append_entry(self.conn, "memory.update",
                         {"record_id": record_id,
                          "version": prepared["record"]["version"],
                          "content_hash": content_hash(
                              prepared["record"]["content"])}, self.clock)
            return prepared["record"]

    def create_claim(self, memory_id: str, statement: str, status: str = "unverified",
                     evidence_id: str | None = None, confidence=None,
                     epistemic_status: str = "UNKNOWN") -> dict:
        if status not in ("supported", "unverified", "contradicted"):
            raise ValidationError(f"invalid claim status {status!r}")
        claim_id = content_id("clm_", {"memory_id": memory_id,
                                       "statement": statement,
                                       "evidence_id": evidence_id}, 16)
        with transaction(self.conn):
            existing = self.conn.execute(
                "SELECT id FROM claims WHERE id = ?", (claim_id,)).fetchone()
            if existing:
                return {"id": claim_id, "memory_id": memory_id,
                        "statement": statement, "status": status,
                        "evidence_id": evidence_id, "confidence": confidence,
                        "epistemic_status": epistemic_status}
            self.conn.execute(
                "INSERT INTO claims (id, memory_id, statement, evidence_id,"
                " confidence, status, epistemic_status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (claim_id, memory_id, statement, evidence_id, confidence,
                 status, epistemic_status, self.clock.now_utc()))
            append_entry(self.conn, "claim.create",
                         {"claim_id": claim_id, "memory_id": memory_id,
                          "status": status}, self.clock)
        return {"id": claim_id, "memory_id": memory_id, "statement": statement,
                "status": status, "evidence_id": evidence_id,
                "confidence": confidence, "epistemic_status": epistemic_status}

    # -- reads --------------------------------------------------------------
    def get_record(self, record_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM memories WHERE id = ?",
                                (record_id,)).fetchone()
        return row_to_record(row) if row else None

    def list_records(self, limit: int = 100, domain_id: str | None = None,
                     include_archived: bool = False) -> list:
        sql = "SELECT * FROM memories WHERE tenant_id = ?"
        args: list = [self.tenant_id]
        if domain_id:
            sql += " AND domain_id = ?"
            args.append(domain_id)
        if not include_archived:
            sql += " AND archived = 0"
        sql += " ORDER BY created_at ASC, id ASC LIMIT ?"
        args.append(int(limit))
        return [row_to_record(r) for r in self.conn.execute(sql, args)]

    def embedding_rows(self, record_id: str) -> list:
        """MCA-X sync shape: envelope + hash verbatim, dequantized vector."""
        out = []
        for row in self.conn.execute(
                "SELECT space_id, vector_int8, metadata_envelope_json,"
                " metadata_hash FROM embeddings WHERE record_id = ?"
                " ORDER BY space_id ASC", (record_id,)):
            env = json.loads(row[2])
            out.append({"record_id": record_id,
                        "space": env["embedding_space"],
                        "vector": emb.dequantize_int8(row[1]),
                        "metadata_envelope": env,
                        "metadata_hash": row[3]})
        return out
