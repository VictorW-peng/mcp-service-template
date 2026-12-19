import asyncio

import pytest
from mcp.server.fastmcp import FastMCP

from app.core.application import create_app
from app.core.config import Settings
from app.core.resources import AppResources
from app.modules.demo.config import DemoSettings
from app.modules.demo.errors import DemoLimitError
from app.modules.demo.mcp import register_tools
from app.modules.demo.schemas import EchoInput, SumInput
from app.modules.demo.service import DemoService


def test_tools_are_registered_on_the_server():
    mcp = FastMCP(name="demo")
    register_tools(mcp, DemoSettings(demo_max_items=3), AppResources())
    assert {tool.name for tool in asyncio.run(mcp.list_tools())} == {"echo", "sum_numbers"}


def test_echo_can_upper_case_the_text():
    assert DemoService(3).echo(EchoInput(text="abc", uppercase=True)).text == "ABC"


def test_summarize_returns_total_and_count():
    result = DemoService(3).summarize(SumInput(numbers=[1, 2, 3]))
    assert (result.total, result.count) == (6, 3)


def test_summarize_rejects_more_than_the_limit():
    with pytest.raises(DemoLimitError) as error:
        DemoService(2).summarize(SumInput(numbers=[1, 2, 3]))
    assert "DEMO_LIMIT_EXCEEDED" in str(error.value)


@pytest.mark.asyncio
async def test_demo_protocol_and_configured_limit(monkeypatch, mcp_client):
    monkeypatch.setenv("DEMO_MAX_ITEMS", "3")
    app = create_app(Settings(security_bearer_token="protocol-test-token"))
    async with mcp_client(app) as session:
        assert {t.name for t in (await session.list_tools()).tools} >= {"echo", "sum_numbers"}
        echoed = await session.call_tool("echo", {"text": "hi", "uppercase": True})
        assert not echoed.isError and echoed.structuredContent["text"] == "HI"
        summed = await session.call_tool("sum_numbers", {"numbers": [1, 2]})
        assert not summed.isError and summed.structuredContent["total"] == 3
        too_many = await session.call_tool("sum_numbers", {"numbers": [1, 2, 3, 4]})
        assert too_many.isError
        assert "DEMO_LIMIT_EXCEEDED" in too_many.content[0].text
