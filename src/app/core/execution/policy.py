"""Immutable execution policy with explicit hard limits."""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
import math
from typing import Any

MAX_TIMEOUT_SECONDS = 60.0
MAX_HTTP_CONCURRENCY = 100
MAX_ASYNC_CONCURRENCY = 100
MAX_BLOCKING_WORKERS = 32
MAX_QUERY_ROWS = 1000
MAX_HTTP_RESPONSE_BYTES = 10 * 1024 * 1024


def _number(name: str, value: Any, *, upper: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    if upper is not None and value > upper:
        raise ValueError(f"{name} must be at most {upper:g}")
    return float(value)


def _integer(name: str, value: Any, *, minimum: int, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be at most {maximum}")
    return value


@dataclass(frozen=True, slots=True)
class ExecutionPolicy:
    """One validated policy; modules may derive a narrower copy with with_overrides()."""

    timeout_seconds: float = 10.0
    http_connect_timeout_seconds: float = 3.0
    http_read_timeout_seconds: float = 8.0
    http_max_concurrency: int = 20
    async_max_concurrency: int = 20
    blocking_max_workers: int = 4
    queue_max_size: int = 20
    queue_timeout_ms: int = 500
    query_max_rows: int = 100
    http_max_response_bytes: int = 2 * 1024 * 1024
    # Internal link to the application's shutdown coordinator. It is never overridable.
    _supervisor: Any = None

    def __post_init__(self) -> None:
        _number("timeout_seconds", self.timeout_seconds, upper=MAX_TIMEOUT_SECONDS)
        _number("http_connect_timeout_seconds", self.http_connect_timeout_seconds)
        _number("http_read_timeout_seconds", self.http_read_timeout_seconds)
        _integer("http_max_concurrency", self.http_max_concurrency, minimum=1, maximum=MAX_HTTP_CONCURRENCY)
        _integer("async_max_concurrency", self.async_max_concurrency, minimum=1, maximum=MAX_ASYNC_CONCURRENCY)
        _integer("blocking_max_workers", self.blocking_max_workers, minimum=1, maximum=MAX_BLOCKING_WORKERS)
        _integer("queue_max_size", self.queue_max_size, minimum=0)
        _integer("queue_timeout_ms", self.queue_timeout_ms, minimum=0)
        _integer("query_max_rows", self.query_max_rows, minimum=1, maximum=MAX_QUERY_ROWS)
        _integer(
            "http_max_response_bytes",
            self.http_max_response_bytes,
            minimum=1,
            maximum=MAX_HTTP_RESPONSE_BYTES,
        )

    @classmethod
    def configurable_fields(cls) -> frozenset[str]:
        return frozenset(field.name for field in fields(cls) if field.name != "_supervisor")

    def with_overrides(self, **values: Any) -> "ExecutionPolicy":
        """Return a validated copy; None inherits the current value."""
        unknown = set(values) - self.configurable_fields()
        if unknown:
            raise ValueError("unknown execution policy fields: " + ", ".join(sorted(unknown)))
        changes = {name: value for name, value in values.items() if value is not None}
        return replace(self, **changes)
