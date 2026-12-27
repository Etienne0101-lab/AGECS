"""Append-only hash-chained provenance ledger (tamper-evident core).

Every write to memories, claims, evidence, reasoning_steps and sync
state appends a ledger entry in the same transaction. UPDATE/DELETE
are blocked by SQL triggers. Routine verification is checkpointed:
``verify_incremental`` checks only entries after the last verified
checkpoint (stored in config_kv) and advances the checkpoint only
after the segment verifies — O(new) instead of O(chain). Full
verification is always available.
"""
from __future__ import annotations

import json

from .canonical import canonical_json
from .hashing import sha256_hex

GENESIS = "GENESIS"
ENTRY_TYPES = (
    "memory.create", "memory.update", "claim.create", "evidence.ingest",
    "episode.append", "reasoning.stage", "reasoning.commit", "compaction",
    "migration", "domain.seed", "sync.push", "sync.ack", "record.import",
)
_CHECKPOINT_KEY = "ledger_checkpoint"


class LedgerError(Exception):
    pass


def _entry_hash(seq: int, prev_hash: str, entry_type: str,
                payload_json: str, created_at: str) -> str:
    return sha256_hex(canonical_json({
        "seq": seq, "prev_hash": prev_hash, "entry_type": entry_type,
        "payload_json": payload_json, "created_at": created_at}))


def head(conn) -> tuple:
    """(seq, entry_hash) of the latest entry, or (0, GENESIS)."""
    row = conn.execute(
        "SELECT seq, entry_hash FROM provenance_ledger ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    return (row[0], row[1]) if row else (0, GENESIS)


def prepare_entry(conn, entry_type: str, payload: dict, created_at: str,
                  prev: tuple | None = None) -> tuple:
    """Compute the next ledger row without inserting (for executemany batches).

    ``prev`` is the (seq, hash) to chain from; defaults to current head.
    Returns ((seq, prev_hash, entry_hash, entry_type, payload_json,
    created_at), (seq, entry_hash)).
    """
    if entry_type not in ENTRY_TYPES:
        raise LedgerError(f"unknown ledger entry_type {entry_type!r}")
    prev_seq, prev_hash = prev if prev is not None else head(conn)
    seq = prev_seq + 1
    payload_json = canonical_json(payload)
    entry_hash = _entry_hash(seq, prev_hash, entry_type, payload_json, created_at)
    row = (seq, prev_hash, entry_hash, entry_type, payload_json, created_at)
    return row, (seq, entry_hash)


def append_entry(conn, entry_type: str, payload: dict, clock) -> tuple:
    """Append one entry. Caller owns the surrounding transaction."""
    row, new_head = prepare_entry(conn, entry_type, payload, clock.now_utc())
    conn.execute(
        "INSERT INTO provenance_ledger"
        " (seq, prev_hash, entry_hash, entry_type, payload_json, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)", row)
    return new_head


def _verify_range(conn, from_seq: int, expected_prev: str) -> tuple:
    prev_hash = expected_prev
    last_seq = from_seq - 1
    for seq, prev, entry_hash, entry_type, payload_json, created_at in conn.execute(
            "SELECT seq, prev_hash, entry_hash, entry_type, payload_json, created_at"
            " FROM provenance_ledger WHERE seq >= ? ORDER BY seq ASC", (from_seq,)):
        if prev != prev_hash:
            return False, seq
        if _entry_hash(seq, prev, entry_type, payload_json, created_at) != entry_hash:
            return False, seq
        prev_hash = entry_hash
        last_seq = seq
    return True, (last_seq, prev_hash)


def verify_ledger(conn) -> tuple:
    """Full-chain verification -> (ok, first_bad_seq | None)."""
    ok, result = _verify_range(conn, 1, GENESIS)
    return (True, None) if ok else (False, result)


def get_checkpoint(conn) -> tuple:
    row = conn.execute("SELECT value_json FROM config_kv WHERE key = ?",
                       (_CHECKPOINT_KEY,)).fetchone()
    if not row:
        return 0, GENESIS
    data = json.loads(row[0])
    return int(data["seq"]), str(data["hash"])


def verify_incremental(conn, advance: bool = True) -> tuple:
    """Verify only entries after the checkpoint; advance it on success.

    The checkpoint advances only after the whole new segment verifies,
    and the checkpoint row itself is not a ledger entry (otherwise
    verification would perpetually extend the chain it verifies).
    """
    cp_seq, cp_hash = get_checkpoint(conn)
    ok, result = _verify_range(conn, cp_seq + 1, cp_hash)
    if not ok:
        return False, result
    last_seq, last_hash = result
    if advance and last_seq > cp_seq:
        conn.execute(
            "INSERT INTO config_kv (key, value_json) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
            (_CHECKPOINT_KEY, canonical_json({"seq": last_seq, "hash": last_hash})))
    return True, None
