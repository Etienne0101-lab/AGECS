# MCA-X integration

AGECS is the edge tier of the MCA-X family: same record shape, same
domains, same epistemic policy, same envelope, same embedding spaces
— so a record created offline on an edge box lands on the MCA-X
backend unchanged, and an MCA-X export imports into AGECS losslessly.

## Alignment map

| Concern | MCA-X (v0.16.0) | AGECS |
|---|---|---|
| Package / console | `mca_x` / `mca-x` | `agecs` / `agecs` (+ `mca-edge` alias) |
| Runtime | Python 3.11+ stdlib + SQLite, optional extras | identical posture |
| Domains | 14 seeded domains | same ids, names, keywords, record types (`agecs/mcax/domains.py`) |
| Epistemic statuses | OBSERVED, INFERRED, HYPOTHETICAL, CONTRADICTED, UNKNOWN, VERIFIED | identical; assertable = VERIFIED/OBSERVED + source, INFERRED qualified, rest flagged, abstain when nothing assertable |
| Model output | stored INFERRED only, never auto-VERIFIED | identical (COMMIT stage) |
| Confidence | null until calibrated | identical (nullable everywhere) |
| Dimensions / layers | semantic, temporal, relational, causal, epistemic, abstraction; layers 0–5 | identical |
| MetadataEnvelope | v1.0, `metadata_hash = sha256(canonical_json(envelope − hash))` | field-for-field; canonical JSON byte-compatible |
| Embedding spaces | `euclidean-hash-v1`, `poincare-hash-v1` (dim 64, hashing-tf) | same spaces and algorithm; stored int8-quantized, synced dequantized with envelope verbatim |
| Sync | `POST /api/v1/memory/records`, `X-API-Key`, env `MCA_X_BACKEND_URL` / `MCA_X_API_KEY` | bridge mirrors it; offline = queued/retained, idempotent via content-addressed `record_id` |
| Inference | OpenAI-compatible via env (`LLAMACPP_BASE_URL`, `MCA_X_LLM_*`, `NVIDIA_*`, `MINIMAX_*`); no Gemma; extractive fallback labelled | same env names, same registry policy, same fallback label |
| Auth config | `MCA_X_API_KEYS="key:role:tenant"`, roles reader/writer/admin, `MCA_X_DEV_MODE=1`, 127.0.0.1:8765 | identical parsing, fail-closed for writes |
| Android edge | Galaxy S24 FE, Exynos 2400e, ARM64, 8 GB; llama.cpp KleidiAI local server | same target; runtime-detect via `agecs capabilities`; no model bundled |

## Sync flow

1. Every record create/update enqueues the record in `sync_queue`
   (same transaction as the ledger entry).
2. `agecs sync --root ./data` with `MCA_X_BACKEND_URL` set pushes each
   queued record: MCA-X sync fields + `embeddings[]` (space, vector,
   `metadata_envelope`, `metadata_hash` verbatim). Success marks the
   row `acked` and appends `sync.push` + `sync.ack` ledger entries.
3. Without a backend configured, sync reports the offline queue and
   touches no socket. Failures retain the queue with attempt counts
   and last error; nothing is lost.
4. `agecs export` / `agecs import-mcax` move the same records as
   canonical NDJSON for sneakernet/USB transfer; round-trip is
   byte-stable.

## What AGECS deliberately does not do

No Postgres/pgvector profile, no tensor memory, no trained embedding
model, no multi-model consensus, no federated sync beyond the opt-in
record push above. Those stay on the MCA-X backend; the edge node is
a lightweight, auditable intelligence client: capture, recall,
validate, sync.
