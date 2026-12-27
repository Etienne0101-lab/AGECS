"""Local benchmark: measured ingest/query/verify timings.

Honest machine-local measurement on a synthetic corpus in a throwaway
database — not a performance guarantee for any other hardware.
"""
from __future__ import annotations

import statistics
import tempfile
import time
from pathlib import Path

from ..clock import FixedClock
from ..config import Config
from ..db import init_db
from ..ledger import verify_ledger
from ..memory import retrieval
from ..memory.store import MemoryStore

_TOPICS = ("pendulum period gravity", "photosynthesis sunlight plant",
           "algorithm complexity graph", "vulnerability encryption attack",
           "theorem proof equation", "reaction molecule catalyst",
           "schedule deadline interval", "cause effect mechanism")


def _percentile(values, pct):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(pct / 100.0 * len(ordered)))
    return ordered[idx]


def run_benchmark(n_records: int = 1000, n_queries: int = 50) -> dict:
    clock = FixedClock()
    with tempfile.TemporaryDirectory(prefix="agecs-bench-") as tmp:
        root = Path(tmp)
        conn = init_db(root, clock)
        config = Config(root=root, deterministic=True)
        store = MemoryStore(conn, clock)
        items = [{
            "content": f"Record {i}: {_TOPICS[i % len(_TOPICS)]} "
                       f"observation number {i} with supporting detail.",
            "epistemic_status": "OBSERVED",
            "provenance": {"source_id": f"bench-{i}"},
        } for i in range(n_records)]
        start = time.perf_counter()
        store.batch_create(items)
        ingest_s = time.perf_counter() - start

        query_times = []
        for i in range(n_queries):
            q = _TOPICS[i % len(_TOPICS)]
            start = time.perf_counter()
            retrieval.search(conn, clock, q, top_k=8)
            query_times.append((time.perf_counter() - start) * 1000.0)

        start = time.perf_counter()
        ok, _ = verify_ledger(conn)
        verify_s = time.perf_counter() - start
        ledger_entries = conn.execute(
            "SELECT COUNT(*) FROM provenance_ledger").fetchone()[0]
        conn.close()
    return {
        "records": n_records,
        "ingest_seconds": round(ingest_s, 4),
        "ingest_records_per_second": round(n_records / ingest_s, 1)
        if ingest_s else None,
        "queries": n_queries,
        "query_p50_ms": round(statistics.median(query_times), 3),
        "query_p95_ms": round(_percentile(query_times, 95), 3),
        "ledger_entries": ledger_entries,
        "ledger_verify_seconds": round(verify_s, 4),
        "ledger_verify_entries_per_second":
            round(ledger_entries / verify_s, 1) if verify_s else None,
        "ledger_ok": ok,
        "note": "machine-local measurement on a synthetic corpus; "
                "not a guarantee",
    }
