"""Per-request correlation state shared with outbound HTTP clients."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

request_id: ContextVar[str | None] = ContextVar("mcp_request_id", default=None)

# The public identifier of one tool invocation is separate from the caller-supplied
# transport correlation value above. It is created by the service for every call.
public_request_id: ContextVar[str | None] = ContextVar("mcp_public_request_id", default=None)

# Trusted visibility evidence from the caller's authorization boundary. None means
# that no evidence was supplied and restricted output policies must refuse.
result_scope: ContextVar[Mapping[str, object] | None] = ContextVar(
    "mcp_result_scope", default=None
)


@contextmanager
def result_call(request: str) -> Iterator[None]:
    """Bind the public result context for one tool invocation and always restore it."""
    request_token = public_request_id.set(request)
    try:
        yield
    finally:
        public_request_id.reset(request_token)
