"""Byte accounting and completeness-preserving list prefix selection."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import json
from typing import Any, TypeVar

from mcp.types import CallToolResult
from pydantic import ValidationError

from app.core.results.models import ListResult, PageInfo, TruncationReason

T = TypeVar("T")


def canonical_json(value: Any) -> str:
    """Serialize exactly like the protocol result payload: UTF-8, compact, no NaN."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def result_payload(result: CallToolResult) -> dict[str, Any]:
    """The result object that the SDK actually serializes (JSON-RPC wrapper excluded)."""
    return result.model_dump(mode="json", by_alias=True, exclude_none=True)


def result_size(result: CallToolResult) -> int:
    """UTF-8 byte length of the actual successful CallToolResult payload."""
    return len(canonical_json(result_payload(result)).encode("utf-8"))


def rebuild_list_result(
    result: ListResult[T],
    *,
    items: Sequence[T],
    truncated: bool,
    truncation_reason: TruncationReason | None,
    page_info: PageInfo | None = None,
) -> ListResult[T]:
    """Rebuild a named list result with updated, revalidated completeness facts."""
    payload = result.model_dump(mode="python")
    payload["items"] = list(items)
    payload["count"] = len(items)
    payload["truncated"] = truncated
    payload["truncation_reason"] = truncation_reason
    if "page_info" in type(result).model_fields:
        payload["page_info"] = page_info or PageInfo(has_next=truncated, next_cursor=None)
    try:
        return type(result).model_validate(payload)
    except ValidationError as exc:  # pragma: no cover - a processor bug, not a user path
        raise ValueError("invalid list state after truncation") from exc


def longest_fitting_prefix(count: int, fits: Callable[[int], bool]) -> int | None:
    """Return the largest ordered prefix length that fits, using O(log n) probes.

    The caller measures one complete candidate per probe; no per-item full-table
    serialization is needed. None means even one full record does not fit.
    """
    if count < 1:
        return None
    if not fits(1):
        return None
    low, high = 1, count
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    return low
