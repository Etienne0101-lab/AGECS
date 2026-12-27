"""Shared unittest helpers (no pytest dependency)."""
from __future__ import annotations

import socket
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agecs.clock import FixedClock  # noqa: E402
from agecs.config import Config  # noqa: E402
from agecs.db import init_db  # noqa: E402
from agecs.memory.store import MemoryStore  # noqa: E402


def make_env():
    """(tmpdir, root, config, clock, conn, store) with deterministic clock."""
    tmp = tempfile.TemporaryDirectory(prefix="agecs-test-")
    root = Path(tmp.name)
    config = Config(root=root, deterministic=True)
    clock = FixedClock()
    conn = init_db(root, clock)
    store = MemoryStore(conn, clock, config.tenant_id)
    return tmp, root, config, clock, conn, store


@contextmanager
def socket_guard():
    """Raise if any code path tries to open a network socket."""
    original = socket.socket

    class GuardedSocket(original):
        def connect(self, *args, **kwargs):
            raise AssertionError("network access attempted (air-gap breach)")

        def connect_ex(self, *args, **kwargs):
            raise AssertionError("network access attempted (air-gap breach)")

    socket.socket = GuardedSocket
    try:
        yield
    finally:
        socket.socket = original
