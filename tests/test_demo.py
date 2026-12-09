import asyncio

import pytest
from mcp.server.fastmcp import FastMCP

from app.modules.demo.errors import DemoLimitError
from app.modules.demo.mcp import register_tools
from app.modules.demo.schemas import EchoInput, SumInput
from app.modules.demo.service import DemoService


def test_tools_are_registered_on_the_server():
    mcp = FastMCP(name="demo")
    register_tools(mcp, DemoService(3))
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
