-- AGECS 0002: evidence, claims, envelope-carrying embeddings, sync queue.
CREATE TABLE IF NOT EXISTS evidence (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL DEFAULT 'manual'
        CHECK (source_type IN ('file','text','url_offline','sensor','manual')),
    source_ref TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL,
    content_text TEXT NOT NULL DEFAULT '',
    captured_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS claims (
    id TEXT PRIMARY KEY,
    memory_id TEXT NOT NULL REFERENCES memories (id),
    statement TEXT NOT NULL,
    evidence_id TEXT REFERENCES evidence (id),
    confidence REAL CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
    status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (status IN ('supported','unverified','contradicted')),
    epistemic_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_claims_memory ON claims (memory_id, created_at, id);
CREATE TABLE IF NOT EXISTS embeddings (
    record_id TEXT NOT NULL REFERENCES memories (id),
    space_id TEXT NOT NULL,
    vector_int8 BLOB NOT NULL,
    norm REAL NOT NULL,
    metadata_envelope_json TEXT NOT NULL,
    metadata_hash TEXT NOT NULL,
    domain_id TEXT NOT NULL,
    epistemic_status TEXT NOT NULL,
    valid_from TEXT,
    valid_until TEXT,
    archived INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (record_id, space_id)
);
CREATE INDEX IF NOT EXISTS idx_embeddings_filter
    ON embeddings (space_id, domain_id, epistemic_status, archived);
CREATE TABLE IF NOT EXISTS sync_queue (
    record_id TEXT PRIMARY KEY REFERENCES memories (id),
    enqueued_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued','acked','failed'))
);
CREATE INDEX IF NOT EXISTS idx_sync_status ON sync_queue (status, enqueued_at, record_id);
