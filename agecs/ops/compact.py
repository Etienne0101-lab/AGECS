"""Ledger-preserving compaction.

Archives low-importance memories beyond the most recent N and prunes
reasoning steps of traces beyond the most recent N traces. The
provenance ledger is never touched; a compaction entry records what
was done. Archived records remain exportable and syncable.
"""
from __future__ import annotations

from ..db import transaction
from ..ledger import append_entry


def compact(conn, clock, keep_recent: int = 1000) -> dict:
    with transaction(conn):
        rows = conn.execute(
            "SELECT id FROM memories WHERE archived = 0"
            " ORDER BY importance ASC, created_at ASC, id ASC").fetchall()
        total = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        excess = max(0, total - keep_recent)
        to_archive = [r[0] for r in rows[:excess]]
        for record_id in to_archive:
            conn.execute(
                "UPDATE memories SET archived = 1,"
                " compaction_state = 'archived' WHERE id = ?", (record_id,))
            conn.execute(
                "UPDATE embeddings SET archived = 1 WHERE record_id = ?",
                (record_id,))
        traces = [r[0] for r in conn.execute(
            "SELECT trace_id FROM reasoning_steps GROUP BY trace_id"
            " ORDER BY MAX(sequence_no) ASC, trace_id ASC")]
        pruned_steps = 0
        if len(traces) > keep_recent:
            for trace_id in traces[:len(traces) - keep_recent]:
                cur = conn.execute(
                    "DELETE FROM reasoning_steps WHERE trace_id = ?",
                    (trace_id,))
                pruned_steps += cur.rowcount
        if to_archive or pruned_steps:
            append_entry(conn, "compaction",
                         {"archived_records": len(to_archive),
                          "pruned_reasoning_steps": pruned_steps,
                          "keep_recent": keep_recent}, clock)
    return {"archived_records": len(to_archive),
            "pruned_reasoning_steps": pruned_steps,
            "keep_recent": keep_recent}
