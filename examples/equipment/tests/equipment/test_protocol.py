import asyncio
import secrets
from tests.support.signing import equipment_meta
import json
from pathlib import Path

import pytest

from app.core.application import create_app
from app.core.config import Settings
from app.core.tool_contract import contract_snapshot

SOURCES = ("http", "async_sdk", "sync_sdk", "query")
SNAPSHOT = Path(__file__).resolve().parents[1] / "contracts" / "equipment-tools.json"
ROOT = Path(__file__).resolve().parents[2]


SECRET = secrets.token_hex(32)


def fixture(name):
    path = Path(__file__).parent / "fixtures" / "results" / (name + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


def credentials(**kwargs):
    return equipment_meta(SECRET, **kwargs)


async def read(session, name, args):
    return await session.call_tool(name, args, meta=credentials())


def build_settings():
    return Settings(
        mcp_delegation_secret=SECRET,
        _env_file=ROOT / ".env.local",
        security_bearer_token="protocol-test-token",
        nacos_enabled=False,
    )


def build_app(monkeypatch, source="http", **environment):
    monkeypatch.setenv("EQUIPMENT_SOURCE", source)
    monkeypatch.setenv("EQUIPMENT_HTTP_MOCK_ENABLED", "true" if source == "http" else "false")
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    settings = build_settings()
    app = create_app(settings)
    app.state.settings = settings
    return app


def error_detail(result):
    return result.meta["app/tool_error"]


@pytest.mark.asyncio
async def test_official_client_lists_four_strict_tools(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch)) as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert set(tools) == {"status", "alarms", "acknowledge_alarm", "get_operation_receipt"}
        assert tools["status"].title == "查询设备状态"
        assert tools["alarms"].title == "查询设备告警"
        assert tools["acknowledge_alarm"].annotations.readOnlyHint is False
        assert tools["get_operation_receipt"].annotations.readOnlyHint is True
        for tool in [tools["status"],tools["alarms"]]:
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
            "result_meta",
        ]
        assert set(tools["alarms"].outputSchema["properties"]) == {
            "items",
            "count",
            "total",
            "truncated",
            "truncation_reason",
            "result_meta",
        }
        assert tools["status"].outputSchema["additionalProperties"] is False
        assert tools["alarms"].outputSchema["additionalProperties"] is False


@pytest.mark.asyncio
async def test_status_and_alarm_structured_content_are_public_and_bounded(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch)) as session:
        status = await read(session, "status", {"workshop_id": "W01", "device_id": "A08"})
        assert not status.isError
        assert status.content == []
        assert status.structuredContent["workshop_id"] == "W01"
        assert status.structuredContent["device_id"] == "A08"
        assert status.structuredContent["status"] == "主轴温度异常"
        assert set(status.structuredContent) == {
            "workshop_id", "device_id", "status", "result_meta"
        }
        assert status.structuredContent["result_meta"]["sources"] == [
            {"code": "equipment_mock", "name": "设备监控模拟系统"}
        ]

        alarms = await read(session, "alarms", {"workshop_id": "W01", "device_id": "A08"})
        assert not alarms.isError
        assert alarms.content == []
        data = alarms.structuredContent
        assert data["count"] == len(data["items"]) == 4
        assert data["total"] == 4
        assert data["truncated"] is False
        assert data["truncation_reason"] is None
        assert set(data["items"][0]) == {
            "alarm_ref",
            "alarm_code",
            "level",
            "message",
            "occurred_at",
        }
        assert data["items"][0]["alarm_code"] == "TEMP_001"
        assert data["items"][0]["occurred_at"].endswith("+08:00")
        assert data["result_meta"]["data_time"] is None
        assert data["result_meta"]["request_id"]
        assert data["result_meta"]["generated_at"].endswith("Z")

        empty = await read(session, "alarms", {"workshop_id": "W01", "device_id": "B09"})
        assert not empty.isError
        assert empty.content == []
        assert empty.structuredContent["items"] == []
        assert empty.structuredContent["count"] == 0
        assert empty.structuredContent["total"] == 0
        assert empty.structuredContent["truncated"] is False
        assert empty.structuredContent["truncation_reason"] is None

        trimmed = await read(session,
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
        result = await read(session, "status", arguments)
        assert result.isError
        assert result.structuredContent is None
        assert "evil.example" not in str(result)
        assert "limit" not in result.content[0].text
        detail = error_detail(result)
        assert detail["code"] == "INVALID_ARGUMENT"
        assert detail["execution_state"] == "not_sent"
        assert detail["business_code"] is None
        assert len(detail["request_id"]) == 32


@pytest.mark.asyncio
async def test_unknown_scope_is_a_safe_access_denied_error(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch)) as session:
        result = await read(session,
            "alarms", {"workshop_id": "W02", "device_id": "A08"}
        )
        assert result.isError
        assert result.structuredContent is None
        detail = error_detail(result)
        assert detail["code"] == "ACCESS_DENIED"
        assert detail["execution_state"] == "not_sent"
        assert "W02" not in str(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("source", SOURCES)
async def test_all_sources_have_one_contract_and_the_same_sample_results(
    source, mcp_client, monkeypatch,
):
    app = build_app(monkeypatch, source)
    async with mcp_client(app) as session:
        tools = (await session.list_tools()).tools
        expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        assert contract_snapshot(tools, app.state.settings.app_service_version) == expected
        status = await read(session, "status", {"workshop_id": "W01", "device_id": "A08"})
        alarms = await read(session, "alarms", {"workshop_id": "W01", "device_id": "A08"})
        assert status.structuredContent["status"] == "主轴温度异常"
        assert alarms.structuredContent["count"] == 4
        assert [a["alarm_ref"] for a in alarms.structuredContent["items"]] == fixture(
            "01-with-data"
        )["expect"]["alarm_refs"]
        assert alarms.structuredContent["total"] == 4
        assert alarms.structuredContent["truncated"] is False
        assert status.structuredContent["result_meta"]["sources"] == [
            {"code": "equipment_mock", "name": "设备监控模拟系统"}
        ]


def test_snapshot_version_matches_assembled_settings_and_all_environment_files(monkeypatch):
    from app.core.environment import standard_files

    app = build_app(monkeypatch)
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert app.state.settings.app_service_version == expected["definition_version"] == "1.4"
    assert app.state.settings.app_service_name == "equipment"
    for file in standard_files(ROOT):
        assert file.values["APP_SERVICE_VERSION"] == expected["definition_version"]
        assert file.values["APP_SERVICE_NAME"] == "equipment"


@pytest.mark.asyncio
async def test_configured_max_rows_truncates_the_alarm_result(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch, EQUIPMENT_MAX_ROWS="2")) as session:
        result = await read(session, "alarms", {"workshop_id": "W01", "device_id": "A08"})
        assert not result.isError
        assert result.structuredContent["count"] == 2
        assert result.structuredContent["total"] == 4
        assert result.structuredContent["truncated"] is True
        assert result.structuredContent["truncation_reason"] == "row_limit"
        assert len(result.structuredContent["items"]) == 2
        assert [a["alarm_ref"] for a in result.structuredContent["items"]] == fixture("03-partial")[
            "expect"
        ]["alarm_refs"]


@pytest.mark.asyncio
async def test_each_call_has_a_new_public_request_id(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch)) as session:
        first = await read(session, "status", {"workshop_id": "W01", "device_id": "A08"})
        second = await read(session, "status", {"workshop_id": "W01", "device_id": "A08"})
    first_id = first.structuredContent["result_meta"]["request_id"]
    second_id = second.structuredContent["result_meta"]["request_id"]
    assert first_id != second_id
    assert first_id != "protocol-001"


@pytest.mark.asyncio
async def test_status_scope_denial_uses_the_same_nested_error_contract(mcp_client, monkeypatch):
    async with mcp_client(build_app(monkeypatch)) as session:
        result = await read(session, "status", {"workshop_id": "W01", "device_id": "A09"})
    assert result.isError and result.structuredContent is None
    assert error_detail(result)["code"] == "ACCESS_DENIED"
    assert error_detail(result)["execution_state"] == "not_sent"


@pytest.mark.asyncio
async def test_dependency_timeout_is_metadata_and_never_a_successful_empty_list(
    mcp_client, monkeypatch,
):
    import httpx

    from app.modules.equipment import resources as equipment_resources

    async def slow(request):
        await asyncio.sleep(0.2)
        return httpx.Response(500, text="too late")

    monkeypatch.setattr(
        equipment_resources, "build_mock_transport",
        lambda: httpx.MockTransport(slow),
    )
    app = build_app(monkeypatch, EQUIPMENT_TIMEOUT_SECONDS="0.05")
    async with mcp_client(app) as session:
        result = await read(session, "alarms", {"workshop_id": "W01", "device_id": "A08"})
    assert result.isError is True
    assert result.structuredContent is None
    detail = error_detail(result)
    assert detail["code"] == "DEPENDENCY_TIMEOUT"
    assert detail["execution_state"] == "unknown"
    assert "未知" in result.content[0].text


@pytest.mark.asyncio
async def test_confirmed_write_is_idempotent_and_recoverable(mcp_client, monkeypatch):
    app = build_app(monkeypatch)
    name = "acknowledge_alarm"
    device = {"workshop_id":"W01", "device_id":"A08"}
    async with mcp_client(app) as session:
        source = app.state.resources.get("equipment.operations")
        rows = (await read(session, "alarms", device)).structuredContent["items"]
        assert rows[0]["alarm_code"] == rows[-1]["alarm_code"]
        assert len({r["alarm_ref"] for r in rows}) == 4
        ref = rows[0]["alarm_ref"]
        async def write(target, operation="one"):
            args = dict(device, alarm_ref=target)
            return await session.call_tool(name, args, meta=credentials(
                operation=operation, tool=name, arguments=args))
        async def receipt(operation="one", **identity):
            return await session.call_tool("get_operation_receipt", {"operation_id":operation},
                                           meta=credentials(**identity))
        source.lose_response = True
        lost = await write(ref)
        assert error_detail(lost)["execution_state"] == "unknown"
        assert (await receipt()).structuredContent["receipt"]["execution_state"] == "completed"
        for identity in [dict(subject="u2"),dict(kind="service"),dict(app="backup")]:
            hidden = (await receipt(**identity)).structuredContent
            absent = (await receipt("missing",**identity)).structuredContent
            for result in (hidden,absent):
                assert result["found"] is False and result["receipt"] is None
                meta = result["result_meta"]
                assert meta.pop("request_id") and meta.pop("generated_at")
                assert meta["sources"][0]["code"] == "equipment_mock"
                assert meta["data_time"] is meta["source_ref"] is None
            assert hidden == absent
        first, second = await write(ref), await write(ref)
        assert first.structuredContent["alarm_ref"] == ref
        assert first.structuredContent["result_meta"]["request_id"] != second.structuredContent["result_meta"]["request_id"]
        conflict = error_detail(await write(rows[-1]["alarm_ref"]))
        assert (conflict["code"], conflict["execution_state"]) == ("OPERATION_CONFLICT", "not_sent")
        assert source.acknowledged == {ref}
        assert source.effects == 1
        assert error_detail(await write("other"))["code"] == "ACCESS_DENIED"
        source.grants.clear()
        assert error_detail(await write(ref))["code"] == "ACCESS_DENIED"


@pytest.mark.asyncio
async def test_competing_confirmations_share_one_pending_operation(mcp_client, monkeypatch):
    app = build_app(monkeypatch)
    async with mcp_client(app) as session:
        source = app.state.resources.get("equipment.operations")
        device = {"workshop_id":"W01", "device_id":"A08"}
        rows = (await read(session, "alarms", device)).structuredContent["items"]
        args = dict(device, alarm_ref=rows[0]["alarm_ref"])
        name = "acknowledge_alarm"
        def submit():
            return session.call_tool(name, args, meta=credentials(tool=name, operation="one", arguments=args))

        source.resume.clear()
        first = asyncio.create_task(submit())
        try:
            async with asyncio.timeout(3):
                while not source.pending.is_set():
                    await asyncio.sleep(0.01)
                assert error_detail(await submit())["execution_state"] == "unknown"
                check = await session.call_tool("get_operation_receipt", {"operation_id":"one"},
                                                meta=credentials())
                assert check.structuredContent["receipt"]["execution_state"] == "unknown"
        finally:
            source.resume_loop.call_soon_threadsafe(source.resume.set)
        assert not (await first).isError
        assert source.effects == len(source.records) == 1


@pytest.mark.asyncio
async def test_device_grants_rechecked_for_read_and_write(mcp_client, monkeypatch):
    from unittest.mock import AsyncMock
    from app.extensions import SubjectKind
    from tests.support.signing import signed_meta

    app = build_app(monkeypatch)
    user = credentials()
    private = {"workshop_id": "W01", "device_id": "A08"}
    public = dict(private, device_id="B09")
    async with mcp_client(app) as session:
        source = app.state.resources.get("equipment.operations")
        gateway = app.state.resources.get("equipment.gateway")
        reads = AsyncMock(wraps=gateway.get_alarms)
        writes = AsyncMock(wraps=source.acknowledge)
        monkeypatch.setattr(gateway, "get_alarms", reads)
        monkeypatch.setattr(source, "acknowledge", writes)

        async def alarms(device, meta):
            return await session.call_tool("alarms", device, meta=meta)

        def refusal(result, code="ACCESS_DENIED"):
            assert result.isError and result.structuredContent is None
            detail = error_detail(result)
            assert (detail["code"], detail["execution_state"], detail["business_code"]) == (
                code,
                "not_sent",
                None,
            )
            return result.content[0].text

        rows = (await alarms(private, user)).structuredContent["items"]
        for identity in (credentials(subject="u2"), credentials(kind="service")):
            assert (await alarms(public, identity)).structuredContent["items"] == []
            denied = refusal(await alarms(private, identity))
            assert denied == refusal(await alarms(dict(private, device_id="missing"), identity))
        assert reads.await_count == 3
        owner = ("agent", SubjectKind.USER, "u1")
        source.grants[owner].remove(("W01", "A08"))
        refusal(await alarms(private, user))
        source.grants[owner].add(("W01", "A08"))
        refusal(
            await alarms(private, signed_meta(SECRET, "equipment", scopes=("equipment.status",)))
        )
        assert reads.await_count == 3

        name = "acknowledge_alarm"
        first = dict(private, alarm_ref=rows[0]["alarm_ref"])
        second = dict(private, alarm_ref=rows[-1]["alarm_ref"])
        assert first != second and rows[0]["alarm_code"] == rows[-1]["alarm_code"]
        meta = credentials(operation="confirmed", tool=name, arguments=first)
        source.actions[owner].remove(name)
        refusal(await session.call_tool(name, first, meta=meta))
        source.actions[owner].add(name)
        refusal(await session.call_tool(name, second, meta=meta), "CONFIRMATION_INVALID")
        refusal(await session.call_tool(name, dict(first, device_id="B09"), meta=meta))
        assert writes.await_count == 0 and source.effects == 0 and not source.records
        accepted = await session.call_tool(name, first, meta=meta)
        assert accepted.structuredContent["acknowledged"] is True
        assert accepted.structuredContent["alarm_ref"] == first["alarm_ref"]
        assert source.acknowledged == {first["alarm_ref"]}
        refusal(await session.call_tool(name, first, meta=meta), "CONFIRMATION_INVALID")
        assert writes.await_count == source.effects == 1
        fresh = credentials(operation="other", tool=name, arguments=second)
        assert not (await session.call_tool(name, second, meta=fresh)).isError
        assert writes.await_count == source.effects == 2
