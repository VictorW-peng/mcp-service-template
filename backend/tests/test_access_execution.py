"""Use the SDK invocation boundary to cancel at deterministic dispatch barriers."""

import asyncio
import threading

import pytest

from app.core.request_context import result_scope
from app.extensions import (
    BusinessError,
    CallRunner,
    ExecutionPolicy,
    ExecutionState,
    OperationConflictError,
    current_access_context,
    record_write_dispatch,
    record_write_outcome,
)
from tests.support.access import Permissions, application, error, request


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stage,expected",
    [("queue", "not_sent"), ("sent", "unknown"), ("done", "completed"), ("blocking", "unknown")],
)
async def test_cancel_preserves_dispatch_facts(stage, expected):
    from datetime import UTC, datetime

    from app.extensions import OperationReceipt
    from tests.support.access import SECRET, SOURCE, sdk_request
    from tests.support.signing import signed_meta

    runner = CallRunner(ExecutionPolicy(), max_concurrency=1, queue_timeout_ms=5000)
    gate = asyncio.Event()
    entered = asyncio.Event()
    released = threading.Event()
    loop = asyncio.get_running_loop()
    late = []
    late_errors = []

    async def operation():
        if stage == "done":
            record_write_outcome(ExecutionState.COMPLETED)
        entered.set()
        await gate.wait()

    def blocking():
        loop.call_soon_threadsafe(entered.set)
        if released.wait(5):
            assert result_scope.get() is None
            with pytest.raises(RuntimeError, match="no active access"):
                current_access_context()
            late.append("completed")
            try:
                record_write_outcome(ExecutionState.COMPLETED)
            except RuntimeError as exc:
                late_errors.append(str(exc))

    async def execute(_):
        if stage == "blocking":
            await runner.run_blocking(blocking, write=True)
        else:
            await runner.run_async(operation, write=True)

    class Provider(Permissions):
        source = SOURCE

        async def lookup(self, operation_id, *, principal):
            assert operation_id == "op" and principal.subject_id == "u1"
            return OperationReceipt(
                operation_id=operation_id, execution_state=late[0], recorded_at=datetime.now(UTC)
            )

    auth = Permissions()
    auth.scope = {"fields": ["one"]}
    from tests.support.observability import Capture

    sink = Capture()
    app = application(
        auth, write=True, execute=execute, provider=lambda _: Provider(), audit_sink=sink
    )
    meta = signed_meta(SECRET, app.title, tool="inspect_value", operation="op")
    facts = []
    app.state.mcp.observe_access = facts.append
    async with app.router.lifespan_context(app):
        blocker = None
        if stage == "queue":
            blocker = asyncio.create_task(runner.run_async(gate.wait))
            await asyncio.sleep(0)
        try:
            with sdk_request(app, meta) as mcp:
                task = asyncio.create_task(mcp.call_tool("inspect_value", {}))
                async with asyncio.timeout(2):
                    while not task.done() and not (runner.queued or entered.is_set()):
                        await asyncio.sleep(0)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert facts[0].execution_state.value == expected
                assert facts[0].failure_stage == "execution"
        finally:
            released.set()
            gate.set()
            if blocker:
                await blocker
            await runner.aclose()
        assert len(facts) == 1 and facts[0].execution_state.value == expected
        if stage == "blocking":
            assert late == ["completed"]
            assert late_errors == ["write outcome is final"]
            with sdk_request(app, meta) as mcp:
                error(await mcp.call_tool("inspect_value", {}), "CONFIRMATION_INVALID")
                receipt = await mcp.call_tool("get_operation_receipt", {"operation_id": "op"})
            assert receipt.structuredContent["receipt"]["execution_state"] == "completed"
            assert (
                facts[-1].receipt_found
                and facts[-1].receipt_execution_state is ExecutionState.COMPLETED
            )
            assert facts[0].execution_state is ExecutionState.UNKNOWN
            assert len(auth.calls) == 1

    # MCP-05 T64 / MCP-06 T38. A late worker cannot rewrite the invocation.
    event = sink.events[0]
    assert len({e.request_id for e in sink.events}) == len(sink.events) == len(facts)
    assert event.request_id == facts[0].request_id == auth.calls[0].request_id
    assert event.execution_state == expected
    assert event.status == ("unknown" if expected == "unknown" else "cancelled")
    assert event.failure_stage == "execution" and event.confirmation_status == "passed"
    assert all(e.event_type == "tool.finished" for e in sink.events)
    assert all(
        marker not in repr(sink.events)
        for marker in (
            SECRET,
            meta["app/delegation"],
            meta["app/confirmation"],
            "recorded_at",
            "args_digest",
        )
    )
    if stage == "queue":
        assert not entered.is_set()
    if stage == "blocking":
        _, replay, lookup = sink.events
        assert replay.status == "rejected" and replay.error_code == "CONFIRMATION_INVALID"
        assert lookup.status == "success" and lookup.receipt_execution_state == "completed"
        assert (
            lookup.operation_ref == event.operation_ref and lookup.subject_ref == event.subject_ref
        )
        assert lookup.request_id == receipt.structuredContent["result_meta"]["request_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phase,code,state",
    [
        ("prior", "OPERATION_CONFLICT", "not_sent"),
        ("sent", "INTERNAL_ERROR", "unknown"),
        ("rejected", "INTERNAL_ERROR", "rejected"),
        ("business", "BUSINESS_ERROR", "rejected"),
    ],
)
async def test_conflict_requires_explicit_signal_before_dispatch(phase, code, state):
    def execute(_):
        assert result_scope.get() == {"fields": ("one",)}
        if phase == "business":
            raise BusinessError(
                business_code="OPERATION_CONFLICT",
                public_message="业务拒绝。",
                execution_state=ExecutionState.REJECTED,
            )
        if phase != "prior":
            record_write_dispatch()
        if phase == "rejected":
            record_write_outcome(ExecutionState.REJECTED)
        raise OperationConflictError()

    auth = Permissions()
    auth.scope = {"fields": ["one"]}
    app = application(auth, write=True, execute=execute)
    with request(app) as mcp:
        result = await mcp.call_tool("inspect_value", {})
        error(result, code, state)
        assert result_scope.get() is None
        assert ("未知" in result.content[0].text) == (state == "unknown")
        error(await mcp.call_tool("inspect_value", {}), "CONFIRMATION_INVALID")
        with pytest.raises(RuntimeError):
            current_access_context()


@pytest.mark.asyncio
@pytest.mark.parametrize("skew", [0, 30])
async def test_one_time_window_includes_clock_skew_without_replay(monkeypatch, skew):
    from types import SimpleNamespace

    from app.core.access import credentials

    monkeypatch.setenv("MCP_ACCESS_CLOCK_SKEW_SECONDS", str(skew))
    now = 100
    monkeypatch.setattr(credentials, "time", SimpleNamespace(time=lambda: now))
    auth = Permissions()
    app = application(auth, write=True)

    def invoke(jti):
        return request(
            app,
            delegation={"iat": 90, "exp": 200},
            confirmation={"iat": 90, "exp": 101, "jti": jti},
        )

    with invoke("one") as mcp:
        assert not (await mcp.call_tool("inspect_value", {})).isError
    now = 101
    with invoke("one") as mcp:
        error(await mcp.call_tool("inspect_value", {}), "CONFIRMATION_INVALID")
    if skew:
        with invoke("two") as mcp:
            assert not (await mcp.call_tool("inspect_value", {})).isError
    now += skew
    with invoke("three") as mcp:
        error(await mcp.call_tool("inspect_value", {}), "CONFIRMATION_INVALID")


@pytest.mark.asyncio
async def test_output_scope_and_terminal_facts_preserve_completed():
    from app.extensions import DependencyError, DependencyErrorCode, OutputPolicy, ToolResultPolicy

    class Deny(OutputPolicy):
        def apply(self, result, context):
            assert context.scope == {"fields": ("one",)}
            raise DependencyError(
                DependencyErrorCode.QUERY_SCOPE_DENIED, ExecutionState.NOT_SENT, "无权执行该请求。"
            )

    auth = Permissions()
    auth.scope = {"fields": ["one"]}
    from app.extensions import build_result_meta
    from tests.support.access import SOURCE, Answer

    upstream = []

    def query(value):
        upstream.append(value)
        return Answer(value=value, result_meta=build_result_meta(sources=[SOURCE], data_time=None))

    app = application(auth, execute=query, result=ToolResultPolicy(output_policy=Deny()))
    facts = []
    app.state.mcp.observe_access = facts.append
    with request(app) as mcp:
        detail = error(await mcp.call_tool("inspect_value", {}), "ACCESS_DENIED", "completed")
    assert len(auth.calls) == 1
    assert upstream == [7]
    assert result_scope.get() is None
    assert facts[0].request_id == detail["request_id"] == auth.calls[0].request_id
    assert facts[0].code == "ACCESS_DENIED"
    assert facts[0].failure_stage == "output_processing"
    assert facts[0].execution_state is ExecutionState.COMPLETED
    assert "fields" not in repr(facts)
    with pytest.raises(RuntimeError):
        current_access_context()


@pytest.mark.asyncio
async def test_alternative_verifier_no_fallback_or_unnecessary_secret():
    from app.extensions import Principal, SubjectKind

    class Verifier:
        good = True

        async def verify(self, token):
            if not self.good:
                raise ValueError("private-marker")
            return Principal(SubjectKind.USER, "verified", "agent", frozenset({"read"}))

    auth = Permissions()
    verifier = Verifier()
    for kwargs in (dict(), dict(verifier=verifier, write=True)):
        with pytest.raises(ValueError, match="MCP_DELEGATION_SECRET"):
            application(auth, secret=None, **kwargs)
    app = application(auth, secret=None, verifier=verifier)
    with request(app) as mcp:
        assert not (await mcp.call_tool("inspect_value", {})).isError
    assert auth.calls[0].principal.subject_id == "verified"
    verifier.good = False
    app = application(auth, verifier=verifier)
    with request(app) as mcp:
        error(await mcp.call_tool("inspect_value", {}), "UNAUTHENTICATED")
    assert len(auth.calls) == 1


@pytest.mark.asyncio
async def test_wrong_confirmation_claims_are_never_accepted():
    auth = Permissions()
    app = application(auth, write=True)
    for claims in [
        {"typ": "delegation"},
        {"iss": "other"},
        {"aud": "other"},
        {"sub": "other"},
        {"app": "other"},
        {"decision": "no"},
        {"tool": "other"},
        {"jti": " "},
        {"exp": 2},
        {"iat": 0},
        {"exp": True},
    ]:
        with request(app, confirmation=claims) as mcp:
            error(await mcp.call_tool("inspect_value", {}), "CONFIRMATION_INVALID")
    with request(app, kind="service") as mcp:
        error(await mcp.call_tool("inspect_value", {}), "ACCESS_DENIED")
    assert not auth.calls


@pytest.mark.asyncio
async def test_duplicate_dispatch_does_not_leak_capacity():
    runner = CallRunner(ExecutionPolicy(), max_concurrency=1)

    async def duplicate(_):
        record_write_dispatch()
        await runner.run_blocking(lambda: None, write=True)

    app = application(Permissions(), write=True, execute=duplicate)
    with request(app) as mcp:
        error(await mcp.call_tool("inspect_value", {}), "INTERNAL_ERROR", "unknown")
    assert runner.active == 0
    await runner.aclose()


@pytest.mark.asyncio
async def test_cancel_async_authorization_before_sync_execution():
    started = asyncio.Event()

    class Slow(Permissions):
        async def authorize(self, context):
            started.set()
            await asyncio.Event().wait()

    from tests.support.observability import Capture

    auth = Slow()
    sink = Capture()
    app = application(auth, audit_sink=sink)
    async with app.router.lifespan_context(app):
        with request(app) as mcp:
            pending = asyncio.create_task(mcp.call_tool("inspect_value", {}))
            await asyncio.wait_for(started.wait(), 2)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
    assert not auth.calls
    (event,) = sink.events
    assert (event.status, event.execution_state) == ("cancelled", "not_sent")
    assert event.failure_stage == "authorization"
    assert event.authentication_status == "passed"
    assert event.authorization_status == "not_evaluated"
    assert event.error_code is None


@pytest.mark.asyncio
async def test_authorization_outcome_reflects_the_actual_decision():
    from tests.support.observability import Capture

    auth = Permissions()
    sink = Capture()
    app = application(auth, audit_sink=sink)
    async with app.router.lifespan_context(app):
        with request(app, scopes=()) as mcp:
            error(await mcp.call_tool("inspect_value", {}), "ACCESS_DENIED")
        with request(app) as mcp:
            auth.allowed = False
            error(await mcp.call_tool("inspect_value", {}), "ACCESS_DENIED")
            auth.allowed = "fail"
            error(await mcp.call_tool("inspect_value", {}), "INTERNAL_ERROR")
            auth.allowed = True
            assert not (await mcp.call_tool("inspect_value", {})).isError
    assert len(auth.calls) == 1
    assert [e.authorization_status for e in sink.events] == ["denied", "denied", "error", "passed"]


@pytest.mark.asyncio
async def test_concurrent_callers_and_background_tasks_lose_authority_on_exit():
    barrier = asyncio.Barrier(2)
    release = asyncio.Event()
    tasks = []

    async def background():
        await release.wait()
        assert result_scope.get() is None
        with pytest.raises(RuntimeError):
            current_access_context()

    async def execute(value):
        from app.extensions import build_result_meta
        from tests.support.access import SOURCE, Answer

        await barrier.wait()
        assert result_scope.get() == {"fields": ("one",)}
        assert current_access_context().principal.subject_id == f"subject-{value}"
        tasks.append(asyncio.create_task(background()))
        return Answer(value=value, result_meta=build_result_meta(sources=[SOURCE], data_time=None))

    auth = Permissions()
    auth.scope = {"fields": ["one"]}
    app = application(auth, execute=execute)

    async def invoke(value):
        with request(app, subject=f"subject-{value}") as mcp:
            result = await mcp.call_tool("inspect_value", {"value": value})
            assert result.structuredContent["value"] == value
        with pytest.raises(RuntimeError):
            current_access_context()

    await asyncio.wait_for(asyncio.gather(invoke(1), invoke(2)), 2)
    release.set()
    await asyncio.gather(*tasks)


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", [ExecutionState.COMPLETED, ExecutionState.REJECTED])
async def test_blocking_write_preserves_principal_and_outcome(outcome):
    from app.extensions import DependencyError, DependencyErrorCode, build_result_meta
    from tests.support.access import SOURCE, Answer

    runner = CallRunner(ExecutionPolicy(), blocking_max_workers=1)
    observed = []

    def operation():
        context = current_access_context()
        observed.append((context.principal.subject_id, context.operation_id))
        record_write_outcome(outcome)
        if outcome is ExecutionState.REJECTED:
            raise DependencyError(DependencyErrorCode.DEPENDENCY_REJECTED, outcome, "操作被拒绝。")
        return Answer(value=7, result_meta=build_result_meta(sources=[SOURCE], data_time=None))

    async def execute(_):
        return await runner.run_blocking(operation, write=True)

    app = application(Permissions(), write=True, execute=execute)
    facts = []
    app.state.mcp.observe_access = facts.append
    try:
        for subject in ("u1", "u2"):
            with request(app, subject=subject) as mcp:
                result = await mcp.call_tool("inspect_value", {})
            if outcome is ExecutionState.COMPLETED:
                assert not result.isError
                assert result.structuredContent["result_meta"]["request_id"] == facts[-1].request_id
            else:
                error(result, "DEPENDENCY_REJECTED", "rejected")
                assert facts[-1].failure_stage == "dependency"
            assert facts[-1].execution_state is outcome
        assert observed == [("u1", "op"), ("u2", "op")]
        with pytest.raises(RuntimeError, match="no active access"):
            await runner.run_blocking(current_access_context)
    finally:
        await runner.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stage,code,statuses,checks",
    [
        ("authentication", "UNAUTHENTICATED", ("denied", "not_evaluated", "not_evaluated"), 0),
        ("input_validation", "INVALID_ARGUMENT", ("passed", "not_evaluated", "not_evaluated"), 0),
        ("authorization", "ACCESS_DENIED", ("passed", "denied", "not_evaluated"), 1),
        ("authorization", "INTERNAL_ERROR", ("passed", "error", "not_evaluated"), 1),
        ("operation_validation", "INVALID_ARGUMENT", ("passed", "passed", "not_evaluated"), 1),
        ("confirmation", "CONFIRMATION_INVALID", ("passed", "passed", "denied"), 1),
    ],
)
async def test_preflight_facts_are_safe_and_stop_execution(stage, code, statuses, checks):
    from tests.support.access import SECRET, sdk_request
    from tests.support.signing import signed_meta

    auth = Permissions()
    attempts = []

    def execute(value):
        attempts.append(value)
        record_write_dispatch()

    app = application(auth, write=True, execute=execute)
    meta = signed_meta(
        SECRET,
        app.title,
        operation="operation-marker",
        tool="inspect_value",
        subject="subject-marker",
        confirmation={"jti": "proof-marker"},
    )
    args = {}
    if stage == "authentication":
        meta["app/delegation"] = "invalid-marker"
    elif stage == "input_validation":
        args["confirmed"] = True
    elif stage == "authorization":
        auth.allowed = "fail" if code == "INTERNAL_ERROR" else False
    elif stage == "operation_validation":
        del meta["app/operation_id"]
    else:
        meta["app/operation_id"] = "different"
    facts = []
    app.state.mcp.observe_access = facts.append
    with sdk_request(app, meta) as mcp:
        detail = error(await mcp.call_tool("inspect_value", args), code)
    (fact,) = facts
    assert fact.request_id == detail["request_id"]
    assert (fact.code, fact.failure_stage, fact.execution_state.value) == (code, stage, "not_sent")
    assert (
        fact.authentication_status,
        fact.authorization_status,
        fact.confirmation_status,
    ) == statuses
    assert (fact.subject_kind, fact.application_id) == (
        (None, None) if stage == "authentication" else ("user", "agent")
    )
    assert fact.receipt_found is fact.receipt_execution_state is None
    assert "marker" not in repr(fact) and SECRET not in repr(fact)
    assert len(auth.checks) == checks
    assert auth.calls == attempts == []
