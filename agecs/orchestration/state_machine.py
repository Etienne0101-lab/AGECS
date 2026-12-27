"""Deterministic orchestration state machine.

Explicit stage enum + transition table; any stage failure aborts the
trace with a typed error and a reasoning.commit ledger entry with
status error. The ledger chain is verified (checkpointed) at the end
of every run.
"""
from __future__ import annotations

from enum import Enum

from ..hashing import content_id
from ..inference.deterministic_stub import DeterministicStubAdapter
from ..inference.llama_cpp_adapter import LlamaCppAdapter
from ..inference.openai_compat_adapter import OpenAICompatAdapter
from ..inference.registry import check_model_allowed
from ..ledger import append_entry, head, verify_incremental
from ..memory.episodes import append_episode
from ..memory.store import MemoryStore
from ..symbolic.contracts import TRANSITIONS, OrchestrationContext
from .stages import STAGE_FUNCS, StageEnv
from .trace import write_step


class Stage(Enum):
    RETRIEVE = "retrieve"
    HYPOTHESIZE = "hypothesize"
    VERIFY = "verify"
    SYNTHESIZE = "synthesize"
    COMMIT = "commit"


STAGE_ORDER = (Stage.RETRIEVE, Stage.HYPOTHESIZE, Stage.VERIFY,
               Stage.SYNTHESIZE, Stage.COMMIT)


class OrchestrationError(Exception):
    pass


def select_adapter(config, requested_model: str | None = None):
    """Fallback chain: configured LLM -> llama.cpp subprocess -> stub.

    Network adapters are constructed only when explicitly configured;
    the default is the deterministic extractive stub (air-gapped).
    """
    if requested_model:
        check_model_allowed(requested_model)
    if config.llm_model:
        check_model_allowed(config.llm_model)
    if config.llm_base_url:
        return OpenAICompatAdapter(
            config.llm_base_url, config.llm_api_key,
            model=requested_model or config.llm_model or "local/llama.cpp")
    if config.llamacpp_bin and config.llamacpp_gguf:
        return LlamaCppAdapter(config.llamacpp_bin, config.llamacpp_gguf,
                               config.root)
    return DeterministicStubAdapter()


def run_query(conn, clock, config, question: str,
              domain_id: str | None = None, adapter=None,
              top_k: int | None = None, write_trace: bool = True,
              requested_model: str | None = None) -> dict:
    """Run the five stages; return the answer.schema.json object plus
    inference_fallback / committed_record_id metadata."""
    if not question or not question.strip():
        raise OrchestrationError("question: non-empty string required")
    adapter = adapter or select_adapter(config, requested_model)
    _, head_hash = head(conn)
    trace_id = content_id("trace_", {"question": question,
                                     "domain_id": domain_id,
                                     "ledger_head": head_hash,
                                     "at": clock.now_utc()}, 16)
    ctx = OrchestrationContext(question=question, trace_id=trace_id,
                               domain_id=domain_id,
                               model_id=adapter.model_id(),
                               is_llm=adapter.is_llm)
    env = StageEnv(conn=conn, clock=clock, config=config,
                   store=MemoryStore(conn, clock, config.tenant_id),
                   adapter=adapter, write_trace=write_trace,
                   top_k=top_k or config.top_k)
    if write_trace:
        append_episode(conn, clock, trace_id, "query",
                       {"question": question, "domain_id": domain_id})
    previous = None
    for seq, (stage, func) in enumerate(zip(STAGE_ORDER, STAGE_FUNCS), 1):
        if previous is not None and stage.value not in TRANSITIONS[previous]:
            raise OrchestrationError(
                f"illegal transition {previous} -> {stage.value}")
        try:
            ctx = func(env, ctx)
        except Exception as e:
            if write_trace:
                try:
                    write_step(conn, clock, trace_id, stage.value, seq, [],
                               {"error": f"{type(e).__name__}: {e}"},
                               ctx.model_id, ctx.prompt_hash, status="error")
                    append_entry(conn, "reasoning.commit",
                                 {"trace_id": trace_id, "status": "error",
                                  "stage": stage.value,
                                  "error": f"{type(e).__name__}: {e}"}, clock)
                except Exception:
                    pass  # original error is the one that matters
            raise OrchestrationError(
                f"stage {stage.value} failed: {e}") from e
        previous = stage.value
    if write_trace:
        ok, bad = verify_incremental(conn)
        if not ok:
            raise OrchestrationError(
                f"ledger verification failed after run at seq {bad}")
    answer = dict(ctx.answer)
    answer["inference_fallback"] = ctx.inference_fallback
    answer["committed_record_id"] = ctx.committed_record_id
    return answer
