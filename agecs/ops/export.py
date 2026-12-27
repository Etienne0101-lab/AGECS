"""Canonical NDJSON export/import in MCA-X record format."""
from __future__ import annotations

from pathlib import Path

from ..mcax.records import export_ndjson, import_ndjson


def export_to_file(store, out_path) -> int:
    text = export_ndjson(store)
    Path(out_path).write_text(text, encoding="utf-8")
    return len([line for line in text.splitlines() if line.strip()])


def import_from_file(store, in_path) -> int:
    text = Path(in_path).read_text(encoding="utf-8")
    return len(import_ndjson(store, text))
