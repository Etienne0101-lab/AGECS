"""Declarative invariant registry (no theorem prover — by design).

Each rule takes the orchestration context dict and returns violations.
Fatal violations force abstention in VERIFY; repairable ones are fixed
by the stage before rules re-run.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..inference.registry import is_banned_model
from ..mcax.domains import ASSERTABLE
from ..mcax.envelope import verify_envelope


@dataclass(frozen=True, slots=True)
class Violation:
    rule: str
    message: str
    fatal: bool = False


def _confidence_in_range_or_null(ctx):
    out = []
    for claim in ctx.get("claims", []):
        conf = claim.get("confidence")
        if conf is not None and not (0.0 <= conf <= 1.0):
            out.append(Violation("confidence_in_range_or_null",
                                 f"claim confidence {conf} out of [0,1]"))
    conf = (ctx.get("answer") or {}).get("confidence")
    if conf is not None and not (0.0 <= conf <= 1.0):
        out.append(Violation("confidence_in_range_or_null",
                             f"answer confidence {conf} out of [0,1]"))
    return out


def _entity_refs_resolve(ctx):
    known = ctx.get("known_entity_ids")
    if known is None:
        return []
    out = []
    for hit in ctx.get("retrieved", []):
        for eid in hit.get("entity_ids", []):
            if eid not in known:
                out.append(Violation("entity_refs_resolve",
                                     f"{hit['record_id']} references unknown "
                                     f"entity {eid}"))
    return out


def _evidence_refs_exist(ctx):
    known = ctx.get("known_evidence_ids")
    if known is None:
        return []
    out = []
    for hit in ctx.get("retrieved", []):
        for evid in hit.get("evidence_refs", []):
            if evid not in known:
                out.append(Violation("evidence_refs_exist",
                                     f"{hit['record_id']} references unknown "
                                     f"evidence {evid}", fatal=True))
    return out


def _no_supported_without_evidence(ctx):
    return [Violation("no_supported_without_evidence",
                      f"supported claim lacks evidence: "
                      f"{claim['statement'][:60]!r}")
            for claim in ctx.get("claims", [])
            if claim.get("status") == "supported"
            and not claim.get("evidence_refs")]


def _epistemic_assertable_gate(ctx):
    out = []
    for claim in ctx.get("claims", []):
        if claim.get("asserted") and claim.get("epistemic_status") not in ASSERTABLE:
            out.append(Violation(
                "epistemic_assertable_gate",
                f"asserted claim with epistemic_status "
                f"{claim.get('epistemic_status')} (only VERIFIED/OBSERVED "
                f"with source may be asserted)", fatal=True))
        if claim.get("asserted") and not claim.get("source_id"):
            out.append(Violation(
                "epistemic_assertable_gate",
                "asserted claim without source provenance", fatal=True))
    return out


def _envelope_integrity(ctx):
    out = []
    for env in ctx.get("envelopes", []):
        errors = verify_envelope(env)
        if errors:
            out.append(Violation("envelope_integrity",
                                 f"envelope for {env.get('record_id')}: "
                                 + "; ".join(errors), fatal=True))
    return out


def _no_gemma_model(ctx):
    model_id = ctx.get("model_id", "")
    if is_banned_model(model_id):
        return [Violation("no_gemma_model",
                          f"model '{model_id}' excluded by policy",
                          fatal=True)]
    return []


RULES = {
    "confidence_in_range_or_null": _confidence_in_range_or_null,
    "entity_refs_resolve": _entity_refs_resolve,
    "evidence_refs_exist": _evidence_refs_exist,
    "no_supported_without_evidence": _no_supported_without_evidence,
    "epistemic_assertable_gate": _epistemic_assertable_gate,
    "envelope_integrity": _envelope_integrity,
    "no_gemma_model": _no_gemma_model,
}


def run_rules(ctx: dict) -> list:
    violations = []
    for name in sorted(RULES):
        violations.extend(RULES[name](ctx))
    return violations
