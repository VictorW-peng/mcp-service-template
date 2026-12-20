"""Per-request correlation state shared with outbound HTTP clients."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from app.observability.models import ToolCallContext

request_id: ContextVar[str | None] = ContextVar("mcp_request_id", default=None)

# The public identifier of one tool invocation is separate from the caller-supplied
# transport correlation value above. It is created by the service for every call.
public_request_id: ContextVar[str | None] = ContextVar("mcp_public_request_id", default=None)


@dataclass(slots=True)
class _Projection:
    value: Mapping[str, object] | None


class _ResultScope:
    """Revoke a projection even in child tasks that copied the parent's context."""

    def __init__(self):
        self._current: ContextVar[_Projection | None] = ContextVar("mcp_result_scope", default=None)

    def get(self) -> Mapping[str, object] | None:
        projection = self._current.get()
        return projection.value if projection is not None else None

    def set(self, value: Mapping[str, object] | None) -> Token[_Projection | None]:
        return self._current.set(_Projection(value))

    def reset(self, token: Token[_Projection | None]) -> None:
        projection = self._current.get()
        self._current.reset(token)
        if projection is not None:
            projection.value = None


result_scope = _ResultScope()


@contextmanager
def result_call(request: str) -> Generator[None]:
    """Bind the public result context for one tool invocation and always restore it."""
    request_token = public_request_id.set(request)
    try:
        yield
    finally:
        public_request_id.reset(request_token)


write_evidence: ContextVar = ContextVar("mcp_write_evidence", default=None)


@dataclass(slots=True)
class InvocationScope:
    context: ToolCallContext
    propagate: bool
    active: bool = True


invocation: ContextVar[InvocationScope | None] = ContextVar("mcp_invocation", default=None)
