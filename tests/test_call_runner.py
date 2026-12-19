import asyncio
from dataclasses import replace
import threading
import time

import pytest

from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.execution.policy import ExecutionPolicy
from app.core.execution.runner import CallRunner, ExecutionSupervisor


async def _until(predicate, *, limit=1000):
    for _ in range(limit):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition not reached")


@pytest.mark.asyncio
async def test_run_async_timeout_is_unknown_and_cancels_the_operation():
    runner = CallRunner(ExecutionPolicy(timeout_seconds=0.05))
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def operation():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    with pytest.raises(DependencyError) as error:
        await runner.run_async(operation)
    assert error.value.code is DependencyErrorCode.DEPENDENCY_TIMEOUT
    assert error.value.execution_state is ExecutionState.UNKNOWN
    assert started.is_set() and cancelled.is_set()
    assert runner.active == 0


@pytest.mark.asyncio
async def test_queue_is_bounded_and_an_unstarted_operation_is_not_constructed():
    policy = ExecutionPolicy(
        timeout_seconds=5, async_max_concurrency=1, queue_max_size=1, queue_timeout_ms=10_000
    )
    runner = CallRunner(policy)
    release = asyncio.Event()
    entered = asyncio.Event()
    started: list[int] = []

    async def hold(value):
        started.append(value)
        entered.set()
        await release.wait()
        return value

    first = asyncio.create_task(runner.run_async(lambda: hold(1)))
    await entered.wait()
    second = asyncio.create_task(runner.run_async(lambda: hold(2)))
    await _until(lambda: runner.queued == 1)
    with pytest.raises(DependencyError) as error:
        await runner.run_async(lambda: hold(3))
    assert error.value.code is DependencyErrorCode.CONCURRENCY_EXCEEDED
    assert error.value.execution_state is ExecutionState.NOT_SENT
    assert started == [1]
    release.set()
    assert await first == 1 and await second == 2
    assert runner.active == 0 and runner.queued == 0


@pytest.mark.asyncio
async def test_queue_timeout_is_not_sent_and_recovers_capacity():
    policy = ExecutionPolicy(
        timeout_seconds=2, async_max_concurrency=1, queue_max_size=1, queue_timeout_ms=20
    )
    runner = CallRunner(policy)
    release = asyncio.Event()
    entered = asyncio.Event()

    async def hold():
        entered.set()
        await release.wait()
        return "held"

    first = asyncio.create_task(runner.run_async(hold))
    await entered.wait()
    with pytest.raises(DependencyError) as error:
        await runner.run_async(lambda: asyncio.sleep(0, result="never"))
    assert error.value.code is DependencyErrorCode.CONCURRENCY_EXCEEDED
    assert error.value.execution_state is ExecutionState.NOT_SENT
    release.set()
    assert await first == "held"
    assert await runner.run_async(lambda: asyncio.sleep(0, result="next")) == "next"


@pytest.mark.asyncio
async def test_queue_wait_shares_the_callers_absolute_deadline():
    runner = CallRunner(
        ExecutionPolicy(
            timeout_seconds=5, async_max_concurrency=1, queue_max_size=10, queue_timeout_ms=10_000
        )
    )
    entered = asyncio.Event()
    stopped = asyncio.Event()

    async def hold():
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with runner.budget(0.05):
        first = asyncio.create_task(runner.run_async(hold))
        await entered.wait()
        with pytest.raises(DependencyError) as error:
            await runner.run_async(lambda: asyncio.sleep(0, result="later"))
        assert error.value.code is DependencyErrorCode.DEPENDENCY_TIMEOUT
        assert error.value.execution_state is ExecutionState.NOT_SENT
    results = await asyncio.gather(first, return_exceptions=True)
    assert isinstance(results[0], DependencyError)
    assert stopped.is_set() and runner.active == 0


@pytest.mark.asyncio
async def test_cancelling_a_queued_call_frees_its_waiting_place():
    runner = CallRunner(
        ExecutionPolicy(
            timeout_seconds=5, async_max_concurrency=1, queue_max_size=1, queue_timeout_ms=10_000
        )
    )
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold():
        entered.set()
        await release.wait()
        return "held"

    first = asyncio.create_task(runner.run_async(hold))
    await entered.wait()
    queued = asyncio.create_task(
        runner.run_async(lambda: asyncio.sleep(0, result="second"))
    )
    await _until(lambda: runner.queued == 1)
    queued.cancel()
    with pytest.raises(asyncio.CancelledError):
        await queued
    assert runner.queued == 0
    release.set()
    assert await first == "held"
    assert await runner.run_async(lambda: asyncio.sleep(0, result="third")) == "third"


@pytest.mark.asyncio
async def test_budget_scopes_nest_and_only_shorten():
    runner = CallRunner(ExecutionPolicy(timeout_seconds=5))
    outer = time.monotonic() + 5
    async with runner.budget(0.2) as first:
        assert first <= outer
        async with runner.budget(30) as second:
            assert second == first
        async with runner.budget(0.05) as third:
            assert third < first


@pytest.mark.asyncio
async def test_blocking_timeout_keeps_its_slot_until_the_thread_really_finishes():
    policy = ExecutionPolicy(
        timeout_seconds=0.1, blocking_max_workers=1, queue_max_size=0, queue_timeout_ms=0
    )
    runner = CallRunner(policy)
    release = threading.Event()
    started = threading.Event()

    def operation():
        started.set()
        release.wait(5)
        return "finished"

    call = asyncio.create_task(runner.run_blocking(operation))
    await asyncio.to_thread(started.wait, 2)
    with pytest.raises(DependencyError) as error:
        await call
    assert error.value.code is DependencyErrorCode.DEPENDENCY_TIMEOUT
    assert error.value.execution_state is ExecutionState.UNKNOWN
    assert runner.active == 1
    with pytest.raises(DependencyError) as full:
        await runner.run_blocking(lambda: "never")
    assert full.value.code is DependencyErrorCode.CONCURRENCY_EXCEEDED
    release.set()
    await asyncio.wait_for(runner.wait_idle(), 2)
    assert runner.active == 0
    assert await runner.run_blocking(lambda: "again") == "again"


@pytest.mark.asyncio
async def test_cancelled_blocking_wait_also_keeps_the_slot_until_completion():
    policy = ExecutionPolicy(timeout_seconds=2, blocking_max_workers=1, queue_max_size=0)
    runner = CallRunner(policy)
    release = threading.Event()
    started = threading.Event()

    def operation():
        started.set()
        release.wait(5)
        return "finished"

    call = asyncio.create_task(runner.run_blocking(operation))
    await asyncio.to_thread(started.wait, 2)
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    assert runner.active == 1
    release.set()
    await asyncio.wait_for(runner.wait_idle(), 2)
    assert runner.active == 0


@pytest.mark.asyncio
async def test_late_blocking_exception_is_consumed_without_double_release():
    loop = asyncio.get_running_loop()
    seen: list[dict] = []
    loop.set_exception_handler(lambda _loop, context: seen.append(context))
    runner = CallRunner(ExecutionPolicy(timeout_seconds=0.05, blocking_max_workers=1))
    release = threading.Event()
    started = threading.Event()

    def operation():
        started.set()
        release.wait(5)
        raise RuntimeError("late-private-detail")

    with pytest.raises(DependencyError):
        await runner.run_blocking(operation)
    assert runner.active == 1
    release.set()
    await asyncio.wait_for(runner.wait_idle(), 2)
    await asyncio.sleep(0)
    assert runner.active == 0
    assert not any("never retrieved" in str(item) for item in seen)


@pytest.mark.asyncio
async def test_supervisor_stops_admission_wakes_queue_and_cancels_after_shared_budget():
    supervisor = ExecutionSupervisor(shutdown_timeout_seconds=0.05)
    policy = replace(ExecutionPolicy(), _supervisor=supervisor)
    runner = CallRunner(policy, max_concurrency=1, queue_max_size=4)
    entered = asyncio.Event()
    stopped = asyncio.Event()

    async def hold():
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    active = asyncio.create_task(runner.run_async(hold))
    await entered.wait()
    queued = asyncio.create_task(runner.run_async(lambda: "never"))
    await _until(lambda: runner.queued == 1)
    began = time.monotonic()
    await supervisor.shutdown()
    elapsed = time.monotonic() - began
    assert 0.04 <= elapsed < 0.5
    with pytest.raises(DependencyError) as queued_error:
        await queued
    assert queued_error.value.code is DependencyErrorCode.DEPENDENCY_UNAVAILABLE
    assert queued_error.value.execution_state is ExecutionState.NOT_SENT
    result = await asyncio.gather(active, return_exceptions=True)
    assert isinstance(result[0], asyncio.CancelledError)
    assert stopped.is_set()
    with pytest.raises(DependencyError) as closed_error:
        await runner.run_async(lambda: asyncio.sleep(0, result="after"))
    assert closed_error.value.execution_state is ExecutionState.NOT_SENT
    await supervisor.shutdown()


@pytest.mark.asyncio
async def test_supervisor_returns_early_when_all_calls_finish():
    supervisor = ExecutionSupervisor(shutdown_timeout_seconds=1)
    policy = replace(ExecutionPolicy(), _supervisor=supervisor)
    runner = CallRunner(policy)
    task = asyncio.create_task(runner.run_async(lambda: asyncio.sleep(0.01, result="ok")))
    assert await task == "ok"
    before = time.monotonic()
    await supervisor.shutdown()
    assert time.monotonic() - before < 0.5
    assert runner.admission_closed


@pytest.mark.asyncio
async def test_supervisor_shares_one_absolute_deadline_across_runners():
    supervisor = ExecutionSupervisor(shutdown_timeout_seconds=0.05)
    policy = replace(ExecutionPolicy(), _supervisor=supervisor)
    first, second = CallRunner(policy, "first"), CallRunner(policy, "second")
    entered = [asyncio.Event(), asyncio.Event()]

    async def hold(index):
        entered[index].set()
        await asyncio.Event().wait()

    tasks = [
        asyncio.create_task(first.run_async(lambda: hold(0))),
        asyncio.create_task(second.run_async(lambda: hold(1))),
    ]
    await entered[0].wait()
    await entered[1].wait()
    begin = time.monotonic()
    await supervisor.shutdown()
    elapsed = time.monotonic() - begin
    assert 0.04 <= elapsed < 0.3
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert all(isinstance(result, asyncio.CancelledError) for result in results)
    assert first.active == 0 and second.active == 0


@pytest.mark.asyncio
async def test_budget_scope_cannot_extend_past_the_runner_policy():
    runner = CallRunner(ExecutionPolicy(timeout_seconds=0.05))
    before = time.monotonic()
    async with runner.budget(3600) as deadline:
        assert deadline < before + 0.2
    assert await runner.run_async(lambda: asyncio.sleep(0, result="ok")) == "ok"


@pytest.mark.asyncio
async def test_capacity_is_shared_within_a_runner_and_isolated_between_resources():
    policy = ExecutionPolicy(
        timeout_seconds=1, async_max_concurrency=1, queue_max_size=0, queue_timeout_ms=0
    )
    shared, other = CallRunner(policy, "shared"), CallRunner(policy, "other")
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold():
        entered.set()
        await release.wait()
        return "held"

    task = asyncio.create_task(shared.run_async(hold))
    await entered.wait()
    with pytest.raises(DependencyError) as error:
        await shared.run_async(lambda: asyncio.sleep(0, result="queued"))
    assert error.value.code is DependencyErrorCode.CONCURRENCY_EXCEEDED
    assert await other.run_async(lambda: asyncio.sleep(0, result="other")) == "other"
    release.set()
    assert await task == "held"


@pytest.mark.asyncio
async def test_finish_with_defers_cleanup_without_waiting_for_a_late_thread():
    runner = CallRunner(ExecutionPolicy(timeout_seconds=0.05, blocking_max_workers=1))
    started = threading.Event()
    release = threading.Event()
    cleanup = asyncio.Event()

    def blocked():
        started.set()
        release.wait(5)
        return "finished"

    call = asyncio.create_task(runner.run_blocking(blocked))
    await asyncio.to_thread(started.wait, 2)
    with pytest.raises(DependencyError):
        await call
    assert runner.active == 1

    async def finalize():
        cleanup.set()

    await asyncio.wait_for(runner.finish_with(finalize), timeout=0.2)
    assert not cleanup.is_set()
    release.set()
    await asyncio.wait_for(cleanup.wait(), 2)
    await asyncio.wait_for(runner.aclose(), 2)
    assert runner.active == 0
