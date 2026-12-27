"""Type contracts for stage payloads."""
from __future__ import annotations

from dataclasses import dataclass, field

STAGES = ("retrieve", "hypothesize", "verify", "synthesize", "commit")

# Legal transitions: linear pipeline, any stage may abort to error.
TRANSITIONS = {
    "retrieve": ("hypothesize",),
    "hypothesize": ("verify",),
    "verify": ("synthesize",),
    "synthesize": ("commit",),
    "commit": (),
}


@dataclass(slots=True)
class OrchestrationContext:
    question: str
    trace_id: str
    domain_id: str | None = None
    retrieved: list = field(default_factory=list)
    hypothesis: dict | None = None
    hypothesis_status: str = "ok"
    claims: list = field(default_factory=list)
    violations: list = field(default_factory=list)
    answer: dict | None = None
    model_id: str = "local/extractive-fallback"
    is_llm: bool = False
    inference_fallback: bool = False
    prompt: str = ""
    prompt_hash: str = ""
    committed_record_id: str | None = None
    envelopes: list = field(default_factory=list)

    def as_rule_ctx(self, known_entity_ids=None, known_evidence_ids=None) -> dict:
        return {"claims": self.claims, "retrieved": self.retrieved,
                "answer": self.answer, "model_id": self.model_id,
                "envelopes": self.envelopes,
                "known_entity_ids": known_entity_ids,
                "known_evidence_ids": known_evidence_ids}
