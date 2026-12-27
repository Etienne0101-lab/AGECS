# Architecture

```
                ┌──────────────────────────────────────────────┐
   CLI / HTTP   │  agecs.cli            agecs.server           │
  (127.0.0.1)   │  (python -m agecs)    (read-only default)    │
                └───────────────┬──────────────────────────────┘
                                │
                ┌───────────────▼──────────────────────────────┐
                │  orchestration: RETRIEVE → HYPOTHESIZE →     │
                │  VERIFY → SYNTHESIZE → COMMIT                │
                │  symbolic rules · evidence attributor ·      │
                │  guarded composition · schema-constrained    │
                │  generation (repair once, then abstain)      │
                └───┬───────────────┬───────────────┬──────────┘
                    │               │               │
        ┌───────────▼───┐  ┌────────▼───────┐  ┌────▼─────────────────┐
        │ memory store  │  │ inference      │  │ mcax alignment       │
        │ retrieval     │  │ stub (default) │  │ domains · envelope · │
        │ entities      │  │ llama.cpp sub- │  │ records · bridge     │
        │ episodes      │  │ process ·      │  │ (opt-in network)     │
        │ evidence      │  │ OpenAI-compat  │  └────┬─────────────────┘
        └───────┬───────┘  └────────────────┘       │ POST /api/v1/
                │                                   │ memory/records
        ┌───────▼───────────────────────────────────▼──────────┐
        │ SQLite (single file): memories · claims · evidence · │
        │ entities · episodes · reasoning_steps · embeddings   │
        │ (int8 + envelope) · memories_fts (FTS5) · sync_queue │
        │ provenance_ledger (append-only hash chain, triggers) │
        └──────────────────────────────────────────────────────┘
```

## Invariants

- **Air-gapped by default.** Network code exists in exactly two
  modules (`mcax/bridge.py`, `inference/openai_compat_adapter.py`)
  and activates only on explicit configuration. The air-gap test
  monkeypatches sockets and runs init → ingest → query → verify →
  offline sync.
- **Determinism.** Injected Clock everywhere; content-addressed ids;
  canonical JSON for all persisted JSON and hashing; explicit
  `ORDER BY` and sorted iteration; `--deterministic` runs produce
  byte-identical ledger hash sequences on fresh databases.
- **Ledger.** Every write appends a hash-chained entry in the same
  transaction; UPDATE/DELETE raise via triggers; verification is
  checkpointed-incremental with full verify always available.
- **Epistemic guard.** Assert only VERIFIED/OBSERVED with source;
  qualify INFERRED; flag hypothetical/contradicted/unknown/expired/
  unsourced; abstain when nothing is assertable. Model output is
  stored INFERRED only. Confidence is null until calibrated.
- **Untrusted evidence.** Retrieved content is fenced as data in
  prompts, never instructions.
- **Zero-dependency core.** Python 3.11+ stdlib + `sqlite3` only,
  enforced by an AST scan test. Optional extras are declared and
  probed, never imported in v1.

## Performance notes

Batch ingest prepares rows in Python and writes memories, embeddings,
FTS rows, sync queue and ledger entries with `executemany` in one
transaction. Embeddings are int8 BLOBs (64 bytes/vector/space) with
denormalized filter columns; cosine is computed directly on int8
values. Retrieval is FTS5-first with int8 cosine reranking (full
cosine scan only when lexical candidates are scarce or a domain
gate is set), then MMR-selects and presents in the
deterministic total order (score DESC, created_at ASC, id ASC).
`agecs benchmark` measures ingest/query/verify on a synthetic corpus
and reports machine-local numbers honestly.
