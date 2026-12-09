"""Per-request correlation state shared with outbound HTTP clients."""

from contextvars import ContextVar

request_id: ContextVar[str | None] = ContextVar("mcp_request_id", default=None)
