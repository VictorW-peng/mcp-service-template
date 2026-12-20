import asyncio

import pytest
from prometheus_client import generate_latest

from app.core.application import create_app
from app.core.config import Settings
from app.core.resources import AppResources
from app.extensions import BusinessApp
from app.observability.audit import AuditRecorder
from app.observability.metrics import AppMetrics
from app.observability.models import ToolStarted
from tests.support.observability import Capture, build, totals


def sample(app, name, **labels):
    return app.state.metrics.registry.get_sample_value("verify_" + name, labels)


@pytest.mark.asyncio
async def test_full_queue_drops_newest_and_accounts_shutdown_separately():
    busy = asyncio.Event()

    class Block:
        async def write(self, event):
            busy.set()
            await asyncio.Event().wait()

    app = build(
        Block(), observability_audit_queue_size=1, observability_audit_drain_timeout_seconds=1
    )
    async with app.router.lifespan_context(app):
        for i in range(1, 11):
            result = await app.state.mcp.call_tool("probe", {"value": i})
            assert not result.isError
            if i == 1:
                await asyncio.wait_for(busy.wait(), 1)
        assert sample(app, "audit_queue_size") == sample(app, "audit_queue_capacity") == 1
        assert (
            sample(
                app, "audit_events_dropped_total", reason="queue_full", event_type="tool.finished"
            )
            == 8
        )
    assert sample(app, "audit_queue_size") == sample(app, "audit_consumer_up") == 0
    assert (
        sample(app, "audit_events_dropped_total", reason="shutdown", event_type="tool.finished")
        == 1
    )
    assert sample(app, "audit_write_failures_total", reason="in_flight_unknown") == 1
    assert sample(app, "audit_consumer_restarts_total") == 0
    metrics = totals(generate_latest(app.state.metrics.registry).decode())
    assert (
        metrics["verify_tool_calls_total"]
        == metrics["verify_tool_call_duration_seconds_count"]
        == 10
    )
    assert metrics["verify_tool_calls_in_progress"] == 0


@pytest.mark.asyncio
async def test_consumer_restarts_and_recovers_after_individual_failures():
    class Faulty(Capture):
        async def write(self, event):
            self.events.append(event)
            if len(self.events) == 1:
                raise asyncio.CancelledError
            if len(self.events) == 2:
                raise TimeoutError
            if len(self.events) == 3:
                raise RuntimeError("private-marker")

    sink = Faulty()
    app = build(sink, observability_audit_include_start=True, observability_log_level="ERROR")
    async with app.router.lifespan_context(app):
        for _ in range(2):
            result = await app.state.mcp.call_tool("probe", {"value": 1})
            assert not result.isError
        await asyncio.wait_for(app.state.audit.queue.join(), 3)
        assert sample(app, "audit_consumer_restarts_total") == 1
        assert sample(app, "audit_consumer_up") == 1
    assert [e.event_type for e in sink.events] == ["tool.started", "tool.finished"] * 2
    for reason in ("sink_error", "timeout", "in_flight_unknown"):
        assert sample(app, "audit_write_failures_total", reason=reason) == 1
    assert sample(app, "tool_calls_total", module="sample", tool="probe", status="success") == 2


@pytest.mark.asyncio
async def test_invalid_and_oversized_events_do_not_enter_queue():
    metrics = AppMetrics("probe")
    audit = AuditRecorder(Capture(), metrics, 1, 1)
    audit.emit("tool.started", lambda: ToolStarted.model_validate({}))
    audit.emit("tool.started", lambda: ToolStarted.model_construct(tool_name="a" * 9000))
    assert audit.queue.empty()
    for reason in ("invalid_event", "oversize"):
        assert (
            metrics.registry.get_sample_value(
                "probe_audit_events_dropped_total", dict(reason=reason, event_type="tool.started")
            )
            == 1
        )


def test_resource_readiness_is_one_hot_and_does_not_probe():
    from fastapi.testclient import TestClient

    resources = AppResources()

    def fail():
        raise RuntimeError("private-marker")

    for name in ("disabled", "optional", "ready"):
        resources.register(
            name,
            enabled=name != "disabled",
            start=fail if name == "optional" else lambda: None,
            close=lambda: None,
            required=False,
        )
    app = create_app(
        Settings(observability_metrics_namespace="verify"),
        resources=resources,
        business=BusinessApp(),
    )
    with TestClient(app) as client:
        assert client.get("/health/readiness").status_code == 200
        assert "private-marker" not in client.get("/metrics").text
        assert sample(app, "service_ready") == 1
        for name, expected in (("disabled", "disabled"), ("optional", "error"), ("ready", "ready")):
            for state in ("disabled", "configured", "ready", "error"):
                assert sample(app, "resource_status", resource=name, state=state) == int(
                    state == expected
                )


@pytest.mark.asyncio
async def test_access_key_required_and_sensitive_values_never_fall_back(monkeypatch, caplog):
    from app.observability.redaction import AuditKey
    from tests.support.access import Permissions, application, request

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("OBSERVABILITY_METRICS_ENABLED", "false")
    with pytest.raises(ValueError, match="OBSERVABILITY_AUDIT_HMAC_SECRET"):
        application(Permissions())
    monkeypatch.setenv("OBSERVABILITY_AUDIT_HMAC_SECRET", "x" * 32)
    sink = Capture()
    app = application(Permissions(), audit_sink=sink)

    def broken(*args):
        raise ValueError("private-marker")

    monkeypatch.setattr(AuditKey, "references", broken)
    async with app.router.lifespan_context(app):
        with request(app, subject="private-marker") as mcp:
            assert not (await mcp.call_tool("inspect_value", {})).isError
    assert sink.events[0].subject_ref is None
    assert "private-marker" not in repr(sink.events) + caplog.text
    assert not list(app.state.metrics.registry.collect())


@pytest.mark.asyncio
async def test_faulty_collector_does_not_replace_execution_or_audit(monkeypatch):
    sink = Capture()
    app = build(sink)

    def broken(*args):
        raise RuntimeError("private-marker")

    monkeypatch.setattr(app.state.metrics.collectors["tool_calls_total"], "labels", broken)
    async with app.router.lifespan_context(app):
        assert not (await app.state.mcp.call_tool("probe", {"value": 1})).isError
    assert sink.events[0].status == "success"
    assert sample(app, "tool_calls_in_progress", module="sample", tool="probe") == 0


def test_hmac_domains_applications_and_rotations():
    from app.observability.redaction import AuditKey

    first = AuditKey(Settings(observability_audit_hmac_secret="x" * 32))
    second = AuditKey(
        Settings(observability_audit_hmac_secret="y" * 32, observability_audit_hmac_key_id="v2")
    )

    def refs(key, app):
        return key.references(app, "user", "subject", "operation")

    a = refs(first, "A")
    b = refs(first, "B")
    c = refs(second, "A")
    assert a == refs(first, "A") and len(set(a[1:3] + b[1:3] + c[1:3])) == 6
    assert a[-1] == "v1" and c[-1] == "v2" and refs(first, "bad\napp")[0] is None


def test_sink_must_support_async_write_and_correct_signature():
    class Sync:
        def write(self, event):
            raise AssertionError

    class Invalid:
        async def write(self):
            raise AssertionError

    for sink in (Sync(), Invalid()):
        with pytest.raises(ValueError, match="audit sink"):
            build(sink)


def test_verification_cli_never_echoes_unknown_arguments():
    import subprocess
    import sys
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "scripts/verify_observability.py"
    if not script.is_file():
        pytest.skip("development checkout only")
    for option in ("--stress", "--unknown"):
        p = subprocess.run(
            [sys.executable, str(script), option, "private-marker"], capture_output=True
        )
        assert p.returncode != 0 and b"private-marker" not in p.stderr + p.stdout


@pytest.mark.asyncio
async def test_rejection_diagnostic_budget_keeps_full_counts(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr("app.observability.observer.monotonic", lambda: 1.5)
    sink = Capture()
    app = build(sink)
    with TestClient(app) as client:
        for _ in range(15):
            assert client.post("/mcp", json={}).status_code == 401
    assert len(sink.events) == 10
    assert sample(app, "transport_rejections_total", reason="bearer") == 15


@pytest.mark.asyncio
async def test_fixed_clock_histogram_boundary_and_registry_isolation(monkeypatch):
    sink = Capture()
    app = build(sink)
    sibling = build(Capture())
    ticks = iter([1_000_000, 6_000_000])
    monkeypatch.setattr("app.observability.observer.perf_counter_ns", lambda: next(ticks))
    async with app.router.lifespan_context(app):
        await app.state.mcp.call_tool("probe", {"value": 1})
    assert sink.events[0].duration_ms == 5
    labels = dict(module="sample", tool="probe", status="success")
    assert sample(app, "tool_call_duration_seconds_bucket", le="0.005", **labels) == 1
    assert sample(app, "tool_call_duration_seconds_sum", **labels) == 0.005
    assert sample(sibling, "tool_calls_total", **labels) is None


@pytest.mark.asyncio
async def test_shutdown_after_failed_start_does_not_leave_a_consumer():
    from app.core.resources import AppResources
    from app.extensions import CapabilityStartupError

    def fail():
        raise RuntimeError("private-marker")

    resources = AppResources()
    resources.register("mandatory", enabled=True, required=True, start=fail, close=lambda: None)
    app = create_app(Settings(), resources=resources, business=BusinessApp())
    with pytest.raises(CapabilityStartupError):
        async with app.router.lifespan_context(app):
            pytest.fail("startup must fail")
    assert app.state.audit.task is None and not app.state.ready


@pytest.mark.asyncio
async def test_cancellation_after_dispatch_keeps_write_unknown():
    from app.extensions import record_write_dispatch
    from tests.support.access import Permissions, application, request

    entered = asyncio.Event()

    async def dispatch(value):
        record_write_dispatch()
        entered.set()
        await asyncio.Event().wait()

    sink = Capture()
    app = application(Permissions(), write=True, execute=dispatch, audit_sink=sink)
    async with app.router.lifespan_context(app):
        with request(app) as mcp:
            task = asyncio.create_task(mcp.call_tool("inspect_value", {}))
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    (event,) = sink.events
    assert event.status == event.execution_state == "unknown"
