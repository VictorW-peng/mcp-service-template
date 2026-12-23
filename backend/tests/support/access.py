import asyncio
import secrets
from contextlib import contextmanager

from mcp.server.lowlevel.server import request_ctx
from mcp.shared.context import RequestContext
from mcp.types import RequestParams
from pydantic import BaseModel, ConfigDict

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import (
    AccessDecision,
    BusinessApp,
    ExecutionState,
    ModuleDefinition,
    ResultMeta,
    ResultSource,
    ToolAccessPolicy,
    ToolMetadata,
    build_result_meta,
    current_access_context,
    record_write_dispatch,
    record_write_outcome,
)
from tests.support.signing import signed_meta

SECRET = secrets.token_hex(32)
SOURCE = ResultSource(code="test", name="测试系统")


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int
    result_meta: ResultMeta


class Permissions:
    def __init__(self):
        self.allowed = True
        self.calls = []
        self.checks = []
        self.scope = None

    async def authorize(self, context):
        await asyncio.sleep(0)
        self.checks.append(context)
        if self.allowed == "fail":
            raise RuntimeError("private-marker")
        return AccessDecision(self.allowed, result_scope=self.scope)


def application(
    auth,
    *,
    secret=SECRET,
    verifier=None,
    write=False,
    confirm=None,
    provider=None,
    execute=None,
    result=None,
    audit_sink=None,
):
    def register(tools, context):
        @tools.tool(
            metadata=ToolMetadata(read_only=not write, destructive=False, idempotent=True),
            access=ToolAccessPolicy(("read",), auth, write if confirm is None else confirm, write),
            structured_output=True,
            result=result,
        )
        def inspect_value(value: int = 7, nested: list[int] | None = None) -> Answer:
            """Inspect an authorized object."""
            auth.calls.append(current_access_context())
            if execute:
                return execute(value)
            if write:
                record_write_dispatch()
                record_write_outcome(ExecutionState.COMPLETED)
            return Answer(
                value=value, result_meta=build_result_meta(sources=[SOURCE], data_time=None)
            )

    module = ModuleDefinition("sample", register, receipt_provider=provider)
    return create_app(
        Settings(security_bearer_token="protocol-test-token", mcp_delegation_secret=secret),
        delegation_verifier=verifier,
        audit_sink=audit_sink,
        business=BusinessApp((module,)),
    )


def error(result, code, state="not_sent"):
    assert result.isError and result.structuredContent is None
    detail = result.meta["app/tool_error"]
    assert (detail["code"], detail["execution_state"]) == (code, state)
    assert "private-marker" not in str(result)
    return detail


@contextmanager
def request(app, **kwargs):
    meta = signed_meta(SECRET, app.title, tool="inspect_value", operation="op", **kwargs)
    with sdk_request(app, meta) as mcp:
        yield mcp


@contextmanager
def sdk_request(app, meta):
    token = request_ctx.set(RequestContext(1, RequestParams.Meta(**meta), None, None))
    try:
        yield app.state.mcp
    finally:
        request_ctx.reset(token)
