# AGECS — Air-Gapped Edge Cognitive Substrate

AGECS is a local-first, deterministic cognitive runtime for
disconnected edge boxes: typed persistent memory, an append-only
hash-chained provenance ledger, a five-stage orchestration state
machine, and schema-constrained generation — aligned field-for-field
with the MCA-X platform so records sync verbatim when a backend is
reachable. **Air-gap guarantee:** with default configuration AGECS
makes no network calls at all — no telemetry, no version checks, no
DNS. Network code paths (the MCA-X bridge and the OpenAI-compatible
inference adapter) exist only behind explicit opt-in configuration,
and the test suite proves the default pipeline never touches a socket.

## Zero-dependency

Runtime dependencies: **Python 3.11+ standard library and the bundled
`sqlite3` module only.** No `pip install` is required to run the
substrate — copy the tree onto a USB stick and run it. Optional
extras (`zstandard`, `cryptography`, `numpy`) are declared in
`pyproject.toml` for MCA-X parity, probed at runtime, and never
imported by the v1 core. An AST scan test enforces the stdlib-only
rule over `agecs/**/*.py`.

## Quickstart

```sh
python3 -m agecs init --root ./data --deterministic
python3 -m agecs ingest-text --root ./data --deterministic \
  --text "The pendulum period depends on length and gravitational acceleration." \
  --source-id field-note-1
python3 -m agecs query --root ./data --deterministic \
  --question "What does the pendulum period depend on?" --json
python3 -m agecs verify-ledger --root ./data --deterministic
```

Other commands: `ingest --file`, `trace`, `export`, `import-mcax`,
`compact`, `serve`, `sync`, `domains`, `capabilities`, `benchmark`,
`version`. Exit codes: 0 success, 2 validation, 3 ledger failure,
4 inference unavailable with stub fallback applied (answer still
printed), 5 config error.

## Determinism contract

Every timestamp comes from an injected Clock (`--deterministic` uses
a fixed clock); ids are content-addressed hashes; all persisted JSON
and hashing pass through MCA-X byte-compatible canonical JSON; all
queries and iterations have explicit deterministic order; the
provenance ledger and episode chains are hash-linked and verified on
init, on `verify-ledger`, and at the end of every orchestration run.
Running the same command sequence twice against two fresh databases
with `--deterministic` produces byte-identical ledger hash sequences
— this is tested, not just claimed.

## How it works

```
RETRIEVE ──► HYPOTHESIZE ──► VERIFY ──► SYNTHESIZE ──► COMMIT
 hybrid        schema-       symbolic    guarded        INFERRED
 FTS5+cosine   constrained   rules +     composition:   memory +
 domain gate   generation    evidence    assert VERIFIED claims +
 MMR           (repair once, attributor  /OBSERVED+src, episode,
               then abstain)             qualify        ledger
                                         INFERRED,      entries
                                         flag rest,
                                         abstain if
                                         nothing
                                         assertable
     │              │             │            │             │
     └──────────────┴─────────────┴────────────┴─────────────┘
                    one reasoning_steps row + one
                    provenance-ledger entry per stage

provenance_ledger:  GENESIS ─► seq1 ─► seq2 ─► seq3 ─► …  (hash chain,
                    UPDATE/DELETE blocked by triggers, checkpointed
                    incremental verify, full verify always available)

opt-in bridge:      sync_queue ─► POST /api/v1/memory/records
                    (MCA_X_BACKEND_URL + X-API-Key; offline = queued,
                    retained, idempotent via content-addressed ids)
```

## MCA-X integration

AGECS is the edge tier of the MCA-X family (see
`docs/MCA_X_INTEGRATION.md`): the same 14 domains, epistemic statuses
and guarded-assertion policy, MetadataEnvelope v1.0 with
byte-compatible `metadata_hash`, `euclidean-hash-v1` /
`poincare-hash-v1` hashing embeddings (a lexical baseline, not a
trained semantic model), and the same record/sync shapes.
`agecs export` / `agecs import-mcax` round-trip canonical NDJSON
byte-stably; `agecs sync` pushes queued records plus their
envelope-carrying embeddings to the backend when configured, and
reports the offline queue (touching no socket) when not. Confidence
is null until calibrated, model output is stored INFERRED only and
never auto-VERIFIED, and Gemma models are hard-excluded.

## Plugging in llama.cpp

Two paths, both optional, both falling back to the deterministic
extractive stub (`local/extractive-fallback`, honestly labelled
not-an-LLM) when unavailable:

- **Local server (recommended, incl. Android ARM64 KleidiAI):**
  run a llama.cpp server and set `LLAMACPP_BASE_URL`
  (e.g. `http://127.0.0.1:8080/v1`), optionally `LLAMACPP_API_KEY`.
  Any OpenAI-compatible endpoint works via `MCA_X_LLM_BASE_URL` /
  `MCA_X_LLM_API_KEY`.
- **Subprocess binary:** set `AGECS_LLAMACPP_BIN` and
  `AGECS_LLAMACPP_GGUF`. Generation is schema-constrained with a
  generated GBNF grammar, content-addressed under
  `<root>/grammars/<schema>.<sha256[:12]>.gbnf`.

With neither configured, the stub runs the full pipeline end-to-end
with no model present.

## Offline tests

```sh
python3 -m unittest discover -s tests -v
sh scripts/run_offline_checks.sh
python3 -m agecs benchmark   # machine-local measured timings
```

The suite (stdlib `unittest`, no network, no skips) covers
determinism, ledger tamper-evidence, air-gap socket guard,
stdlib-only AST scan, envelope integrity, MCA-X round-trip,
embedding quantization bounds, bridge offline queue and payload
shape, abstention, and CLI/server end-to-end.

## Security posture

Protected: tamper-evident provenance (hash chain + triggers),
epistemic guarding against unsupported assertion, prompt-injection
fencing of retrieved evidence, fail-closed write auth
(`MCA_X_API_KEYS="key:role:tenant"`), localhost-only inspection
server (127.0.0.1 enforced, read-only by default). **Not protected:**
no at-rest encryption in v1 (use OS-level disk encryption), no user
authentication for local CLI access, single-writer SQLite (one
process writes; thread-local readers), no protection against an
attacker who can rewrite the whole database file and recompute the
chain from genesis. All state lives in one SQLite file under the
configured root (plus grammar sidecars).

## Non-goals

- No trained embeddings or external vector stores (hashing-embedding
  lexical baseline only, in MCA-X's versioned spaces).
- No symbolic theorem prover beyond the declarative rule registry.
- No multi-model gateway or consensus.
- No federated sync, node identity, or delta protocol beyond the
  opt-in MCA-X record push.
- No at-rest encryption, key management, or user authentication in
  the core.
- No Windows service or Android packaging — CLI and library only
  (Termux/edge-box friendly; Android target documented, not bundled).

## Constraint modifications

This build follows the Concept 1 directive as a guiding design, with
hard constraints modified — under explicit operator authorization —
to optimize performance and MCA-X operation (package rename,
air-gapped-by-default with opt-in bridge, hashing embeddings,
nullable confidence, MCA-X canonical JSON, content-addressed ids,
performance pragmas, checkpointed ledger verify, three inference
adapters, MCA-X-shaped server endpoints, declared optional extras).
Each modification, its rationale, and its risk/gate are tabulated in
[`docs/DESIGN_DECISIONS.md`](docs/DESIGN_DECISIONS.md).
