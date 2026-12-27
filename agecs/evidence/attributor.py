"""Evidence attributor: deterministic claim support scoring.

Support combines exact/normalized substring match, lexical token
containment, and entity overlap. Thresholds are config constants,
never model outputs. Output status is supported / unverified /
contradicted; the support score is reported separately from
confidence (which stays null until calibrated, MCA-X semantics).
"""
from __future__ import annotations

import re
import unicodedata

from ..embeddings import content_tokens


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").casefold()
    return re.sub(r"\s+", " ", text).strip()


def attribute_claim(statement: str, evidence_texts: list,
                    claim_entities: list | None = None,
                    evidence_entities: list | None = None,
                    support_threshold: float = 0.5,
                    epistemic_status: str = "UNKNOWN") -> dict:
    if epistemic_status == "CONTRADICTED":
        return {"status": "contradicted", "support": 0.0}
    if not evidence_texts:
        return {"status": "unverified", "support": 0.0}
    stmt_norm = _normalize(statement)
    stmt_tokens = set(content_tokens(statement))
    best = 0.0
    for text in evidence_texts:
        if stmt_norm and stmt_norm in _normalize(text):
            best = max(best, 1.0)
            continue
        ev_tokens = set(content_tokens(text))
        if stmt_tokens and ev_tokens:
            containment = len(stmt_tokens & ev_tokens) / len(stmt_tokens)
            best = max(best, containment)
    if claim_entities and evidence_entities:
        overlap = len(set(claim_entities) & set(evidence_entities)) \
            / len(set(claim_entities))
        best = min(1.0, best * 0.85 + overlap * 0.15) if best else overlap * 0.15
    status = "supported" if best >= support_threshold else "unverified"
    return {"status": status, "support": round(best, 6)}
