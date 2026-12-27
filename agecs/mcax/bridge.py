"""Opt-in MCA-X bridge: push queued records to the backend.

This is one of only two network code paths in AGECS (the other is the
OpenAI-compatible inference adapter), and it activates only when a
backend URL is explicitly configured (MCA_X_BACKEND_URL) or a
transport is injected. Default configuration touches no socket:
records stay queued locally, nothing is lost, and sync reports the
offline queue. Pushes mirror MCA-X edge sync: POST
/api/v1/memory/records with X-API-Key, embeddings carrying their
metadata envelopes verbatim, idempotent via content-addressed ids.
"""
from __future__ import annotations

import json
import urllib.request

from ..db import transaction
from ..ledger import append_entry
from .records import SYNC_FIELDS


class Bridge:
    __slots__ = ("conn", "clock", "config", "store", "transport")

    def __init__(self, conn, clock, config, store, transport=None):
        self.conn = conn
        self.clock = clock
        self.config = config
        self.store = store
        self.transport = transport

    def queued_count(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM sync_queue WHERE status = 'queued'"
        ).fetchone()
        return row[0]

    def payload_for_record(self, record: dict) -> dict:
        payload = {k: record[k] for k in SYNC_FIELDS if k in record}
        payload["embeddings"] = self.store.embedding_rows(record["record_id"])
        return payload

    def _post(self, payload: dict) -> int:
        url = self.config.backend_url + "/api/v1/memory/records"
        headers = {"Content-Type": "application/json"}
        if self.config.backend_api_key:
            headers["X-API-Key"] = self.config.backend_api_key
        if self.transport is not None:
            status, _ = self.transport(url, payload, headers)
            return status
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=10) as resp:
            return resp.status

    def push(self, limit: int = 100) -> dict:
        if not self.config.backend_url and self.transport is None:
            return {"synced": 0, "queued": self.queued_count(),
                    "errors": [],
                    "status": "offline (no backend configured); "
                              "records retained locally"}
        rows = self.conn.execute(
            "SELECT record_id FROM sync_queue WHERE status = 'queued'"
            " ORDER BY enqueued_at ASC, record_id ASC LIMIT ?",
            (int(limit),)).fetchall()
        synced, errors = 0, []
        for (record_id,) in rows:
            record = self.store.get_record(record_id)
            if record is None:
                continue
            payload = self.payload_for_record(record)
            try:
                status = self._post(payload)
                if status not in (200, 201):
                    raise RuntimeError(f"backend returned HTTP {status}")
            except Exception as e:
                message = f"{type(e).__name__}: {str(e)[:160]}"
                errors.append({"record_id": record_id, "error": message})
                with transaction(self.conn):
                    self.conn.execute(
                        "UPDATE sync_queue SET attempts = attempts + 1,"
                        " last_error = ? WHERE record_id = ?",
                        (message, record_id))
                    append_entry(self.conn, "sync.push",
                                 {"record_id": record_id, "ok": False,
                                  "error": message}, self.clock)
                break  # retain the remainder; retry next sync
            with transaction(self.conn):
                self.conn.execute(
                    "UPDATE sync_queue SET status = 'acked',"
                    " attempts = attempts + 1, last_error = NULL"
                    " WHERE record_id = ?", (record_id,))
                append_entry(self.conn, "sync.push",
                             {"record_id": record_id, "ok": True}, self.clock)
                append_entry(self.conn, "sync.ack",
                             {"record_id": record_id}, self.clock)
            synced += 1
        return {"synced": synced, "queued": self.queued_count(),
                "errors": errors,
                "status": "ok" if not errors
                else "partial; remainder retained locally"}
