-- AGECS 0003: episodes (per-session hash chain) and reasoning steps.
CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    sequence_no INTEGER NOT NULL,
    event_type TEXT NOT NULL
        CHECK (event_type IN ('query','ingest','stage','answer','error')),
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    UNIQUE (session_id, sequence_no)
);
CREATE INDEX IF NOT EXISTS idx_episodes_session ON episodes (session_id, sequence_no);
CREATE TABLE IF NOT EXISTS reasoning_steps (
    id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    stage TEXT NOT NULL
        CHECK (stage IN ('retrieve','hypothesize','verify','synthesize','commit')),
    sequence_no INTEGER NOT NULL,
    input_refs_json TEXT NOT NULL DEFAULT '[]',
    output_json TEXT NOT NULL DEFAULT '{}',
    model_id TEXT NOT NULL DEFAULT 'local/extractive-fallback',
    prompt_hash TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok'
        CHECK (status IN ('ok','repaired','abstained','error')),
    created_at TEXT NOT NULL,
    UNIQUE (trace_id, sequence_no)
);
CREATE INDEX IF NOT EXISTS idx_steps_trace ON reasoning_steps (trace_id, sequence_no);
