"""Bounded query results and completeness checks independent of any business domain."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar

from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.execution.policy import MAX_QUERY_ROWS

T = TypeVar("T")
OverflowMode = Literal["truncate", "reject"]


@dataclass(frozen=True, slots=True)
class QueryWindow(Generic[T]):
    """The bounded prefix plus whether another record exists."""

    items: tuple[T, ...]
    truncated: bool
    total: int | None = None


@dataclass(frozen=True, slots=True)
class QueryPage(Generic[T]):
    """One trusted page returned by a bounded query adapter."""

    items: tuple[T, ...]
    has_more: bool
    next_cursor: str | None = None
    total: int | None = None


def _invalid_page() -> DependencyError:
    return DependencyError(
        DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE,
        ExecutionState.UNKNOWN,
        "上游查询页面不完整或游标不可信，无法确认查询结果。",
    )


def _limit_exceeded(not_sent: bool = False) -> DependencyError:
    return DependencyError(
        DependencyErrorCode.QUERY_LIMIT_EXCEEDED,
        ExecutionState.NOT_SENT if not_sent else ExecutionState.COMPLETED,
        "查询结果超出允许的条数上限。",
    )


@dataclass(frozen=True, slots=True)
class QueryLimits:
    """Validate a query's cap and either truncate or reject overflow."""

    max_rows: int = 100
    overflow_mode: OverflowMode = "truncate"

    def __post_init__(self) -> None:
        if isinstance(self.max_rows, bool) or not isinstance(self.max_rows, int):
            raise ValueError("max_rows must be an integer")
        if not 1 <= self.max_rows <= MAX_QUERY_ROWS:
            raise ValueError(f"max_rows must be between 1 and {MAX_QUERY_ROWS}")
        if self.overflow_mode not in ("truncate", "reject"):
            raise ValueError("overflow_mode must be truncate or reject")

    def validate_requested(self, requested: int) -> int:
        """Reject a caller-visible request above the hard cap before any I/O."""
        if isinstance(requested, bool) or not isinstance(requested, int) or requested < 1:
            raise ValueError("requested rows must be a positive integer")
        if requested > self.max_rows:
            raise _limit_exceeded(not_sent=True)
        return requested

    def select(self, items: Iterable[T], *, has_more: bool) -> QueryWindow[T]:
        """Apply the mode after a page is known; has_more must be trustworthy and boolean."""
        if not isinstance(has_more, bool):
            raise _invalid_page()
        values = tuple(items)
        if len(values) > self.max_rows:
            if self.overflow_mode == "reject":
                raise _limit_exceeded()
            return QueryWindow(values[: self.max_rows], True)
        if has_more and self.overflow_mode == "reject":
            raise _limit_exceeded()
        return QueryWindow(values, has_more)

    # A descriptive alias for callers that think in terms of an evaluated page.
    def apply(self, items: Iterable[T], *, has_more: bool) -> QueryWindow[T]:
        return self.select(items, has_more=has_more)

    async def collect(
        self, fetch_page: Callable[[str | None], Awaitable[QueryPage[T]]]
    ) -> QueryWindow[T]:
        """Read bounded pages with one cursor, rejecting loops and unknown completeness."""
        collected: list[T] = []
        cursor: str | None = None
        seen: set[str] = set()
        known_total: int | None = None
        while True:
            page = await fetch_page(cursor)
            if not isinstance(page, QueryPage):
                raise _invalid_page()
            if not isinstance(page.has_more, bool):
                raise _invalid_page()
            page_total = page.total
            if page_total is not None:
                if isinstance(page_total, bool) or not isinstance(page_total, int):
                    raise _invalid_page()
                count_with_page = len(collected) + len(page.items)
                if page_total < count_with_page:
                    raise _invalid_page()
                if known_total is not None and page_total != known_total:
                    raise _invalid_page()
                if page.has_more and page_total <= count_with_page:
                    raise _invalid_page()
                if not page.has_more and page_total != count_with_page:
                    raise _invalid_page()
                known_total = page_total
            next_cursor: str | None = None
            if page.has_more:
                next_cursor = page.next_cursor
                if not isinstance(next_cursor, str) or not next_cursor:
                    raise _invalid_page()
                if next_cursor == cursor or next_cursor in seen:
                    raise _invalid_page()
                if not page.items:
                    raise _invalid_page()
                seen.add(next_cursor)
            collected.extend(page.items)
            if len(collected) > self.max_rows:
                if self.overflow_mode == "reject":
                    raise _limit_exceeded()
                return QueryWindow(
                    tuple(collected[: self.max_rows]), True, total=known_total
                )
            if len(collected) == self.max_rows:
                if page.has_more:
                    if self.overflow_mode == "reject":
                        raise _limit_exceeded()
                    return QueryWindow(tuple(collected), True, total=known_total)
                return QueryWindow(tuple(collected), False, total=known_total)
            if not page.has_more:
                return QueryWindow(tuple(collected), False, total=known_total)
            cursor = next_cursor


__all__ = ["QueryLimits", "QueryPage", "QueryWindow"]
