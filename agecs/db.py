"""SQLite connection factory, performance pragmas, migration runner.

Single-file database. Pragmas tuned for edge boxes: WAL, NORMAL sync,
64 MB page cache, 256 MB mmap, in-memory temp store, 8 KiB pages and
incremental auto-vacuum (both set before tables on a fresh DB).
application_id is the fixed constant 0x41474543 ("AGEC").

Concurrency model: one writer (module-level re-entrant lock, manual
BEGIN IMMEDIATE transactions) plus thread-local read connections.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from . import ledger as ledger_mod
from .canonical import canonical_json
from .hashing import sha256_hex
from .mcax.domains import SEED_DOMAINS

APPLICATION_ID = 0x41474543  # "AGEC" = 1094926915
MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_writer_lock = threading.RLock()
_read_local = threading.local()


def connect(db_path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not db_path.exists() or db_path.stat().st_size == 0
    conn = sqlite3.connect(str(db_path), isolation_level=None,
                           check_same_thread=False)
    conn.row_factory = sqlite3.Row
    if fresh:
        # Must precede table creation to take effect.
        conn.execute("PRAGMA page_size=8192")
        conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA cache_size=-64000")
    conn.execute("PRAGMA mmap_size=268435456")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA wal_autocheckpoint=1000")
    conn.execute(f"PRAGMA application_id={APPLICATION_ID}")
    return conn


@contextmanager
def transaction(conn):
    """Single-writer transaction; re-entrant (nested calls join the outer)."""
    with _writer_lock:
        if conn.in_transaction:
            yield conn
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def read_connection(db_path) -> sqlite3.Connection:
    """Thread-local read connection (WAL allows concurrent readers)."""
    key = str(Path(db_path).resolve())
    cache = getattr(_read_local, "cache", None)
    if cache is None:
        cache = _read_local.cache = {}
    if key not in cache:
        cache[key] = connect(db_path)
    return cache[key]


def _migration_files() -> list:
    files = sorted(MIGRATIONS_DIR.glob("[0-9]*.sql"))
    return [(int(f.name.split("_")[0]), f) for f in files]


def _exec_script(conn, sql: str) -> None:
    """Execute a SQL script statement-by-statement inside the caller's
    transaction (executescript would implicitly commit first)."""
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            buffer = ""
            if statement:
                conn.execute(statement)
    if buffer.strip():
        conn.execute(buffer.strip())


def migrate(conn, clock) -> list:
    """Apply pending migrations idempotently; ledger each application."""
    applied = []
    # schema_migrations may not exist yet on a brand-new DB; the first
    # migration creates it, so probe defensively.
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table'"
        " AND name='schema_migrations'").fetchone()
    done = {}
    if exists:
        done = {r[0]: r[1] for r in conn.execute(
            "SELECT version, checksum FROM schema_migrations ORDER BY version")}
    for version, path in _migration_files():
        sql = path.read_text(encoding="utf-8")
        checksum = sha256_hex(sql)
        if version in done:
            if done[version] != checksum:
                raise ledger_mod.LedgerError(
                    f"migration {version} checksum mismatch: applied "
                    f"{done[version][:12]} != file {checksum[:12]}")
            continue
        with transaction(conn):
            _exec_script(conn, sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at, checksum)"
                " VALUES (?, ?, ?)", (version, clock.now_utc(), checksum))
            ledger_mod.append_entry(
                conn, "migration",
                {"version": version, "file": path.name, "checksum": checksum},
                clock)
        applied.append(version)
    return applied


def seed_domains(conn, clock) -> int:
    """Insert the 14 MCA-X domains if missing. Returns count inserted."""
    existing = {r[0] for r in conn.execute("SELECT domain_id FROM domains")}
    missing = [d for d in SEED_DOMAINS if d["domain_id"] not in existing]
    if not missing:
        return 0
    with transaction(conn):
        conn.executemany(
            "INSERT INTO domains (domain_id, name, description, access_policy,"
            " keywords_json, types_json, schema_version)"
            " VALUES (?, ?, ?, 'tenant', ?, ?, ?)",
            [(d["domain_id"], d["name"], d["description"],
              canonical_json(d["keywords"]), canonical_json(d["types"]),
              d["schema_version"]) for d in missing])
        ledger_mod.append_entry(
            conn, "domain.seed",
            {"domains": sorted(d["domain_id"] for d in missing)}, clock)
    return len(missing)


def _ensure_fts(conn) -> bool:
    """Probe FTS5; create the standalone index table if available.

    Standalone (not external-content) so inserts are explicit and the
    LIKE fallback path stays simple. Backfills if created over
    existing memories.
    """
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table'"
        " AND name='memories_fts'").fetchone()
    if row:
        _set_kv(conn, "fts5_available", True)
        return True
    try:
        with transaction(conn):
            conn.execute(
                "CREATE VIRTUAL TABLE memories_fts USING fts5("
                "id UNINDEXED, content_text, domain_id)")
            conn.execute(
                "INSERT INTO memories_fts (id, content_text, domain_id)"
                " SELECT id, content_text, domain_id FROM memories"
                " ORDER BY created_at ASC, id ASC")
            _set_kv(conn, "fts5_available", True)
        return True
    except sqlite3.OperationalError:
        _set_kv(conn, "fts5_available", False)
        return False


def _set_kv(conn, key, value) -> None:
    conn.execute(
        "INSERT INTO config_kv (key, value_json) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
        (key, canonical_json(value)))


def fts5_available(conn) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table'"
        " AND name='memories_fts'").fetchone()
    return row is not None


def init_db(root, clock) -> sqlite3.Connection:
    """Idempotent initialization: migrate, seed domains, probe FTS5,
    verify the ledger chain. Re-running on an initialized DB is a
    no-op except for pending migrations."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    conn = connect(root / "agecs.db")
    migrate(conn, clock)
    seed_domains(conn, clock)
    _ensure_fts(conn)
    ok, bad = ledger_mod.verify_ledger(conn)
    if not ok:
        raise ledger_mod.LedgerError(
            f"provenance ledger verification failed at seq {bad}")
    return conn
