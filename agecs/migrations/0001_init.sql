-- AGECS 0001: core tables, provenance ledger, memories (MCA-X aligned).
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    checksum TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS domains (
    domain_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    access_policy TEXT NOT NULL DEFAULT 'tenant',
    keywords_json TEXT NOT NULL DEFAULT '[]',
    types_json TEXT NOT NULL DEFAULT '[]',
    schema_version TEXT NOT NULL DEFAULT '1.0'
);
CREATE TABLE IF NOT EXISTS config_kv (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL DEFAULT 'other'
        CHECK (entity_type IN ('person','org','place','artifact','concept','event','other')),
    canonical_name TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    UNIQUE (canonical_name, entity_type)
);
CREATE TABLE IF NOT EXISTS provenance_ledger (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    entry_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS ledger_no_update
BEFORE UPDATE ON provenance_ledger
BEGIN SELECT RAISE(ABORT, 'provenance_ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS ledger_no_delete
BEFORE DELETE ON provenance_ledger
BEGIN SELECT RAISE(ABORT, 'provenance_ledger is append-only'); END;
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    domain_id TEXT NOT NULL DEFAULT 'general_knowledge',
    domain TEXT NOT NULL DEFAULT 'general_knowledge',
    kind TEXT NOT NULL DEFAULT 'fact'
        CHECK (kind IN ('fact','preference','procedure','observation','summary')),
    record_type TEXT NOT NULL DEFAULT 'note',
    content_json TEXT NOT NULL,
    content_text TEXT NOT NULL,
    entity_refs_json TEXT NOT NULL DEFAULT '[]',
    confidence REAL CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
    evidence_refs_json TEXT NOT NULL DEFAULT '[]',
    epistemic_status TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK (epistemic_status IN ('OBSERVED','INFERRED','HYPOTHETICAL','CONTRADICTED','UNKNOWN','VERIFIED')),
    layer INTEGER NOT NULL DEFAULT 3 CHECK (layer BETWEEN 0 AND 5),
    importance REAL NOT NULL DEFAULT 0.5,
    dimensions_json TEXT NOT NULL DEFAULT '{}',
    attributes_json TEXT NOT NULL DEFAULT '{}',
    relationships_json TEXT NOT NULL DEFAULT '[]',
    acl_json TEXT NOT NULL DEFAULT '{}',
    provenance_json TEXT NOT NULL DEFAULT '{}',
    schema_version TEXT NOT NULL DEFAULT '1.0',
    record_version INTEGER NOT NULL DEFAULT 1,
    valid_from TEXT,
    valid_until TEXT,
    superseded_by TEXT,
    archived INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    compaction_state TEXT NOT NULL DEFAULT 'active'
        CHECK (compaction_state IN ('active','summarized','archived'))
);
CREATE INDEX IF NOT EXISTS idx_memories_domain ON memories (tenant_id, domain_id, archived, created_at, id);
CREATE INDEX IF NOT EXISTS idx_memories_epistemic ON memories (tenant_id, epistemic_status, archived);
CREATE INDEX IF NOT EXISTS idx_memories_created ON memories (created_at, id);
CREATE INDEX IF NOT EXISTS idx_memories_valid ON memories (valid_from, valid_until);
