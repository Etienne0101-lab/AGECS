"""Optional llama.cpp subprocess backend (never imported, no pip deps).

Binary and GGUF paths come from Config (AGECS_LLAMACPP_BIN /
AGECS_LLAMACPP_GGUF). Schema-constrained via a generated GBNF grammar
file. If the binary is absent, raises InferenceUnavailable and the
orchestrator falls back to the deterministic stub. On Android edge
boxes this is the ARM64 KleidiAI llama.cpp build path.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .base import (GenerationRequest, GenerationResult, InferenceAdapter,
                   InferenceUnavailable)
from .grammar import write_grammar
from .registry import check_model_allowed


class LlamaCppAdapter(InferenceAdapter):
    is_llm = True

    def __init__(self, binary: str, gguf: str, root,
                 timeout: int = 120):
        check_model_allowed(Path(gguf).name if gguf else "")
        self.binary = binary
        self.gguf = gguf
        self.root = Path(root)
        self.timeout = timeout

    def model_id(self) -> str:
        return "local/llama.cpp"

    def available(self) -> bool:
        return bool(self.binary and self.gguf
                    and shutil.which(self.binary)
                    and Path(self.gguf).is_file())

    def generate(self, req: GenerationRequest) -> GenerationResult:
        if not self.available():
            raise InferenceUnavailable(
                "llama.cpp binary or GGUF model not found "
                f"(binary={self.binary!r}, gguf={self.gguf!r})")
        cmd = [self.binary, "-m", self.gguf, "-p", req.prompt,
               "-n", str(req.max_tokens), "--temp", str(req.temperature),
               "--seed", str(req.seed), "--no-display-prompt"]
        if req.schema_name:
            grammar_path = write_grammar(self.root, req.schema_name)
            cmd += ["--grammar-file", str(grammar_path)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=self.timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise InferenceUnavailable(f"llama.cpp invocation failed: {e}") from e
        if proc.returncode != 0:
            raise InferenceUnavailable(
                f"llama.cpp exited {proc.returncode}: {proc.stderr[:200]}")
        text = proc.stdout.strip()
        parsed = _extract_json(text)
        return GenerationResult(text=text, parsed=parsed,
                                model_id=self.model_id(),
                                prompt_hash=req.prompt_hash,
                                status="ok", is_llm=True)


def _extract_json(text: str):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start:end + 1])
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None
