"""Reasoning-step trace writer: one row + one ledger entry per stage."""
from __future__ import annotations

import json

from ..canonical import canonical_json
from ..db import transaction
from ..hashing import content_id
from ..ledger import append_entry


def write_step(conn, clock, trace_id: str, stage: str, sequence_no: int,
               input_refs: list, output: dict, model_id: str,
               prompt_hash: str, status: str = "ok") -> str:
    step_id = content_id("stp_", {"trace": trace_id, "stage": stage,
                                  "seq": sequence_no}, 16)
    with transaction(conn):
        conn.execute(
            "INSERT INTO reasoning_steps (id, trace_id, stage, sequence_no,"
            " input_refs_json, output_json, model_id, prompt_hash, status,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (step_id, trace_id, stage, sequence_no,
             canonical_json(input_refs), canonical_json(output), model_id,
             prompt_hash, status, clock.now_utc()))
        append_entry(conn, "reasoning.stage",
                     {"trace_id": trace_id, "stage": stage,
                      "sequence_no": sequence_no, "status": status,
                      "model_id": model_id}, clock)
    return step_id


def get_trace(conn, trace_id: str) -> dict:
    steps = []
    for row in conn.execute(
            "SELECT stage, sequence_no, input_refs_json, output_json,"
            " model_id, prompt_hash, status, created_at FROM reasoning_steps"
            " WHERE trace_id = ? ORDER BY sequence_no ASC", (trace_id,)):
        steps.append({"stage": row[0], "sequence_no": row[1],
                      "input_refs": json.loads(row[2]),
                      "output": json.loads(row[3]), "model_id": row[4],
                      "prompt_hash": row[5], "status": row[6],
                      "created_at": row[7]})
    return {"trace_id": trace_id, "steps": steps}
