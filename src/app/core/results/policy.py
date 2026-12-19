"""Immutable result-size and per-tool result handling declarations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
import inspect
from typing import Any

from app.core.execution.query import QueryLimits
from app.core.results.output import OutputPolicy

DEFAULT_MAX_OUTPUT_BYTES = 65536
HARD_MAX_OUTPUT_BYTES = 1048576


def validate_max_output_bytes(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    if not 1 <= value <= HARD_MAX_OUTPUT_BYTES:
        raise ValueError(f"{name} must be between 1 and {HARD_MAX_OUTPUT_BYTES}")
    return value


@dataclass(frozen=True, slots=True)
class ResultPolicy:
    """Application-level byte limit for one successful tool result."""

    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES

    def __post_init__(self) -> None:
        validate_max_output_bytes("max_output_bytes", self.max_output_bytes)

    def with_overrides(self, *, max_output_bytes: int | None = None) -> "ResultPolicy":
        """Return a copy that inherits the current value or tightens it."""
        if max_output_bytes is None:
            return self
        validate_max_output_bytes("max_output_bytes", max_output_bytes)
        if max_output_bytes > self.max_output_bytes:
            raise ValueError("result policy cannot be widened")
        return replace(self, max_output_bytes=max_output_bytes)


@dataclass(frozen=True, slots=True)
class ToolResultPolicy:
    """The explicit opt-in that enables the shared result pipeline for one tool."""

    query_limits: QueryLimits | None = None
    max_output_bytes: int | None = None
    output_policy: OutputPolicy | None = None
    summary_builder: Callable[[Any], str] | None = None

    def __post_init__(self) -> None:
        if self.query_limits is not None and not isinstance(self.query_limits, QueryLimits):
            raise ValueError("query_limits must be a QueryLimits value")
        if self.max_output_bytes is not None:
            validate_max_output_bytes("max_output_bytes", self.max_output_bytes)
        if self.output_policy is not None and not isinstance(self.output_policy, OutputPolicy):
            raise ValueError("output_policy must be an OutputPolicy value")
        if self.output_policy is not None:
            try:
                inspect.signature(self.output_policy.apply).bind(None, None)
            except (TypeError, ValueError):
                raise ValueError("output_policy.apply must accept (result, context)") from None
        if self.summary_builder is not None:
            if not callable(self.summary_builder):
                raise ValueError("summary_builder must be callable")
            if inspect.iscoroutinefunction(self.summary_builder) or inspect.iscoroutinefunction(
                getattr(self.summary_builder, "__call__", None)
            ):
                raise ValueError("summary_builder must be a synchronous pure function")
            try:
                inspect.signature(self.summary_builder).bind(None)
            except (TypeError, ValueError):
                raise ValueError("summary_builder must accept exactly one argument") from None
