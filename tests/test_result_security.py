import logging

import httpx
import pytest

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import BusinessApp
from app.core.results.models import ResultMeta
from tests.support.protocol import running_server


@pytest.mark.asyncio
async def test_malformed_sdk_request_logs_are_sanitized_before_any_handler(caplog):
    app = create_app(
        Settings(security_bearer_token="protocol-test-token", nacos_enabled=False),
        business=BusinessApp(),
    )
    headers = {
        "Authorization": "Bearer protocol-test-token",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    body = b'{"jsonrpc":"2.0","id":1,"method":"nope","params":{"x":"secret-marker"}}'
    with caplog.at_level(logging.WARNING), running_server(app) as url:
        async with httpx.AsyncClient(trust_env=False, timeout=15) as client:
            response = await client.post(url, content=body, headers=headers)
    assert "secret-marker" not in caplog.text
    assert "secret-marker" not in response.text
    assert any("MCP SDK diagnostic suppressed" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_invalid_argument_and_internal_error_do_not_echo_input_markers(mcp_client):
    from pydantic import BaseModel, ConfigDict, Field

    from app.extensions import BusinessApp, ModuleDefinition, ToolMetadata, ToolResultPolicy

    class Answer(BaseModel):
        model_config = ConfigDict(extra="forbid")
        value: str = Field(description="value")
        result_meta: ResultMeta

    def register(tools, context):
        @tools.tool(
            name="echo_result", metadata=ToolMetadata(read_only=True), structured_output=True,
            strict_input=True, result=ToolResultPolicy(),
        )
        def echo_result(value: str) -> Answer:
            """Return a value."""
            if value == "boom":
                raise RuntimeError("marker-in-exception")
            return Answer(value=value)

    app = create_app(Settings(security_bearer_token="protocol-test-token", nacos_enabled=False),
                     business=BusinessApp((ModuleDefinition("sec", register),)))
    async with mcp_client(app) as session:
        invalid = await session.call_tool("echo_result", {"value": "ok", "unknown_marker": "marker-in-argument"})
        internal = await session.call_tool("echo_result", {"value": "boom"})
    for result in (invalid, internal):
        text = str(result)
        assert "marker-in-argument" not in text
        assert "marker-in-exception" not in text
        assert result.isError and result.structuredContent is None
        assert "app/tool_error" in result.meta
