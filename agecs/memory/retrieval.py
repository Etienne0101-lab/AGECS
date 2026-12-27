"""Hybrid retrieval: FTS5 BM25 + hashing-embedding cosine + domain
gate + epistemic weight + temporal decay + MMR diversity.

No trained embeddings and no vector store: candidate generation is
FTS5-first (LIKE fallback otherwise) with int8 cosine reranking over
the euclidean-hash-v1 space; a full cosine scan over filtered rows
runs only when lexical candidates are scarce or a domain gate is set
(hashing-embedding cosine without token overlap is collision noise,
so the lexical gate loses no real signal and keeps query cost
sublinear in corpus size). Ranking is
a deterministic total order — (score DESC, created_at ASC, id ASC) —
including after MMR selection, whose picks are presented in that
order. Contradicted/expired records are surfaced flagged, not hidden,
when include_flagged is set; by default expired/superseded/archived
records are excluded.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone

from .. import embeddings as emb
from ..db import fts5_available
from ..mcax.domains import classify_domain
from .store import row_to_record

EPISTEMIC_WEIGHT = {"VERIFIED": 1.0, "OBSERVED": 0.95, "INFERRED": 0.6,
                    "UNKNOWN": 0.4, "HYPOTHETICAL": 0.3, "CONTRADICTED": 0.15}


def _parse_ts(ts):
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def is_expired(record: dict, now_iso: str) -> bool:
    if record.get("superseded_by"):
        return True
    vu = record.get("valid_until")
    if vu and str(vu) < now_iso:
        return True
    vf = record.get("valid_from")
    if vf and str(vf) > now_iso:
        return True
    return False


def _temporal_decay(created_at: str, now_iso: str) -> float:
    created, now = _parse_ts(created_at), _parse_ts(now_iso)
    if not created or not now:
        return 1.0
    age_days = max(0.0, (now - created).total_seconds() / 86400.0)
    return 1.0 / (1.0 + age_days / 365.0)  # gentle: ~0.5 at one year


def _fts_candidates(conn, query: str, limit: int = 500) -> dict:
    """record_id -> normalized BM25 score in [0, 1] (best = 1)."""
    tokens = sorted(set(emb.content_tokens(query)))
    if not tokens or not fts5_available(conn):
        return {}
    match = " OR ".join(f'"{t}"' for t in tokens)
    try:
        rows = conn.execute(
            "SELECT id, bm25(memories_fts) AS rank FROM memories_fts"
            " WHERE memories_fts MATCH ? ORDER BY rank ASC, id ASC LIMIT ?",
            (match, limit)).fetchall()
    except Exception:
        return {}
    if not rows:
        return {}
    ranks = [r[1] for r in rows]  # bm25: more negative = better
    worst, best = max(ranks), min(ranks)
    span = (worst - best) or 1.0
    return {r[0]: 1.0 - (r[1] - best) / span for r in rows}


def _like_candidates(conn, query: str, tenant_id: str) -> dict:
    tokens = sorted(set(emb.content_tokens(query)))
    if not tokens:
        return {}
    out = {}
    for row in conn.execute(
            "SELECT id, content_text FROM memories WHERE tenant_id = ?"
            " AND archived = 0 ORDER BY created_at ASC, id ASC", (tenant_id,)):
        text_tokens = set(emb.content_tokens(row[1]))
        hits = len(set(tokens) & text_tokens)
        if hits:
            out[row[0]] = hits / len(tokens)
    return out


def search(conn, clock, query: str, tenant_id: str = "default",
           domain_id: str | None = None, top_k: int = 8,
           include_flagged: bool = False, mmr_lambda: float = 0.7) -> dict:
    """Return {domain_id, classified_domain, results: [hit, ...]}.

    Each hit is the MCA-X record plus score/lexical/cosine/expired.
    An explicit domain_id is a hard gate; a classified domain is a
    boost/penalty (domain-gated ranking, not a filter that can hide
    the only relevant record).
    """
    now_iso = clock.now_utc()
    classified, class_score = classify_domain(query)
    gate_domain = domain_id or (classified if class_score else None)
    query_vec = emb.hashing_embedding(query)
    query_tokens = set(emb.content_tokens(query))

    lexical = _fts_candidates(conn, query)
    if not lexical:
        lexical = _like_candidates(conn, query, tenant_id)

    # Cosine over embedding rows (int8, scale-invariant): restricted
    # to lexical candidates when they are plentiful, else full scan.
    sql = ("SELECT e.record_id, e.vector_int8, e.norm FROM embeddings e"
           " JOIN memories m ON m.id = e.record_id"
           " WHERE e.space_id = 'euclidean-hash-v1' AND m.tenant_id = ?"
           " AND m.archived = 0")
    args: list = [tenant_id]
    if domain_id:
        sql += " AND m.domain_id = ?"
        args.append(domain_id)
    elif len(lexical) >= max(top_k * 4, 32):
        lexical_ids = sorted(lexical)
        placeholders = ",".join("?" * len(lexical_ids))
        sql += f" AND e.record_id IN ({placeholders})"
        args.extend(lexical_ids)
    sql += " ORDER BY e.record_id ASC"
    cosine_scores = {}
    query_norm = math.sqrt(sum(v * v for v in query_vec))
    for record_id, blob, stored_norm in conn.execute(sql, args):
        # Stored norm is the float L2 norm; int8 values are ~127x the
        # float components, so cosine needs only the dot product.
        if stored_norm and query_norm:
            cosine_scores[record_id] = emb.dot_int8(blob, query_vec) / (
                127.0 * stored_norm * query_norm)
        else:
            cosine_scores[record_id] = 0.0

    candidate_ids = set(lexical) | {
        rid for rid, c in cosine_scores.items() if c > 0.05}
    if domain_id:
        candidate_ids = {rid for rid in candidate_ids
                         if rid in cosine_scores}
    rows_by_id = {}
    candidate_list = sorted(candidate_ids)
    for start in range(0, len(candidate_list), 500):
        chunk = candidate_list[start:start + 500]
        placeholders = ",".join("?" * len(chunk))
        for row in conn.execute(
                f"SELECT * FROM memories WHERE id IN ({placeholders})"
                " ORDER BY id ASC", chunk):
            rows_by_id[row["id"]] = row
    # Preliminary rank (FTS lexical + cosine) to bound tokenization work;
    # the full hybrid score is computed for the pool only.
    prelim = sorted(
        candidate_list,
        key=lambda rid: (-(0.45 * lexical.get(rid, 0.0)
                           + 0.40 * max(0.0, cosine_scores.get(rid, 0.0))),
                         rid))
    pool_ids = set(prelim[:max(top_k * 8, 64)])
    hits = []
    for record_id in candidate_list:
        if record_id not in pool_ids:
            continue
        row = rows_by_id.get(record_id)
        if row is None or row["tenant_id"] != tenant_id or row["archived"]:
            continue
        record = row_to_record(row)
        expired = is_expired(record, now_iso)
        if expired and not include_flagged:
            continue
        text_tokens = set(emb.content_tokens(record["content"]))
        overlap = (len(query_tokens & text_tokens) / len(query_tokens)
                   if query_tokens else 0.0)
        lex = max(lexical.get(record_id, 0.0), overlap)
        cos = max(0.0, cosine_scores.get(record_id, 0.0))
        domain_factor = 1.0
        if gate_domain:
            domain_factor = 1.15 if record["domain_id"] == gate_domain else 0.8
        score = (0.45 * lex + 0.40 * cos
                 + 0.15 * float(record["importance"])) \
            * EPISTEMIC_WEIGHT.get(record["epistemic_status"], 0.4) \
            * domain_factor \
            * _temporal_decay(record["created_at"], now_iso)
        if expired:
            score *= 0.25
        hits.append({**record, "score": score, "lexical": lex,
                     "cosine": cos, "expired": expired,
                     "_tokens": text_tokens})
    # Deterministic total order.
    hits.sort(key=lambda h: (-h["score"], h["created_at"], h["record_id"]))

    # MMR diversity selection over the top pool, presented in the
    # deterministic total order above.
    pool = hits[: max(top_k * 4, top_k)]
    selected: list = []
    remaining = list(pool)
    while remaining and len(selected) < top_k:
        best, best_key = None, None
        for hit in remaining:
            redundancy = 0.0
            for chosen in selected:
                union = hit["_tokens"] | chosen["_tokens"]
                if union:
                    redundancy = max(
                        redundancy,
                        len(hit["_tokens"] & chosen["_tokens"]) / len(union))
            mmr = mmr_lambda * hit["score"] - (1 - mmr_lambda) * redundancy
            key = (-mmr, hit["created_at"], hit["record_id"])
            if best_key is None or key < best_key:
                best, best_key = hit, key
        selected.append(best)
        remaining.remove(best)
    selected.sort(key=lambda h: (-h["score"], h["created_at"], h["record_id"]))
    for hit in selected:
        del hit["_tokens"]
    return {"query": query, "domain_id": gate_domain,
            "classified_domain": classified, "results": selected}
