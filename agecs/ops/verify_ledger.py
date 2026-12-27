"""Ledger verification ops wrapper."""
from __future__ import annotations

from ..ledger import get_checkpoint, head, verify_incremental, verify_ledger


def verify(conn, full: bool = False) -> dict:
    if full:
        ok, bad = verify_ledger(conn)
        mode = "full"
    else:
        ok, bad = verify_incremental(conn)
        mode = "incremental"
    seq, entry_hash = head(conn)
    cp_seq, _ = get_checkpoint(conn)
    return {"ok": ok, "first_bad_seq": bad, "mode": mode,
            "head_seq": seq, "head_hash": entry_hash,
            "checkpoint_seq": cp_seq}
