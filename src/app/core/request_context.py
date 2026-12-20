"""Per-request correlation state shared with outbound HTTP clients."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass

from app.observability.models import ToolCallContext


@dataclass(slots=True)
class _Binding[T]:
    value: T | None


class RevocableContext[T]:
    """Copies share a binding. Reset expires that binding and restores any outer one."""

    def __init__(self, name: str):
        self._current: ContextVar[_Binding[T] | None] = ContextVar(name, default=None)

    def get(self) -> T | None:
        binding = self._current.get()
        return binding.value if binding is not None else None

    def set(self, value: T | None) -> Token[_Binding[T] | None]:
        return self._current.set(_Binding(value))

    def reset(self, token: Token[_Binding[T] | None]) -> None:
        binding = self._current.get()
        self._current.reset(token)
        if binding is not None:
            binding.value = None


# HTTP and tool IDs have independent lifetimes, including in copied child contexts.
request_id = RevocableContext[str]("mcp_request_id")
public_request_id = RevocableContext[str]("mcp_public_request_id")
result_scope = RevocableContext[Mapping[str, object]]("mcp_result_scope")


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
