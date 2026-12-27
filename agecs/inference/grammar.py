"""JSON Schema -> GBNF grammar emitter for llama.cpp constrained decoding.

Supports the validator subset: type, required, properties, enum,
const, items, oneOf, anyOf, local $ref. Output is deterministic
(properties in schema order, rules numbered in first-use order).
Grammar files are content-addressed under <root>/grammars/.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..hashing import sha256_hex
from ..validator import load_schema

_PRIMITIVES = {
    "string": r'string ::= "\"" ([^"\\] | "\\" ["\\/bfnrt] | "\\u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F])* "\""',
    "number": r'number ::= "-"? ("0" | [1-9] [0-9]*) ("." [0-9]+)? ([eE] [-+]? [0-9]+)?',
    "integer": r'integer ::= "-"? ("0" | [1-9] [0-9]*)',
    "boolean": r'boolean ::= "true" | "false"',
    "null": r'null ::= "null"',
    "ws": r'ws ::= [ \t\n]*',
}


def _literal(value) -> str:
    return json.dumps(json.dumps(value))


class _Emitter:
    def __init__(self, root_schema: dict):
        self.root = root_schema
        self.rules: list = []
        self.counter = 0
        self.used_primitives: set = set()

    def _new_rule(self, body: str) -> str:
        self.counter += 1
        name = f"r{self.counter}"
        self.rules.append(f"{name} ::= {body}")
        return name

    def emit(self, schema: dict) -> str:
        if "$ref" in schema:
            node = self.root
            for part in schema["$ref"][2:].split("/"):
                node = node[part]
            return self.emit(node)
        if "const" in schema:
            return _literal(schema["const"])
        if "enum" in schema:
            return "(" + " | ".join(_literal(v) for v in schema["enum"]) + ")"
        for key in ("oneOf", "anyOf"):
            if key in schema:
                return "(" + " | ".join(self.emit(s) for s in schema[key]) + ")"
        type_spec = schema.get("type", "string")
        types = type_spec if isinstance(type_spec, list) else [type_spec]
        if len(types) > 1:
            parts = []
            for t in types:
                sub = dict(schema)
                sub["type"] = t
                parts.append(self.emit(sub))
            return "(" + " | ".join(parts) + ")"
        chosen = types[0]
        if chosen in _PRIMITIVES and chosen != "ws":
            self.used_primitives.add(chosen)
            return chosen
        if chosen == "array":
            self.used_primitives.add("ws")
            item = self.emit(schema.get("items", {"type": "string"}))
            return self._new_rule(
                f'"[" ws ({item} (ws "," ws {item})*)? ws "]"')
        if chosen == "object":
            self.used_primitives.add("ws")
            props = schema.get("properties", {})
            required = set(schema.get("required", []))
            parts = []
            for name, sub in props.items():
                value = self.emit(sub)
                member = f'{_literal(name)} ws ":" ws {value}'
                parts.append((name in required, member))
            if not parts:
                return self._new_rule('"{" ws "}"')
            body = '"{" ws '
            first = True
            for is_required, member in parts:
                if first:
                    body += member if is_required else f"({member})?"
                    first = False
                else:
                    joined = f'ws "," ws {member}'
                    body += f" {joined}" if is_required else f" ({joined})?"
            body += ' ws "}"'
            return self._new_rule(body)
        self.used_primitives.add("string")
        return "string"


def schema_to_gbnf(schema: dict) -> str:
    emitter = _Emitter(schema)
    root_ref = emitter.emit(schema)
    lines = [f"root ::= {root_ref}"]
    lines.extend(emitter.rules)
    for name in sorted(emitter.used_primitives):
        lines.append(_PRIMITIVES[name])
    return "\n".join(lines) + "\n"


def write_grammar(root, schema_name: str) -> Path:
    """Write content-addressed grammar file; return its path."""
    schema = load_schema(schema_name)
    gbnf = schema_to_gbnf(schema)
    digest = sha256_hex(gbnf)[:12]
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", schema_name)
    directory = Path(root) / "grammars"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{safe}.{digest}.gbnf"
    if not path.exists():
        path.write_text(gbnf, encoding="utf-8")
    return path
