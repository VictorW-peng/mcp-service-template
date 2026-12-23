import pytest

from app.core.application import create_app
from app.core.config import Settings
from app.modules.demo.config import DemoSettings
from app.modules.demo.errors import DemoLimitError
from app.modules.demo.schemas import EchoInput, SumInput
from app.modules.demo.service import DemoService


@pytest.mark.parametrize("limit", [0, 1001])
def test_limit_configuration_is_bounded(limit):
    with pytest.raises(ValueError):
        DemoSettings(max_items=limit)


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


@pytest.mark.asyncio
async def test_demo_contract_and_boundaries(mcp_client, monkeypatch):
    monkeypatch.delenv("DEMO_MAX_ITEMS", raising=False)
    app = create_app(Settings(security_bearer_token="protocol-test-token"))
    async with mcp_client(app) as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert set(tools) == {"echo", "sum_numbers"}
        assert tools["echo"].title == "文本回显"
        assert tools["sum_numbers"].title == "数字求和"
        for tool in tools.values():
            assert tool.description.endswith("\n\n维护模块：demo")
            for heading in ("用途：", "对象：", "边界：", "单位与限额："):
                assert heading in tool.description
            assert tool.annotations.readOnlyHint is True
            assert tool.annotations.destructiveHint is False
            assert tool.annotations.idempotentHint is True
            assert tool.annotations.openWorldHint is False
        echo = tools["echo"].inputSchema
        assert echo["required"] == ["text"]
        assert echo["properties"]["text"]["type"] == "string"
        assert echo["properties"]["text"]["minLength"] == 1
        assert echo["properties"]["text"]["maxLength"] == 2000
        assert "字符" in echo["properties"]["text"]["description"]
        assert echo["properties"]["uppercase"]["default"] is False
        assert echo["properties"]["uppercase"]["description"]
        numbers = tools["sum_numbers"].inputSchema
        assert numbers["required"] == ["numbers"]
        assert numbers["properties"]["numbers"]["items"] == {"type": "number"}
        assert numbers["properties"]["numbers"]["minItems"] == 1
        assert "DEMO_MAX_ITEMS" in numbers["properties"]["numbers"]["description"]
        assert "DEMO_MAX_ITEMS" in tools["sum_numbers"].description
        echo_output = tools["echo"].outputSchema
        assert echo_output["type"] == "object" and echo_output["required"] == ["text"]
        assert set(echo_output["properties"]) == {"text"}
        sum_output = tools["sum_numbers"].outputSchema
        assert sum_output["type"] == "object" and sum_output["required"] == ["total", "count"]
        assert set(sum_output["properties"]) == {"total", "count"}
        assert sum_output["properties"]["total"]["type"] == "number"
        assert sum_output["properties"]["count"]["type"] == "integer"
        for text in ("a", "a" * 2000):
            result = await session.call_tool("echo", {"text": text})
            assert result.structuredContent == {"text": text}
        for name, args in (
            ("echo", {"text": ""}),
            ("echo", {"text": "s" * 2001}),
            ("sum_numbers", {"numbers": []}),
        ):
            error = await session.call_tool(name, args)
            assert error.isError and "DEMO_INVALID_REQUEST" in error.content[0].text
        result = await session.call_tool("sum_numbers", {"numbers": [1] * 50})
        assert result.structuredContent == {"total": 50, "count": 50}
        error = await session.call_tool("sum_numbers", {"numbers": [1] * 51})
        assert error.isError and "DEMO_LIMIT_EXCEEDED" in error.content[0].text


@pytest.mark.asyncio
async def test_demo_invalid_boundaries_stop_before_the_service(mcp_client, monkeypatch):
    calls = []

    def should_not_run(self, request):
        calls.append(request)
        raise AssertionError("validation reached the domain service")

    monkeypatch.setattr(DemoService, "echo", should_not_run)
    monkeypatch.setattr(DemoService, "summarize", should_not_run)
    app = create_app(Settings(security_bearer_token="protocol-test-token"))
    async with mcp_client(app) as session:
        for name, arguments in (
            ("echo", {"text": ""}),
            ("echo", {"text": "s" * 2001}),
            ("sum_numbers", {"numbers": []}),
        ):
            error = await session.call_tool(name, arguments)
            assert error.isError and "DEMO_INVALID_REQUEST" in error.content[0].text
    assert calls == []


@pytest.mark.asyncio
async def test_demo_unexpected_failure_has_only_public_code(monkeypatch, mcp_client, caplog):
    def fail(self, request):
        raise RuntimeError("private-upstream-detail")

    monkeypatch.setattr(DemoService, "echo", fail)
    async with mcp_client(create_app(Settings())) as session:
        result = await session.call_tool("echo", {"text": "private-request-detail"})
        assert result.isError and "DEMO_INTERNAL_ERROR" in result.content[0].text
        assert "private-" not in str(result) + caplog.text


@pytest.mark.asyncio
async def test_legacy_validation_and_execution_have_distinct_audit_stages(mcp_client, monkeypatch):
    from tests.support.observability import Capture

    calls = []

    def fail(self, request):
        calls.append(request.text)
        raise RuntimeError("private-upstream-detail")

    monkeypatch.setattr(DemoService, "echo", fail)
    sink = Capture()
    app = create_app(Settings(), audit_sink=sink)
    invalid = "DEMO_INVALID_REQUEST: Tool 输入参数不符合约定。"
    async with mcp_client(app) as session:
        for name, arguments, message in (
            ("echo", {}, "Invalid tool arguments"),
            ("echo", {"text": ""}, invalid),
            ("sum_numbers", {"numbers": []}, invalid),
            ("echo", {"text": "valid"}, "DEMO_INTERNAL_ERROR: echo 执行失败。"),
        ):
            result = await session.call_tool(name, arguments)
            assert result.isError and result.content[0].text == message
    assert calls == ["valid"]
    assert [(e.status, e.failure_stage) for e in sink.events] == [
        ("failed", "input_validation"),
        ("failed", "input_validation"),
        ("failed", "input_validation"),
        ("failed", "execution"),
    ]
