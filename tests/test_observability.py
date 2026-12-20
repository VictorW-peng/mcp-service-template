import asyncio
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import BusinessApp, ModuleDefinition, ToolMetadata, current_call_context
from tests.support.observability import Capture


def probe_business():
    from tests.support.observability import register

    return BusinessApp((ModuleDefinition("sample", register),))


def test_metrics_require_a_separate_token():
    auth = dict(
        app_env="test",
        security_bearer_token="service",
        mcp_delegation_secret="y" * 32,
        observability_audit_hmac_secret="z" * 32,
    )
    for token in (None, " ", "service"):
        with pytest.raises(ValueError, match="OBSERVABILITY_METRICS_TOKEN"):
            Settings(**auth, observability_metrics_token=token)
    app = create_app(
        Settings(**auth, observability_metrics_token="scrape"), business=probe_business()
    )
    with TestClient(app) as client:
        assert client.get("/metrics").status_code == 401
        assert (
            client.get("/metrics", headers={"Authorization": "Bearer service"}).status_code == 401
        )
        assert client.post("/mcp", headers={"Authorization": "Bearer scrape"}).status_code == 401
        response = client.get("/metrics", headers={"Authorization": "Bearer scrape"})
        assert response.status_code == 200
        assert "service_ready 1.0" in response.text and "nacos" not in response.text
    with TestClient(
        create_app(Settings(**auth, observability_metrics_enabled=False), business=probe_business())
    ) as client:
        assert client.get("/metrics").status_code == 404


@pytest.mark.asyncio
async def test_sdk_dispatch_has_one_terminal_event_per_call(mcp_client):
    sink = Capture()

    def register(tools, context):
        @tools.tool(metadata=ToolMetadata(read_only=True))
        def echo(text: str) -> str:
            """Return test text."""
            return text

    app = create_app(
        Settings(), business=BusinessApp((ModuleDefinition("sample", register),)), audit_sink=sink
    )
    async with mcp_client(app) as session:
        await session.list_tools()
        for name, invocation in [
            ("echo", "I1"),
            ("private-marker", "I2"),
            ("echo", ["private-marker"]),
        ]:
            result = await session.call_tool(
                name,
                {"text": "private-marker"},
                meta={"app/run_id": "R", "app/invocation_id": invocation},
            )
            assert result.isError == (name != "echo")
    finished = [e for e in sink.events if e.event_type == "tool.finished"]
    assert [e.status for e in finished] == ["success", "failed", "success"]
    assert [e.invocation_id for e in finished] == ["I1", "I2", None]
    assert finished[1].tool_name == "unknown" and finished[1].failure_stage == "tool_lookup"
    assert len({e.request_id for e in finished}) == 3
    assert all(e.run_id == "R" and e.http_request_id == "protocol-001" for e in finished)
    assert "private-marker" not in str(sink.events)
    assert len(sink.events) == 4


@pytest.mark.asyncio
async def test_write_unknown_and_receipt_are_independent(mcp_client):
    from datetime import UTC, datetime

    from app.core.results.limits import result_size
    from app.extensions import OperationReceipt, record_write_dispatch
    from tests.support.access import SECRET, SOURCE, Permissions, application, error
    from tests.support.signing import signed_meta

    class Provider(Permissions):
        source = SOURCE

        async def lookup(self, operation_id, *, principal):
            if principal.subject_id == "private-user":
                return OperationReceipt(
                    operation_id=operation_id,
                    execution_state="completed",
                    recorded_at=datetime.now(UTC),
                )

    def timeout(value):
        record_write_dispatch()
        raise TimeoutError("private-body")

    auth = Permissions()
    sink = Capture()
    app = application(
        auth, write=True, execute=timeout, provider=lambda _: Provider(), audit_sink=sink
    )
    op = "private-operation"
    meta = signed_meta(
        SECRET, app.title, subject="private-user", operation=op, tool="inspect_value"
    )
    async with mcp_client(app) as session:
        error(await session.call_tool("inspect_value", {}), "UNAUTHENTICATED")
        detail = error(
            await session.call_tool("inspect_value", {}, meta=meta), "DEPENDENCY_TIMEOUT", "unknown"
        )
        error(await session.call_tool("inspect_value", {}, meta=meta), "CONFIRMATION_INVALID")
        for subject in ("private-user", "other"):
            result = await session.call_tool(
                "get_operation_receipt",
                {"operation_id": op},
                meta=signed_meta(SECRET, app.title, subject=subject),
            )
            assert not result.isError
    denied, write, replay, receipt, other = sink.events
    assert denied.status == "rejected" and denied.subject_ref is None
    assert write.request_id == detail["request_id"] == auth.calls[0].request_id
    assert write.status == write.execution_state == "unknown"
    assert write.error_code == "DEPENDENCY_TIMEOUT"
    assert replay.confirmation_status == "denied" and len(auth.calls) == 1
    assert receipt.status == "success" and receipt.receipt_execution_state == "completed"
    assert receipt.subject_ref == write.subject_ref and receipt.subject_ref.startswith(
        "hmac-sha256:"
    )
    assert (
        receipt.operation_ref == write.operation_ref
        and receipt.operation_ref != receipt.subject_ref
    )
    assert other.receipt_found is False and other.operation_ref != write.operation_ref
    assert other.output_bytes == result_size(result)
    assert "private-" not in str(sink.events)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "global_switch,client_switch", [(False, True), (True, False), (True, True)]
)
async def test_context_and_trusted_downstream(global_switch, client_switch):
    from app.extensions import ExecutionPolicy, HttpClient
    from tests.support.access import sdk_request
    from tests.test_http_client import RecordingTransport

    transport = RecordingTransport()
    http = HttpClient(
        "https://example.test",
        policy=ExecutionPolicy(),
        transport=transport,
        propagate_correlation=client_switch,
    )
    sink = Capture()
    late = []
    done = asyncio.Event()

    async def detached():
        await done.wait()
        with pytest.raises(RuntimeError):
            current_call_context()

    def register(tools, context):
        @tools.tool(metadata=ToolMetadata(read_only=True))
        async def downstream(run_id: str) -> str:
            """Probe trusted headers."""
            ctx = current_call_context()
            assert ctx.run_id == "R" and ctx.invocation_id is None
            with pytest.raises(ValueError):
                await http.get("/test", headers={"X-Agent-Run-ID": run_id})
            with pytest.raises(ValueError):
                await http.get("https://other.test/")
            await http.get("/test")
            late.append(asyncio.create_task(detached()))
            return ctx.request_id

    app = create_app(
        Settings(observability_propagate_correlation=global_switch),
        business=BusinessApp((ModuleDefinition("sample", register),)),
        audit_sink=sink,
    )
    await http.start()
    try:
        async with app.router.lifespan_context(app):
            with sdk_request(app, {"app/run_id": "R"}) as mcp:
                await mcp.call_tool("downstream", {"run_id": "forged"})
            done.set()
            await asyncio.gather(*late)
            await http.get("/after")
    finally:
        await http.close()
    first, second = transport.requests
    (event,) = sink.events
    assert event.status == "success" and event.invocation_id is None
    assert first.headers.get("x-agent-run-id") == ("R" if global_switch and client_switch else None)
    assert first.headers.get("x-mcp-request-id") == (
        event.request_id if global_switch and client_switch else None
    )
    assert "x-agent-invocation-id" not in first.headers and "x-agent-run-id" not in second.headers


def test_transport_rejections_do_not_count_as_tools():
    sink = Capture()
    app = create_app(
        Settings(security_bearer_token="probe"), business=BusinessApp(), audit_sink=sink
    )
    with TestClient(app) as client:
        assert client.post("/mcp", json={}, headers={"X-Request-ID": "!!!"}).status_code == 401
        h = {"Authorization": "Bearer probe", "Host": "bad.invalid"}
        assert client.post("/mcp", headers=h, json={}).status_code == 421
        h.update(Host="localhost:18082", Origin="https://bad.invalid")
        assert client.post("/mcp", headers=h, json={}).status_code == 403
        metrics = client.get("/metrics").text
    assert [e.reason for e in sink.events if e.event_type == "transport.rejected"] == [
        "bearer",
        "host",
        "origin",
    ]
    assert 'correlation_invalid_total{field="http_request_id"} 1.0' in metrics
    assert "tool_calls_total{" not in metrics and "bad.invalid" not in str(sink.events)


@pytest.mark.asyncio
async def test_terminal_only_once_for_concurrent_cancellation():
    sink = Capture()
    pending = asyncio.Event()
    started = []

    def register(tools, context):
        @tools.tool(metadata=ToolMetadata(read_only=True))
        async def wait() -> str:
            """Hold until cancelled."""
            started.append(current_call_context().request_id)
            if len(started) == 10:
                pending.set()
            await asyncio.Event().wait()
            return "unreachable"

    app = create_app(
        Settings(), business=BusinessApp((ModuleDefinition("sample", register),)), audit_sink=sink
    )
    async with app.router.lifespan_context(app):
        tasks = [asyncio.create_task(app.state.mcp.call_tool("wait", {})) for _ in range(10)]
        await asyncio.wait_for(pending.wait(), 2)
        for task in tasks:
            task.cancel()
        assert all(
            isinstance(e, asyncio.CancelledError)
            for e in await asyncio.gather(*tasks, return_exceptions=True)
        )
    assert len(sink.events) == 10 and {e.status for e in sink.events} == {"cancelled"}
    assert {e.request_id for e in sink.events} == set(started)
    metrics = app.state.metrics
    assert (
        metrics.registry.get_sample_value(
            metrics.namespace + "_tool_calls_in_progress", {"module": "sample", "tool": "wait"}
        )
        == 0
    )


@pytest.mark.asyncio
async def test_audit_json_and_sdk_diagnostics_are_safe_at_debug(capsys, caplog):
    from tests.support.access import Permissions, application, request

    app = application(Permissions())
    with caplog.at_level(logging.DEBUG):
        async with app.router.lifespan_context(app):
            for name in (
                "root",
                "uvicorn.access",
                "httpcore",
                "httpx",
                "mcp.sdk",
                "app.runtime",
                "app.security",
                "app.resources",
            ):
                logging.getLogger(name).error(
                    "private-marker?sig=%s", "private-marker", exc_info=True
                )
            with request(app) as mcp:
                await mcp.call_tool("inspect_value", {})
    captured = capsys.readouterr()
    assert "private-marker" not in captured.out + captured.err + caplog.text
    data = [json.loads(s) for s in captured.out.splitlines() if s.startswith("{")]
    assert [e["event_type"] for e in data if "event_type" in e] == ["tool.finished"]


@pytest.mark.asyncio
async def test_finished_matches_real_scrape():
    from tests.support.observability import check_batch

    await check_batch()


@pytest.mark.asyncio
async def test_sdk_rejects_legacy_output_after_user_code_returns(mcp_client, caplog):
    from pydantic import BaseModel, Field

    class Legacy(BaseModel):
        value: str = Field(json_schema_extra={"enum": ["public"]})

    calls = []

    def register(tools, context):
        @tools.tool(metadata=ToolMetadata(read_only=True), structured_output=True)
        def legacy() -> Legacy:
            """Schema validation happens after execution."""
            calls.append(1)
            return Legacy(value="private-marker")

    sink = Capture()
    app = create_app(
        Settings(), business=BusinessApp((ModuleDefinition("sample", register),)), audit_sink=sink
    )
    async with mcp_client(app) as session:
        await session.list_tools()
        result = await session.call_tool("legacy", {})
        assert result.isError
    (event,) = sink.events
    assert calls == [1] and event.status == "failed" and event.failure_stage == "protocol"
    assert "private-marker" not in str(event) + caplog.text + str(result)


@pytest.mark.asyncio
async def test_same_and_mixed_runs_keep_verified_identity_and_public_ids(mcp_client):
    from tests.support.access import SECRET, Permissions, application
    from tests.support.signing import signed_meta

    sink = Capture()
    app = application(Permissions(), audit_sink=sink)
    async with mcp_client(app) as session:

        async def invoke(i):
            meta = signed_meta(SECRET, app.title, subject=f"subject-{i % 3}")
            meta.update(
                {"app/run_id": "same" if i < 10 else f"run{i}", "app/invocation_id": f"I{i}"}
            )
            result = await session.call_tool("inspect_value", {"value": i}, meta=meta)
            return result.structuredContent["result_meta"]["request_id"]

        ids = await asyncio.gather(*(invoke(i) for i in range(30)))
    events = {event.request_id: event for event in sink.events}
    assert len(events) == len(set(ids)) == len(sink.events) == 30
    assert len({e.subject_ref for e in sink.events}) == 3
    for i, rid in enumerate(ids):
        event = events[rid]
        assert event.run_id == ("same" if i < 10 else f"run{i}")
        assert (
            event.invocation_id == f"I{i}" and event.subject_ref == events[ids[i % 3]].subject_ref
        )


@pytest.mark.asyncio
async def test_list_statistics_only_describe_final_result_and_rejections(mcp_client):
    from app.core.results.limits import result_size
    from app.extensions import QueryLimits, ToolResultPolicy
    from tests.test_result_processor import Item, Items, items_result

    def register(tools, context):
        @tools.tool(
            metadata=ToolMetadata(read_only=True),
            structured_output=True,
            result=ToolResultPolicy(query_limits=QueryLimits(2, "truncate"), max_output_bytes=1024),
        )
        def page(count: int) -> Items:
            """Return a bounded list."""
            return items_result(
                [Item(name="a" if count >= 0 else "a" * 2000) for _ in range(abs(count))]
            )

    sink = Capture()
    app = create_app(
        Settings(), business=BusinessApp((ModuleDefinition("sample", register),)), audit_sink=sink
    )
    async with mcp_client(app) as session:
        empty, trimmed, large = [await session.call_tool("page", {"count": i}) for i in (0, 4, -1)]
    a, b, c = sink.events
    assert a.output_bytes == result_size(empty) and a.item_count == 0 and a.truncated is False
    assert (
        b.output_bytes == result_size(trimmed)
        and b.item_count == 2
        and b.truncation_reason == "row_limit"
    )
    assert large.isError and c.output_bytes is None and c.execution_state == "completed"
    assert c.error_code == "OUTPUT_TOO_LARGE" and c.failure_stage == "output_processing"


@pytest.mark.asyncio
async def test_invalid_meta_is_discarded_independently_and_unknown_names_are_bounded(mcp_client):
    from prometheus_client import generate_latest

    from tests.support.observability import build

    sink = Capture()
    app = build(sink)
    async with mcp_client(app) as session:
        for bad in (1, False, "", "A" * 129, "bad\nmarker", {}, []):
            result = await session.call_tool(
                "probe", {"value": 1}, meta={"app/run_id": bad, "app/invocation_id": "I"}
            )
            assert not result.isError
        for i in range(12):
            assert (await session.call_tool(f"private-marker-{i}", {})).isError
    events = [e for e in sink.events if e.event_type == "tool.finished"]
    assert all(e.run_id is None and e.invocation_id == "I" for e in events[:7])
    text = generate_latest(app.state.metrics.registry).decode()
    assert 'correlation_invalid_total{field="run_id"} 7.0' in text
    assert 'tool_calls_total{module="unknown",status="failed",tool="unknown"} 12.0' in text
    assert "private-marker" not in text + str(sink.events)


@pytest.mark.asyncio
async def test_explicit_null_when_present_at_dispatch_is_invalid():
    # The official client's exclude_none normally omits nulls on the wire.
    from tests.support.access import sdk_request
    from tests.support.observability import build

    sink = Capture()
    app = build(sink)
    async with app.router.lifespan_context(app):
        with sdk_request(app, {"app/run_id": None}) as mcp:
            await mcp.call_tool("probe", {"value": 1})
    invalid, event = sink.events
    assert invalid.field == "run_id" and event.run_id is None


@pytest.mark.asyncio
async def test_cancelled_result_and_legacy_resource_failure_preserve_evidence():
    from mcp.server.fastmcp.exceptions import ToolError

    from app.extensions import CapabilityDisabledError, ToolResultPolicy
    from tests.support.access import Answer

    entered = asyncio.Event()

    def register(tools, context):
        @tools.tool(
            metadata=ToolMetadata(read_only=True), structured_output=True, result=ToolResultPolicy()
        )
        async def pending() -> Answer:
            """Cancel while a read is pending."""
            entered.set()
            await asyncio.Event().wait()
            raise AssertionError

        @tools.tool(metadata=ToolMetadata(read_only=True))
        def disabled() -> str:
            """Fail before dispatch."""
            raise CapabilityDisabledError("sample")

    sink = Capture()
    app = create_app(
        Settings(), business=BusinessApp((ModuleDefinition("sample", register),)), audit_sink=sink
    )
    async with app.router.lifespan_context(app):
        task = asyncio.create_task(app.state.mcp.call_tool("pending", {}))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(ToolError):
            await app.state.mcp.call_tool("disabled", {})
    cancelled, disabled = sink.events
    assert (cancelled.status, cancelled.execution_state) == ("cancelled", "unknown")
    assert (disabled.failure_stage, disabled.execution_state) == ("dependency", "not_sent")
