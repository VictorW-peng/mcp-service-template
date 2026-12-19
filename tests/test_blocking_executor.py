import asyncio
import threading

import pytest

from app.core.execution.blocking import BlockingExecutor


def test_blocking_executor_validates_bounds():
    for value in (0, 33, True, "2"):
        with pytest.raises(ValueError):
            BlockingExecutor(value)
    executor = BlockingExecutor(2)
    executor.shutdown()


def test_blocking_executor_never_starts_more_than_its_worker_limit():
    executor = BlockingExecutor(2)
    lock = threading.Lock()
    running = 0
    peak = 0
    release = threading.Event()
    started = threading.Event()

    def work():
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
            started.set()
        release.wait(5)
        with lock:
            running -= 1

    futures = [executor.submit(work) for _ in range(5)]
    assert started.wait(2)
    # Give any accidental extra worker time to start, then observe the limit.
    threading.Event().wait(0.05)
    assert peak == 2
    assert executor.pending == 5
    release.set()
    for future in futures:
        future.result(timeout=2)
    assert executor.pending == 0
    executor.shutdown()


@pytest.mark.asyncio
async def test_wait_idle_and_aclose_do_not_block_the_event_loop():
    executor = BlockingExecutor(1)
    release = threading.Event()
    started = threading.Event()

    def work():
        started.set()
        release.wait(5)
        return "done"

    future = executor.submit(work)
    await asyncio.to_thread(started.wait, 2)
    waited = asyncio.create_task(executor.wait_idle())
    await asyncio.sleep(0.01)
    assert not waited.done()
    release.set()
    await asyncio.wait_for(waited, 2)
    assert future.result(timeout=2) == "done"
    await executor.aclose()
    with pytest.raises(RuntimeError):
        executor.submit(lambda: None)
