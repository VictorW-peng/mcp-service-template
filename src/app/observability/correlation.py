"""Untrusted correlation IDs never grant authority."""

import re
from uuid import uuid4

from app.core.request_context import invocation
from app.observability.models import ToolCallContext

IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
HEADERS = ("X-Agent-Run-ID", "X-Agent-Invocation-ID", "X-MCP-Request-ID")


def parse_context(meta, invalid) -> ToolCallContext:
    request = uuid4().hex

    def read(field):
        key = f"app/{field}"
        if key not in meta:
            return None
        value = meta[key]
        if type(value) is str and IDENTIFIER.fullmatch(value):
            return value
        invalid(field, request)
        return None

    return ToolCallContext(request, read("run_id"), read("invocation_id"))


def current_call_context() -> ToolCallContext:
    scope = invocation.get()
    if scope is None or not scope.active:
        raise RuntimeError("no active tool call")
    return scope.context


def downstream_headers() -> dict[str, str]:
    scope = invocation.get()
    if scope is None or not scope.active or not scope.propagate:
        return {}
    ctx = scope.context
    return {k: v for k, v in zip(HEADERS, (ctx.run_id, ctx.invocation_id, ctx.request_id)) if v}
