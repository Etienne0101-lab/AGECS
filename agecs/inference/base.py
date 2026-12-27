"""Model-independent inference adapter interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..hashing import sha256_hex


class InferenceUnavailable(Exception):
    """Typed failure: backend absent/unreachable. Orchestrator falls
    back to the deterministic stub and labels the fallback honestly."""


@dataclass(frozen=True, slots=True)
class GenerationRequest:
    prompt: str
    schema_name: str | None = None  # must match a file in agecs/schemas/
    max_tokens: int = 512
    seed: int = 0
    temperature: float = 0.0

    @property
    def prompt_hash(self) -> str:
        return sha256_hex(self.prompt)


@dataclass(frozen=True, slots=True)
class GenerationResult:
    text: str
    parsed: dict | None
    model_id: str
    prompt_hash: str
    status: str = "ok"  # ok | repaired | abstained
    is_llm: bool = False


class InferenceAdapter(ABC):
    is_llm: bool = False

    @abstractmethod
    def generate(self, req: GenerationRequest) -> GenerationResult:
        ...

    @abstractmethod
    def model_id(self) -> str:
        ...
