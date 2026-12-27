# Acceptance checklist

Verified locally on 2026-12-26 (Python 3.12.3, SQLite 3.45.1) against
the directive's Definition of Done, as modified per
`docs/DESIGN_DECISIONS.md`. Outputs below are actual command output
from the build run, not illustrations.

- [x] **Test suite passes offline, zero skips**
  `python3 -m unittest discover -s tests -v`
  → `Ran 44 tests in 2.989s` / `OK` (no skips, no network).
- [x] **Init on a clean tree with only Python 3.11+**
  `python3 -m agecs init --root ./data --deterministic`
  → `initialized .../agecs.db (domains=14, air-gapped default)`
- [x] **Ingest → query returns schema-valid answer JSON**
  `ingest-text --text "The pendulum period depends on length and
  gravitational acceleration." --source-id field-note-1`, then
  `query --question "What does the pendulum period depend on?" --json`:
  ```json
  {"abstained":false,"answer":"The pendulum period depends on length and gravitational acceleration.","citations":[{"epistemic_status":"OBSERVED","evidence_id":"evd_163a29a1d26d8a4e","quote":"The pendulum period depends on length and gravitational acceleration.","record_id":"rec_afe73a1702653b12ef2e3eaf","source_id":"field-note-1"}],"claims":[{"confidence":null,"epistemic_status":"OBSERVED","evidence_refs":["evd_163a29a1d26d8a4e"],"record_id":"rec_afe73a1702653b12ef2e3eaf","statement":"The pendulum period depends on length and gravitational acceleration.","status":"supported","support":1.0}],"confidence":null,"domain_id":"physics","is_llm":false,"model_id":"local/extractive-fallback","trace_id":"trace_fd4648b7e981c7e9"}
  ```
- [x] **Ledger verification exits 0**
  `verify-ledger --deterministic --full` →
  `{"checkpoint_seq":15,"first_bad_seq":null,"head_hash":"feea2a5de91bcebc1bbf736659bd2a68ad57f8ac10959fc1260359e47140544f","head_seq":15,"mode":"full","ok":true}`,
  exit code 0.
- [x] **Determinism proof** — the init → ingest → query sequence run
  twice against two fresh databases with `--deterministic` produced
  identical answers, identical `trace_id`
  (`trace_fd4648b7e981c7e9`), and identical ledger head hash
  (`feea2a5d…40544f`, seq 15) both times. `test_determinism.py`
  asserts full entry-hash sequence equality.
- [x] **Air-gap and stdlib-only gates pass** — `test_airgap.py`
  (socket monkeypatch over init → ingest → query → verify → offline
  sync) and `test_stdlib_only.py` (AST scan of `agecs/**/*.py`) are
  part of the 44-test suite above.
- [x] **No non-stdlib imports under `agecs/`** — enforced by the AST
  scan test; optional extras are declared and probed, never imported.
- [x] **README satisfies the required structure** — purpose/air-gap,
  zero-dependency, quickstart, determinism contract, ASCII diagram
  (five stages + ledger + bridge), MCA-X integration, llama.cpp
  plug-in, offline tests, security posture, non-goals,
  constraint-modification summary.
- [x] **Offline checks script exits 0**
  `sh scripts/run_offline_checks.sh` → test suite OK, CLI e2e OK,
  offline sync reports `{"queued":2,"status":"offline (no backend
  configured); records retained locally","synced":0}`,
  final line `offline checks: OK`.
- [x] **MCA-X compatibility** — envelope build/verify +
  `metadata_hash` recomputation + tamper detection, export → import →
  export byte-stability, 14-domain seeding, Gemma exclusion, and
  bridge payload shape (fake transport, embeddings envelope verbatim)
  are covered by `test_mcax_compat.py`, `test_memory.py`,
  `test_inference_stub.py`, and `test_bridge_offline.py`.

## Measured benchmark (machine-local, synthetic corpus, not a guarantee)

`python3 -m agecs benchmark --records 1000 --queries 50`:

```json
{
  "ingest_records_per_second": 989.9,
  "ingest_seconds": 1.0102,
  "ledger_entries": 1004,
  "ledger_ok": true,
  "ledger_verify_entries_per_second": 47741.3,
  "ledger_verify_seconds": 0.021,
  "queries": 50,
  "query_p50_ms": 11.672,
  "query_p95_ms": 12.006,
  "records": 1000
}
```

## Not verified / honest limits

- No live MCA-X backend was contacted (bridge tested with an injected
  fake transport and offline queue only); no llama.cpp binary/GGUF or
  OpenAI-compatible endpoint was exercised live — adapters are tested
  for policy, fallback, and payload shape, not against a real model.
- Hashing embeddings are a lexical baseline, not a trained semantic
  model. Confidence remains null (uncalibrated) by design.
- Android/Termux execution was not run on a device; capabilities are
  runtime-detected and the target is documented, not claimed.
- Pushed to github.com/Etienne0101-lab/AGECS main (79 files, head
  50ba34ad; per-file Contents API — bulk tree API and workflow-file
  writes return 403 for the GitHub App integration, so CI ships as
  ci/agecs-ci.yml to copy into .github/workflows/, the MCA-X pattern).
  Tokenizer verified against MCA-X mca_x/util.py
  ([a-z0-9][a-z0-9_\-\.]*), so hashing vectors match MCA-X for the
  same text.
