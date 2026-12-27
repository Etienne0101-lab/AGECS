"""Episodes: per-session hash-chained event log."""
from __future__ import annotations

import json

from ..canonical import canonical_json
from ..db import transaction
from ..hashing import chain_hash, content_id
from ..ledger import GENESIS, append_entry


def append_episode(conn, clock, session_id: str, event_type: str,
                   payload: dict, ledger: bool = True) -> dict:
    with transaction(conn):
        row = conn.execute(
            "SELECT sequence_no, entry_hash FROM episodes"
            " WHERE session_id = ? ORDER BY sequence_no DESC LIMIT 1",
            (session_id,)).fetchone()
        seq = (row[0] + 1) if row else 1
        prev_hash = row[1] if row else GENESIS
        created_at = clock.now_utc()
        entry_hash = chain_hash(prev_hash, {
            "session_id": session_id, "sequence_no": seq,
            "event_type": event_type, "payload": payload,
            "created_at": created_at})
        eid = content_id("epi_", {"session": session_id, "seq": seq,
                                  "hash": entry_hash}, 16)
        conn.execute(
            "INSERT INTO episodes (id, session_id, sequence_no, event_type,"
            " payload_json, created_at, prev_hash, entry_hash)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (eid, session_id, seq, event_type, canonical_json(payload),
             created_at, prev_hash, entry_hash))
        if ledger:
            append_entry(conn, "episode.append",
                         {"episode_id": eid, "session_id": session_id,
                          "sequence_no": seq, "event_type": event_type}, clock)
    return {"id": eid, "session_id": session_id, "sequence_no": seq,
            "event_type": event_type, "payload": payload,
            "created_at": created_at, "prev_hash": prev_hash,
            "entry_hash": entry_hash}


def list_episodes(conn, session_id: str) -> list:
    out = []
    for row in conn.execute(
            "SELECT id, sequence_no, event_type, payload_json, created_at,"
            " prev_hash, entry_hash FROM episodes WHERE session_id = ?"
            " ORDER BY sequence_no ASC", (session_id,)):
        out.append({"id": row[0], "session_id": session_id,
                    "sequence_no": row[1], "event_type": row[2],
                    "payload": json.loads(row[3]), "created_at": row[4],
                    "prev_hash": row[5], "entry_hash": row[6]})
    return out


def verify_episode_chain(conn, session_id: str) -> tuple:
    prev_hash = GENESIS
    for ep in list_episodes(conn, session_id):
        if ep["prev_hash"] != prev_hash:
            return False, ep["sequence_no"]
        expected = chain_hash(prev_hash, {
            "session_id": session_id, "sequence_no": ep["sequence_no"],
            "event_type": ep["event_type"], "payload": ep["payload"],
            "created_at": ep["created_at"]})
        if expected != ep["entry_hash"]:
            return False, ep["sequence_no"]
        prev_hash = ep["entry_hash"]
    return True, None
