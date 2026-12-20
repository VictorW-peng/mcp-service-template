import asyncio

import pytest
from mcp.shared.exceptions import McpError, UrlElicitationRequiredError
from mcp.types import URL_ELICITATION_REQUIRED, ElicitRequestURLParams
from pydantic import BaseModel, ConfigDict, Field

from app.core.application import create_app
from app.core.config import Settings
from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.extensions import (
    BusinessApp,
    BusinessError,
    ModuleDefinition,
    ResultMeta,
    ResultSource,
    ToolMetadata,
    ToolResultPolicy,
    build_result_meta,
)


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(description="查询得到的值。")
    result_meta: ResultMeta = Field(description="结果元数据。")


class LegacyAnswer(BaseModel):
    value: str = Field(description="旧工具的普通输出。")


def _answer(value: str) -> Answer:
    return Answer(
        value=value,
        result_meta=build_result_meta(
            sources=[ResultSource(code="test_source", name="测试系统")], data_time=None
        ),
    )


def _register(tools, context):
    @tools.tool(
        name="answer", metadata=ToolMetadata(read_only=True, open_world=False),
        structured_output=True, strict_input=True, result=ToolResultPolicy(),
    )
    def answer(value: str) -> Answer:
        """Return the value and public metadata."""
        return _answer(value)

    @tools.tool(
        name="async_answer", metadata=ToolMetadata(read_only=True, open_world=False),
        structured_output=True, strict_input=True, result=ToolResultPolicy(),
    )
    async def async_answer(value: str) -> Answer:
        """Return the value asynchronously."""
        await asyncio.sleep(0)
        return _answer(value)

    @tools.tool(
        name="business_reject", metadata=ToolMetadata(read_only=True, open_world=False),
        structured_output=True, strict_input=True, result=ToolResultPolicy(),
    )
    def business_reject(value: str) -> Answer:
        """Reject a business rule."""
        raise BusinessError(
            business_code="OUT_OF_STOCK", public_message="库存不足，无法领取。",
            execution_state=ExecutionState.REJECTED,
        )

    @tools.tool(
        name="denied", metadata=ToolMetadata(read_only=True, open_world=False),
        structured_output=True, strict_input=True, result=ToolResultPolicy(),
    )
    def denied(value: str) -> Answer:
        """Deny by dependency classification."""
        raise DependencyError(
            DependencyErrorCode.QUERY_SCOPE_DENIED, ExecutionState.NOT_SENT,
            "请求的对象不在授权范围内。",
        )

    @tools.tool(
        name="crashes", metadata=ToolMetadata(read_only=True, open_world=False),
        structured_output=True, strict_input=True, result=ToolResultPolicy(),
    )
    def crashes(value: str) -> Answer:
        """Fail unexpectedly."""
        raise RuntimeError("secret-marker https://signed.example/?sig=marker")

    @tools.tool(
        name="legacy", metadata=ToolMetadata(read_only=True, open_world=False),
        structured_output=True, strict_input=False,
    )
    def legacy(value: str) -> LegacyAnswer:
        """Keep the old non-result path."""
        return LegacyAnswer(value=value)


def build_app(max_output_bytes=None):
    settings = Settings(security_bearer_token="protocol-test-token", nacos_enabled=False)
    if max_output_bytes is not None:
        settings = settings.model_copy(update={"mcp_max_output_bytes": max_output_bytes})
    return create_app(settings, business=BusinessApp((ModuleDefinition("rt", _register),)))


@pytest.mark.asyncio
async def test_result_protocol_shape_empty_text_and_meta_round_trip(mcp_client):
    app = build_app()
    async with mcp_client(app) as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert tools["answer"].outputSchema["additionalProperties"] is False
        result = await session.call_tool("answer", {"value": "hello"})
    assert result.isError is False
    assert result.content == []
    assert result.structuredContent["value"] == "hello"
    assert result.structuredContent["result_meta"]["sources"] == [
        {"code": "test_source", "name": "测试系统"}
    ]
    assert result.structuredContent["result_meta"]["data_time"] is None
    assert result.structuredContent["result_meta"]["request_id"]
    assert result.structuredContent["result_meta"]["generated_at"].endswith("Z")
    assert result.meta is None


@pytest.mark.asyncio
async def test_legacy_and_result_tools_coexist(mcp_client):
    app = build_app()
    async with mcp_client(app) as session:
        old = await session.call_tool("legacy", {"value": "old"})
        new = await session.call_tool("answer", {"value": "new"})
    assert not old.isError and old.structuredContent == {"value": "old"}
    assert new.content == []
    assert new.structuredContent["value"] == "new"


@pytest.mark.asyncio
async def test_invalid_arguments_use_public_error_meta_and_not_the_service(mcp_client):
    app = build_app()
    async with mcp_client(app) as session:
        result = await session.call_tool("answer", {"value": "ok", "secret": "marker"})
    assert result.isError is True
    assert result.structuredContent is None
    assert len(result.content) == 1
    assert "marker" not in str(result)
    detail = result.meta["app/tool_error"]
    assert detail["code"] == "INVALID_ARGUMENT"
    assert detail["execution_state"] == "not_sent"
    assert detail["business_code"] is None
    assert len(detail["request_id"]) == 32


@pytest.mark.asyncio
async def test_business_failure_has_stable_code_and_execution_state(mcp_client):
    app = build_app()
    async with mcp_client(app) as session:
        result = await session.call_tool("business_reject", {"value": "x"})
    assert result.isError is True and result.structuredContent is None
    detail = result.meta["app/tool_error"]
    assert detail["code"] == "BUSINESS_ERROR"
    assert detail["business_code"] == "OUT_OF_STOCK"
    assert detail["execution_state"] == "rejected"
    assert "库存不足" in result.content[0].text


@pytest.mark.asyncio
async def test_scope_denied_and_unexpected_errors_never_expose_raw_details(mcp_client):
    app = build_app()
    async with mcp_client(app) as session:
        denied = await session.call_tool("denied", {"value": "x"})
        crashed = await session.call_tool("crashes", {"value": "x"})
    assert denied.meta["app/tool_error"]["code"] == "ACCESS_DENIED"
    assert denied.meta["app/tool_error"]["execution_state"] == "not_sent"
    assert crashed.meta["app/tool_error"]["code"] == "INTERNAL_ERROR"
    assert crashed.meta["app/tool_error"]["execution_state"] == "unknown"
    assert "secret-marker" not in str(crashed) and "signed.example" not in str(crashed)


@pytest.mark.asyncio
async def test_public_request_ids_are_new_for_each_call_even_with_the_same_http_id(mcp_client):
    app = build_app()
    async with mcp_client(app) as session:
        first = await session.call_tool("answer", {"value": "a"})
        second = await session.call_tool("answer", {"value": "b"})
    a = first.structuredContent["result_meta"]["request_id"]
    b = second.structuredContent["result_meta"]["request_id"]
    assert a != b and a != "protocol-001"


@pytest.mark.asyncio
async def test_concurrent_result_calls_keep_their_own_request_ids(mcp_client):
    app = build_app()
    async with mcp_client(app) as session:
        results = await asyncio.gather(
            *(session.call_tool("async_answer", {"value": str(i)}) for i in range(6))
        )
    ids = [r.structuredContent["result_meta"]["request_id"] for r in results]
    assert len(set(ids)) == 6
    assert [r.structuredContent["value"] for r in results] == [str(i) for i in range(6)]


@pytest.mark.asyncio
async def test_application_max_output_bytes_is_a_real_limit(mcp_client):
    app = build_app(max_output_bytes=1)
    async with mcp_client(app) as session:
        result = await session.call_tool("answer", {"value": "x"})
    assert result.isError is True
    assert result.meta["app/tool_error"]["code"] == "OUTPUT_TOO_LARGE"
    assert result.meta["app/tool_error"]["execution_state"] == "completed"
    assert result.structuredContent is None


@pytest.mark.asyncio
async def test_result_tool_cancellation_propagates_and_cleans_the_call_context():
    from app.core import request_context

    def register(tools, context):
        @tools.tool(
            name="cancelled", metadata=ToolMetadata(read_only=True),
            structured_output=True, result=ToolResultPolicy(),
        )
        async def cancelled(value: str) -> Answer:
            """Cancel in the business phase."""
            raise asyncio.CancelledError()

    app = create_app(
        Settings(security_bearer_token="protocol-test-token", nacos_enabled=False),
        business=BusinessApp((ModuleDefinition("cancel", register),)),
    )
    with pytest.raises(asyncio.CancelledError):
        await app.state.mcp.call_tool("cancelled", {"value": "x"})
    assert request_context.public_request_id.get() is None


@pytest.mark.asyncio
async def test_url_elicitation_required_error_remains_native_protocol_error(mcp_client):
    from app.extensions import ToolAccessPolicy
    from tests.support.access import SECRET
    from tests.support.signing import signed_meta

    calls = []
    elicitation = ElicitRequestURLParams(
        message="需要完成授权",
        url="https://example.test/authorize",
        elicitationId="auth-001",
    )

    def register(tools, context):
        def make(name: str, result_enabled: bool) -> None:
            async def handler(value: str) -> Answer:
                calls.append(name)
                raise UrlElicitationRequiredError([elicitation])

            handler.__name__ = name
            handler.__doc__ = "Raise a native URL elicitation protocol error."
            handler.__annotations__["return"] = Answer
            options = {"structured_output": True, "strict_input": True}
            if name == "elicits_protected":
                options["access"] = ToolAccessPolicy(required_scopes=("read",))
            if result_enabled:
                options["result"] = ToolResultPolicy()
            tools.tool(name=name, metadata=ToolMetadata(read_only=True), **options)(handler)

        make("elicits_result", True)
        make("elicits_legacy", False)
        make("elicits_protected", False)

    app = create_app(
        Settings(
            security_bearer_token="protocol-test-token",
            nacos_enabled=False,
            mcp_delegation_secret=SECRET,
        ),
        business=BusinessApp((ModuleDefinition("elicit", register),)),
    )
    facts = []
    app.state.mcp.observe_access = facts.append
    async with mcp_client(app) as session:
        for name in ("elicits_result", "elicits_legacy", "elicits_protected"):
            meta = signed_meta(SECRET, app.title) if name == "elicits_protected" else None
            with pytest.raises(McpError) as failure:
                await session.call_tool(name, {"value": "x"}, meta=meta)
            assert failure.value.error.code == URL_ELICITATION_REQUIRED == -32042
            assert failure.value.error.data["elicitations"][0]["elicitationId"] == "auth-001"
    assert calls == ["elicits_result", "elicits_legacy", "elicits_protected"]
    assert len(facts) == 1 and facts[0].failure_stage == "protocol"
