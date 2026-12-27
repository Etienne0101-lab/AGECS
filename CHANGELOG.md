# Changelog

## 1.0.0 — 2026-12-26

Initial release. Concept 1 (local-first air-gapped edge cognitive
substrate, originally "mca-edge") built as **AGECS**, with the
original hard constraints modified to optimize performance and
operation with the MCA-X platform (v0.16.0). Every modification is
documented with rationale and risk/gate in `docs/DESIGN_DECISIONS.md`.

Highlights:

- Zero-dependency Python 3.11+ stdlib + SQLite core; air-gapped by
  default, opt-in MCA-X bridge and OpenAI-compatible inference only
  when explicitly configured.
- MCA-X alignment: 14 seeded domains, epistemic statuses with guarded
  assertion (VERIFIED/OBSERVED + source asserted, INFERRED qualified,
  rest flagged, abstain when nothing assertable), MetadataEnvelope
  v1.0 with byte-compatible canonical JSON and `metadata_hash`,
  euclidean-hash-v1 / poincare-hash-v1 hashing embeddings stored
  int8-quantized, MCA-X record export/import with byte-stable
  round-trip, edge sync payload to `POST /api/v1/memory/records`.
- Append-only hash-chained provenance ledger with trigger-enforced
  immutability and checkpointed incremental verification.
- Deterministic five-stage orchestration
  (RETRIEVE → HYPOTHESIZE → VERIFY → SYNTHESIZE → COMMIT) with
  schema-constrained generation, one repair, then abstention;
  deterministic extractive stub (`local/extractive-fallback`, honestly
  labelled not-an-LLM), optional llama.cpp subprocess (GBNF) and
  OpenAI-compatible adapters; Gemma hard-excluded.
- Hybrid retrieval: FTS5 BM25 (LIKE fallback) + int8 cosine + domain
  gate + epistemic weight + temporal decay + MMR, deterministic total
  order.
- Localhost-only read-only inspection server with MCA-X-shaped read
  endpoints; writes only with `--allow-writes` + fail-closed API keys.
