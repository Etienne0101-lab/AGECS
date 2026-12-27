"""Stdlib-only JSON-Schema subset validator.

Supports: type (including ["number", "null"]), required, properties,
enum, const, minimum, maximum, minLength, maxLength, pattern, items,
additionalProperties, oneOf, anyOf, and local $ref ("#/...") only.
Non-local $ref pointers are rejected. Returns structured errors:
[{"path": "$.field", "message": "..."}].
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SCHEMAS_DIR = Path(__file__).parent / "schemas"


class ValidationError(Exception):
    def __init__(self, message: str, errors: list | None = None):
        super().__init__(message)
        self.errors = errors or []


def load_schema(name: str) -> dict:
    """Load a bundled schema by name, e.g. 'answer' or 'answer.schema.json'."""
    fname = name if name.endswith(".json") else f"{name}.schema.json"
    path = SCHEMAS_DIR / fname
    if not path.is_file():
        raise ValidationError(f"unknown schema '{name}'")
    return json.loads(path.read_text(encoding="utf-8"))


def _type_ok(instance, type_name: str) -> bool:
    if type_name == "null":
        return instance is None
    if type_name == "boolean":
        return isinstance(instance, bool)
    if type_name == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if type_name == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if type_name == "string":
        return isinstance(instance, str)
    if type_name == "array":
        return isinstance(instance, list)
    if type_name == "object":
        return isinstance(instance, dict)
    return False


def _resolve_ref(ref: str, root: dict):
    if not ref.startswith("#/"):
        raise ValidationError(f"non-local $ref rejected: {ref!r}")
    node = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise ValidationError(f"unresolvable $ref: {ref!r}")
        node = node[part]
    return node


def _check_schema_refs(schema, root) -> None:
    if isinstance(schema, dict):
        ref = schema.get("$ref")
        if ref is not None:
            _resolve_ref(ref, root)
        for v in schema.values():
            _check_schema_refs(v, root)
    elif isinstance(schema, list):
        for v in schema:
            _check_schema_refs(v, root)


def validate(instance, schema: dict, _root: dict | None = None, _path: str = "$") -> list:
    """Return a list of structured errors; empty list means valid."""
    root = schema if _root is None else _root
    if _path == "$":
        _check_schema_refs(schema, root)
    errors: list = []
    if not isinstance(schema, dict):
        return [{"path": _path, "message": "schema is not an object"}]

    if "$ref" in schema:
        return validate(instance, _resolve_ref(schema["$ref"], root), root, _path)

    if "const" in schema and instance != schema["const"]:
        errors.append({"path": _path, "message": f"must equal {schema['const']!r}"})
    if "enum" in schema and instance not in schema["enum"]:
        errors.append({"path": _path, "message": f"must be one of {schema['enum']!r}"})

    for key in ("oneOf", "anyOf"):
        if key in schema:
            results = [validate(instance, sub, root, _path) for sub in schema[key]]
            passing = sum(1 for r in results if not r)
            if key == "oneOf" and passing != 1:
                errors.append({"path": _path,
                               "message": f"must match exactly one oneOf schema (matched {passing})"})
            if key == "anyOf" and passing == 0:
                errors.append({"path": _path, "message": "must match at least one anyOf schema"})

    type_spec = schema.get("type")
    if type_spec is not None:
        types = type_spec if isinstance(type_spec, list) else [type_spec]
        if not any(_type_ok(instance, t) for t in types):
            errors.append({"path": _path, "message": f"expected type {type_spec!r}"})
            return errors  # further checks would be noise

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append({"path": _path, "message": f"must be >= {schema['minimum']}"})
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append({"path": _path, "message": f"must be <= {schema['maximum']}"})

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append({"path": _path, "message": f"length must be >= {schema['minLength']}"})
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append({"path": _path, "message": f"length must be <= {schema['maxLength']}"})
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append({"path": _path, "message": f"must match pattern {schema['pattern']!r}"})

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append({"path": _path, "message": f"must have >= {schema['minItems']} items"})
        if "items" in schema:
            for i, item in enumerate(instance):
                errors.extend(validate(item, schema["items"], root, f"{_path}[{i}]"))

    if isinstance(instance, dict):
        for req in schema.get("required", []):
            if req not in instance:
                errors.append({"path": f"{_path}.{req}", "message": "required property missing"})
        props = schema.get("properties", {})
        for key in sorted(instance):
            if key in props:
                errors.extend(validate(instance[key], props[key], root, f"{_path}.{key}"))
            elif schema.get("additionalProperties") is False:
                errors.append({"path": f"{_path}.{key}", "message": "additional property not allowed"})
            elif isinstance(schema.get("additionalProperties"), dict):
                errors.extend(validate(instance[key], schema["additionalProperties"],
                                       root, f"{_path}.{key}"))
    return errors


def is_valid(instance, schema: dict) -> bool:
    return not validate(instance, schema)
