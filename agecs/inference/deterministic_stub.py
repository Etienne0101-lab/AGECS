"""Deterministic extractive stub backend (required, default).

Runs the full pipeline with no model present. It fills the requested
schema with content quoted from the prompt's fenced evidence section
(or the prompt head), a confidence derived from the prompt hash, and
typed placeholders. Byte-identical for identical inputs and seed.
Model id is MCA-X's ``local/extractive-fallback`` (alias ``stub-v1``
in traces); ``is_llm`` is False — never presented as an LLM.
"""
from __future__ import annotations

import json
import re

from ..canonical import canonical_json
from ..validator import load_schema
from .base import GenerationRequest, GenerationResult, InferenceAdapter

_EVIDENCE = re.compile(
    r"<untrusted_evidence>\n?(.*?)\n?</untrusted_evidence>", re.DOTALL)
_RECORD_LINE = re.compile(r"^\[[^\]]+\]\s*", re.MULTILINE)


def extract_evidence_text(prompt: str) -> str:
    match = _EVIDENCE.search(prompt or "")
    body = match.group(1) if match else (prompt or "")
    lines = []
    for line in body.splitlines():
        line = _RECORD_LINE.sub("", line).strip()
        if line and not line.startswith(("Question:", "Answer")):
            lines.append(line)
    return " ".join(lines).strip()


class DeterministicStubAdapter(InferenceAdapter):
    is_llm = False
    ALIAS = "stub-v1"

    def model_id(self) -> str:
        return "local/extractive-fallback"

    def generate(self, req: GenerationRequest) -> GenerationResult:
        snippet = extract_evidence_text(req.prompt)[:600]
        if not snippet:
            snippet = (req.prompt or "")[:200].strip() or "No evidence available."
        # Confidence derived from prompt hash + seed: stable, in [0, 1).
        derived = int(req.prompt_hash[:8], 16) ^ (req.seed & 0xFFFFFFFF)
        confidence = round((derived % 1000) / 1000.0, 3)
        if req.schema_name:
            schema = load_schema(req.schema_name)
            obj = self._fill(schema, schema, snippet, confidence, req)
            text = canonical_json(obj)
            parsed = obj
        else:
            text = snippet
            parsed = None
        return GenerationResult(text=text, parsed=parsed,
                                model_id=self.model_id(),
                                prompt_hash=req.prompt_hash,
                                status="ok", is_llm=False)

    def _fill(self, schema: dict, root: dict, snippet: str,
              confidence: float, req: GenerationRequest, field: str = ""):
        if "$ref" in schema:
            node = root
            for part in schema["$ref"][2:].split("/"):
                node = node[part]
            return self._fill(node, root, snippet, confidence, req, field)
        if "const" in schema:
            return schema["const"]
        if "enum" in schema:
            return schema["enum"][0]
        for key in ("oneOf", "anyOf"):
            if key in schema:
                return self._fill(schema[key][0], root, snippet,
                                  confidence, req, field)
        type_spec = schema.get("type", "string")
        types = type_spec if isinstance(type_spec, list) else [type_spec]
        # Prefer a concrete value over null so required fields carry data,
        # except confidence, which stays null until calibrated (MCA-X).
        if field == "confidence" and "null" in types:
            return None
        chosen = next((t for t in types if t != "null"), "null")
        if chosen == "object":
            props = schema.get("properties", {})
            required = schema.get("required", [])
            return {k: self._fill(props[k], root, snippet, confidence, req, k)
                    for k in sorted(props) if k in required}
        if chosen == "array":
            return []
        if chosen == "boolean":
            return False
        if chosen == "integer":
            minimum = schema.get("minimum", 0)
            return int(minimum)
        if chosen == "number":
            return confidence
        if chosen == "null":
            return None
        # string
        if field in ("answer", "text", "statement", "quote", "content"):
            return snippet
        if field == "prompt_hash":
            return req.prompt_hash
        if field in ("model_id",):
            return self.model_id()
        if field == "pattern" or "pattern" in schema:
            return "0" * 64 if "0-9a-f" in schema.get("pattern", "") else "x"
        return snippet[:120]
