"""Read-only localhost inspection server (stdlib http.server).

Binds 127.0.0.1 only — enforced, not configurable away. MCA-X-shaped
read endpoints: GET /api/v1/health, GET /api/v1/memory/records,
POST /api/v1/memory/search, POST /api/v1/reasoning/query. Search and
query are read-compute; trace writing is off by default in serve mode
to stay read-only. Writes (POST /api/v1/memory/records) require
--allow-writes plus fail-closed API-key auth in MCA_X_API_KEYS format
(reader|writer|admin); without keys and without explicit dev mode the
server refuses to start with writes enabled.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .config import ConfigError
from .db import read_connection
from .memory import retrieval
from .memory.store import MemoryStore
from .orchestration.state_machine import run_query
from .validator import ValidationError

_ROLE_RANK = {"reader": 1, "writer": 2, "admin": 3}
_MAX_BODY = 1_000_000


def make_server(root, config, clock, allow_writes: bool = False,
                allow_trace: bool = False, port: int | None = None):
    if config.host not in ("127.0.0.1", "localhost"):
        raise ConfigError(
            f"inspection server binds 127.0.0.1 only; refused host "
            f"{config.host!r}")
    if allow_writes and not config.api_keys and not config.dev_mode:
        raise ConfigError(
            "refusing to serve writes without authentication: set "
            "MCA_X_API_KEYS='key:role:tenant,...' or MCA_X_DEV_MODE=1 "
            "for local development ONLY")
    bind_port = config.port if port is None else port

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # quiet; no telemetry, no logs
            pass

        def _send(self, status: int, obj: dict) -> None:
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _role(self):
            if config.dev_mode and not config.api_keys:
                return "admin"
            key = self.headers.get("X-API-Key", "")
            entry = config.api_keys.get(key)
            return entry[0] if entry else None

        def _authorize(self, minimum: str) -> bool:
            if not config.api_keys and not allow_writes:
                return True  # localhost read-only inspection default
            role = self._role()
            if role is None or _ROLE_RANK[role] < _ROLE_RANK[minimum]:
                self._send(401, {"error": "unauthorized"})
                return False
            return True

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > _MAX_BODY:
                raise ValidationError("request body too large")
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode() or "{}")

        def _conn(self):
            return read_connection(config.db_path)

        def do_GET(self):
            parsed = urlparse(self.path)
            try:
                if parsed.path == "/api/v1/health":
                    conn = self._conn()
                    records = conn.execute(
                        "SELECT COUNT(*) FROM memories").fetchone()[0]
                    self._send(200, {"status": "ok", "version": __version__,
                                     "records": records,
                                     "dev_mode": config.dev_mode,
                                     "writes_enabled": allow_writes})
                elif parsed.path == "/api/v1/memory/records":
                    if not self._authorize("reader"):
                        return
                    params = parse_qs(parsed.query)
                    limit = min(int(params.get("limit", ["100"])[0]), 1000)
                    store = MemoryStore(self._conn(), clock, config.tenant_id)
                    records = store.list_records(
                        limit=limit,
                        domain_id=params.get("domain_id", [None])[0],
                        include_archived=True)
                    self._send(200, {"records": records,
                                     "count": len(records)})
                else:
                    self._send(404, {"error": "not found"})
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def do_POST(self):
            parsed = urlparse(self.path)
            try:
                if parsed.path == "/api/v1/memory/search":
                    if not self._authorize("reader"):
                        return
                    body = self._body()
                    result = retrieval.search(
                        self._conn(), clock, body.get("query", ""),
                        tenant_id=config.tenant_id,
                        domain_id=body.get("domain_id"),
                        top_k=int(body.get("top_k", 8)),
                        mmr_lambda=config.mmr_lambda)
                    self._send(200, result)
                elif parsed.path == "/api/v1/reasoning/query":
                    if not self._authorize("reader"):
                        return
                    body = self._body()
                    answer = run_query(
                        self._conn(), clock, config,
                        body.get("question", ""),
                        domain_id=body.get("domain_id"),
                        write_trace=allow_trace)
                    answer.pop("inference_fallback", None)
                    answer.pop("committed_record_id", None)
                    self._send(200, answer)
                elif parsed.path == "/api/v1/memory/records":
                    if not allow_writes:
                        self._send(403, {"error": "writes disabled "
                                                  "(--allow-writes required)"})
                        return
                    if not self._authorize("writer"):
                        return
                    body = self._body()
                    store = MemoryStore(self._conn(), clock, config.tenant_id)
                    record = store.create_memory(
                        content=body.get("content", ""),
                        domain_id=body.get("domain_id"),
                        record_type=body.get("record_type", "note"),
                        epistemic_status=body.get("epistemic_status",
                                                  "UNKNOWN"),
                        confidence=body.get("confidence"),
                        provenance=body.get("provenance") or {},
                        entity_ids=body.get("entity_ids"),
                        attributes=body.get("attributes") or {},
                        layer=body.get("layer", 3),
                        importance=body.get("importance", 0.5))
                    self._send(201, record)
                else:
                    self._send(404, {"error": "not found"})
            except ValidationError as e:
                self._send(422, {"error": str(e)})
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}"})

    return ThreadingHTTPServer(("127.0.0.1", bind_port), Handler)


def serve(root, config, clock, allow_writes: bool = False,
          allow_trace: bool = False) -> None:
    server = make_server(root, config, clock, allow_writes, allow_trace)
    print(f"agecs inspection server on http://127.0.0.1:{config.port} "
          f"(read-only={not allow_writes})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
