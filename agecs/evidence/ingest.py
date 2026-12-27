"""Evidence ingest: files/text -> evidence row + linked memory.

Source references are opaque and never fetched (air-gap). The raw
bytes hash is stored alongside the decoded text the attributor scores
against. Evidence + memory + ledger entries commit atomically.
"""
from __future__ import annotations

from pathlib import Path

from ..canonical import canonical_json
from ..db import transaction
from ..hashing import content_id, sha256_hex
from ..ledger import append_entry


def _ingest(store, raw: bytes, text: str, source_type: str, source_ref: str,
            source_id: str | None, domain_id, epistemic_status: str,
            kind: str, record_type: str, importance: float) -> dict:
    conn, clock = store.conn, store.clock
    content_digest = sha256_hex(raw)
    evidence_id = content_id("evd_", {"content_hash": content_digest,
                                      "source": source_ref}, 16)
    with transaction(conn):
        exists = conn.execute("SELECT id FROM evidence WHERE id = ?",
                              (evidence_id,)).fetchone()
        if not exists:
            conn.execute(
                "INSERT INTO evidence (id, source_type, source_ref,"
                " content_hash, content_text, captured_at, metadata_json)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (evidence_id, source_type, source_ref, content_digest, text,
                 clock.now_utc(),
                 canonical_json({"bytes": len(raw)})))
            append_entry(conn, "evidence.ingest",
                         {"evidence_id": evidence_id,
                          "source_type": source_type,
                          "content_hash": content_digest}, clock)
        record = store.create_memory(
            content=text, domain_id=domain_id, kind=kind,
            record_type=record_type, epistemic_status=epistemic_status,
            evidence_refs=[evidence_id], importance=importance,
            provenance={"source_id": source_id or evidence_id,
                        "source_type": source_type,
                        "source_uri": source_ref or None})
    return {"evidence_id": evidence_id, "record": record}


def ingest_text(store, text: str, domain_id: str | None = None,
                source_id: str | None = None,
                epistemic_status: str = "OBSERVED", kind: str = "fact",
                record_type: str = "note", importance: float = 0.5) -> dict:
    return _ingest(store, text.encode("utf-8"), text, "text",
                   source_id or "manual-text", source_id, domain_id,
                   epistemic_status, kind, record_type, importance)


def ingest_file(store, path, domain_id: str | None = None,
                source_id: str | None = None,
                epistemic_status: str = "OBSERVED", kind: str = "fact",
                record_type: str = "document",
                importance: float = 0.5) -> dict:
    path = Path(path)
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    return _ingest(store, raw, text, "file", str(path),
                   source_id or path.name, domain_id, epistemic_status,
                   kind, record_type, importance)
