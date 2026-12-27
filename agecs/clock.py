"""Injected clock. The only module allowed to read wall-clock time.

Every persisted timestamp in AGECS comes from a Clock instance.
``--deterministic`` mode uses :class:`FixedClock`, which makes ledger
hash sequences byte-identical across fresh databases.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol

FIXED_TS = "2026-01-01T00:00:00Z"


class Clock(Protocol):
    def now_utc(self) -> str:
        """Canonical ISO-8601 UTC timestamp with a trailing 'Z'."""
        ...


def _format(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class SystemClock:
    __slots__ = ()

    def now_utc(self) -> str:
        return _format(datetime.now(timezone.utc))


class FixedClock:
    __slots__ = ("_ts",)

    def __init__(self, ts: str = FIXED_TS):
        self._ts = ts

    def now_utc(self) -> str:
        return self._ts
