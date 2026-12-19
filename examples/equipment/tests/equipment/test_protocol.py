import json
from pathlib import Path

import pytest

from app.core.application import create_app
from app.core.config import Settings
from app.core.tool_contract import contract_snapshot

SOURCES = ("http", "async_sdk", "sync_sdk", "query")
SNAPSHOT = Path(__file__).resolve().parents[1] / "contracts" / "equipment-tools.json"


def build_app(monkeypatch, source="http", **environment):
    monkeypatch.setenv("EQUIPMENT_SOURCE", source)
    monkeypatch.setenv("EQUIPMENT_HTTP_MOCK_ENABLED", "true" if source == "http" else "false")
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    return create_app(
        Settings(security_bearer_token="protocol-test-token", nacos_enabled=False)
    )


@pytest.mark.asyncio
async def test_official_client_lists_two_strict_read_only_tools(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch)) as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert set(tools) == {"status", "alarms"}
        assert tools["status"].title == "查询设备状态"
        assert tools["alarms"].title == "查询设备告警"
        for tool in tools.values():
            assert tool.description.endswith("\n\n维护模块：equipment")
            for heading in ("用途：", "对象：", "边界：", "单位与限额："):
                assert heading in tool.description
            assert tool.annotations.readOnlyHint is True
            assert tool.annotations.destructiveHint is False
            assert tool.annotations.idempotentHint is True
            assert tool.annotations.openWorldHint is True
            schema = tool.inputSchema
            assert schema["additionalProperties"] is False
            assert set(schema["properties"]) == {"workshop_id", "device_id"}
            assert set(schema["required"]) == {"workshop_id", "device_id"}
            assert schema["properties"]["workshop_id"]["type"] == "string"
            assert schema["properties"]["device_id"]["type"] == "string"
        assert tools["status"].outputSchema["required"] == [
            "workshop_id",
            "device_id",
            "status",
        ]
        assert set(tools["alarms"].outputSchema["properties"]) == {
            "items",
            "count",
            "truncated",
        }


@pytest.mark.asyncio
async def test_status_and_alarm_structured_content_are_public_and_bounded(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch)) as session:
        status = await session.call_tool("status", {"workshop_id": "W01", "device_id": "A08"})
        assert not status.isError
        assert status.structuredContent == {
            "workshop_id": "W01",
            "device_id": "A08",
            "status": "主轴温度异常",
        }
        assert status.content[0].text

        alarms = await session.call_tool("alarms", {"workshop_id": "W01", "device_id": "A08"})
        assert not alarms.isError
        data = alarms.structuredContent
        assert data["count"] == len(data["items"]) == 4
        assert data["truncated"] is False
        assert set(data["items"][0]) == {
            "alarm_code",
            "level",
            "message",
            "occurred_at",
        }
        assert data["items"][0]["alarm_code"] == "TEMP_001"
        assert data["items"][0]["occurred_at"].endswith("+08:00")

        empty = await session.call_tool("alarms", {"workshop_id": "W01", "device_id": "B09"})
        assert not empty.isError
        assert empty.structuredContent == {"items": [], "count": 0, "truncated": False}

        trimmed = await session.call_tool(
            "status", {"workshop_id": " W01 ", "device_id": " A08 "}
        )
        assert not trimmed.isError
        assert trimmed.structuredContent["workshop_id"] == "W01"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {"workshop_id": "W01", "device_id": "A08", "limit": 2},
        {"workshop_id": "W01", "device_id": "A08", "url": "https://evil.example"},
        {"workshop_id": "W01"},
        {"workshop_id": "", "device_id": "A08"},
        {"workshop_id": "   ", "device_id": "A08"},
        {"workshop_id": 1, "device_id": "A08"},
        {"workshop_id": True, "device_id": "A08"},
    ],
)
async def test_strict_inputs_reject_extra_missing_blank_and_non_string_values(
    arguments, mcp_client, monkeypatch,
):
    async with mcp_client(build_app(monkeypatch)) as session:
        result = await session.call_tool("status", arguments)
        assert result.isError
        assert "Invalid tool arguments" in result.content[0].text
        assert "evil.example" not in str(result)
        assert "limit" not in result.content[0].text


@pytest.mark.asyncio
async def test_unknown_scope_is_a_safe_dependency_error(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch)) as session:
        result = await session.call_tool(
            "alarms", {"workshop_id": "W02", "device_id": "A08"}
        )
        assert result.isError
        text = result.content[0].text
        assert "QUERY_SCOPE_DENIED" in text
        assert "not_sent" in text


@pytest.mark.asyncio
@pytest.mark.parametrize("source", SOURCES)
async def test_all_sources_have_one_contract_and_the_same_sample_results(
    source, mcp_client, monkeypatch,
):
    async with mcp_client(build_app(monkeypatch, source)) as session:
        tools = (await session.list_tools()).tools
        expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        assert contract_snapshot(tools, "1.2") == expected
        status = await session.call_tool("status", {"workshop_id": "W01", "device_id": "A08"})
        alarms = await session.call_tool("alarms", {"workshop_id": "W01", "device_id": "A08"})
        assert status.structuredContent["status"] == "主轴温度异常"
        assert alarms.structuredContent["count"] == 4
        assert alarms.structuredContent["truncated"] is False


@pytest.mark.asyncio
async def test_configured_max_rows_truncates_the_alarm_result(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch, EQUIPMENT_MAX_ROWS="2")) as session:
        result = await session.call_tool("alarms", {"workshop_id": "W01", "device_id": "A08"})
        assert not result.isError
        assert result.structuredContent["count"] == 2
        assert result.structuredContent["truncated"] is True
