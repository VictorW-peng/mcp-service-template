"""Single-call budgets, bounded resource queues, and coordinated shutdown."""

from __future__ import annotations

import asyncio
from collections import deque
from contextvars import ContextVar, Token
from dataclasses import dataclass
import inspect
import math
import time
from typing import Any, Awaitable, Callable, TypeVar

from app.core.execution.evidence import active_write, record_write_dispatch
from app.core.execution.blocking import BlockingExecutor, MAX_BLOCKING_WORKERS
from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.execution.policy import ExecutionPolicy

T = TypeVar("T")

_deadline: ContextVar[float | None] = ContextVar("mcp_execution_deadline", default=None)


def current_deadline() -> float | None:
    """The active monotonic deadline shared by nested runner calls."""
    return _deadline.get()


def remaining_seconds() -> float | None:
    deadline = _deadline.get()
    if deadline is None:
        return None
    return max(0.0, deadline - time.monotonic())


def _timeout_error(not_sent: bool) -> DependencyError:
    if not_sent:
        return DependencyError(
            DependencyErrorCode.DEPENDENCY_TIMEOUT,
            ExecutionState.NOT_SENT,
            "依赖调用超出执行时限，未发送上游请求。",
        )
    return DependencyError(
        DependencyErrorCode.DEPENDENCY_TIMEOUT,
        ExecutionState.UNKNOWN,
        "依赖调用超出执行时限，无法确认上游执行结果。",
    )


def _concurrency_error() -> DependencyError:
    return DependencyError(
        DependencyErrorCode.CONCURRENCY_EXCEEDED,
        ExecutionState.NOT_SENT,
        "依赖并发额度已满或排队超时，未发送上游请求。",
    )


def _shutdown_error() -> DependencyError:
    return DependencyError(
        DependencyErrorCode.DEPENDENCY_UNAVAILABLE,
        ExecutionState.NOT_SENT,
        "服务正在关闭，未发送上游请求。",
    )


class _BudgetScope:
    """Nestable scope; a new scope may shorten but never extend a live deadline."""

    def __init__(self, default_seconds: float, timeout_seconds: float | None) -> None:
        self._default_seconds = default_seconds
        self._timeout_seconds = timeout_seconds
        self._token: Token[float | None] | None = None

    def _value(self) -> float:
        if self._timeout_seconds is None:
            return self._default_seconds
        value = self._timeout_seconds
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("timeout_seconds must be a finite number")
        if not math.isfinite(value) or value <= 0:
            raise ValueError("timeout_seconds must be a finite positive number")
        return min(float(value), self._default_seconds)

    def __enter__(self) -> float:
        now = time.monotonic()
        candidate = now + self._value()
        current = _deadline.get()
        deadline = candidate if current is None else min(current, candidate)
        self._token = _deadline.set(deadline)
        return deadline

    def __exit__(self, *exc_info: object) -> None:
        if self._token is not None:
            _deadline.reset(self._token)
            self._token = None

    async def __aenter__(self) -> float:
        return self.__enter__()

    async def __aexit__(self, *exc_info: object) -> None:
        self.__exit__(*exc_info)


@dataclass
class _Waiter:
    future: asyncio.Future[None]
    blocking: bool
    granted: bool = False


class CallRunner:
    """Admission queue and deadline boundary for one resource's calls."""

    def __init__(
        self,
        policy: ExecutionPolicy,
        name: str = "call",
        *,
        max_concurrency: int | None = None,
        queue_max_size: int | None = None,
        queue_timeout_ms: int | None = None,
        blocking_max_workers: int | None = None,
    ) -> None:
        if not isinstance(policy, ExecutionPolicy):
            raise TypeError("policy must be an ExecutionPolicy")
        self.policy = policy
        self.name = name
        self._max_concurrency = self._check_int("max_concurrency", max_concurrency, 1, 100)
        self._queue_max_size = self._check_int("queue_max_size", queue_max_size, 0, None)
        self._queue_timeout_ms = self._check_int("queue_timeout_ms", queue_timeout_ms, 0, None)
        self._blocking_max_workers = self._check_int(
            "blocking_max_workers", blocking_max_workers, 1, MAX_BLOCKING_WORKERS
        )
        self._active = 0
        self._waiters: deque[_Waiter] = deque()
        self._idle_waiters: list[asyncio.Future[None]] = []
        self._idle_callbacks: list[Callable[[], Awaitable[None] | None]] = []
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._admission_closed = False
        self._finish_requested = False
        self._async_tasks: set[asyncio.Task[Any]] = set()
        self._blocking: BlockingExecutor | None = None
        self._closed = False
        supervisor = getattr(policy, "_supervisor", None)
        if supervisor is not None:
            supervisor.attach(self)

    @staticmethod
    def _check_int(name: str, value: int | None, minimum: int, maximum: int | None):
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer")
        if value < minimum or (maximum is not None and value > maximum):
            raise ValueError(f"{name} is outside its allowed range")
        return value

    @property
    def active(self) -> int:
        return self._active

    @property
    def queued(self) -> int:
        return len(self._waiters)

    @property
    def admission_closed(self) -> bool:
        return self._admission_closed

    def _limit_for(self, blocking: bool) -> int:
        if self._max_concurrency is not None:
            return self._max_concurrency
        if blocking:
            return self._blocking_max_workers or self.policy.blocking_max_workers
        return self.policy.async_max_concurrency

    def _queue_size(self) -> int:
        if self._queue_max_size is not None:
            return self._queue_max_size
        return self.policy.queue_max_size

    def _queue_timeout_seconds(self) -> float:
        value = self._queue_timeout_ms
        if value is None:
            value = self.policy.queue_timeout_ms
        return value / 1000.0

    def _blocking_worker_count(self) -> int:
        requested = self._blocking_max_workers
        if requested is None:
            requested = self.policy.blocking_max_workers
        return min(requested, self._limit_for(True))

    def budget(self, timeout_seconds: float | None = None) -> _BudgetScope:
        """Share one absolute deadline across several runner calls."""
        return _BudgetScope(self.policy.timeout_seconds, timeout_seconds)

    def _begin_budget(self) -> tuple[Token[float | None] | None, float]:
        current = _deadline.get()
        if current is not None:
            return None, current
        deadline = time.monotonic() + self.policy.timeout_seconds
        return _deadline.set(deadline), deadline

    def _can_admit(self, blocking: bool) -> bool:
        return self._active < self._limit_for(blocking)

    async def _acquire(self, blocking: bool) -> None:
        if self._admission_closed:
            raise _shutdown_error()
        deadline = _deadline.get()
        now = time.monotonic()
        if deadline is not None and now >= deadline:
            raise _timeout_error(not_sent=True)
        if self._can_admit(blocking):
            self._active += 1
            return
        queue_until = now + self._queue_timeout_seconds()
        if self._queue_timeout_seconds() <= 0 or len(self._waiters) >= self._queue_size():
            raise _concurrency_error()
        waiter = _Waiter(asyncio.get_running_loop().create_future(), blocking)
        self._waiters.append(waiter)
        wait_seconds = queue_until - now
        if deadline is not None:
            wait_seconds = min(wait_seconds, max(0.0, deadline - now))
        try:
            await asyncio.wait({waiter.future}, timeout=wait_seconds)
        except asyncio.CancelledError:
            if waiter.granted:
                self._release_capacity()
            else:
                self._remove_waiter(waiter)
            raise
        if waiter.granted:
            if self._admission_closed:
                self._release_capacity()
                raise _shutdown_error()
            if deadline is not None and time.monotonic() >= deadline:
                self._release_capacity()
                raise _timeout_error(not_sent=True)
            return
        self._remove_waiter(waiter)
        if self._admission_closed:
            raise _shutdown_error()
        if deadline is not None and deadline <= queue_until:
            raise _timeout_error(not_sent=True)
        raise _concurrency_error()

    def _remove_waiter(self, waiter: _Waiter) -> None:
        try:
            self._waiters.remove(waiter)
        except ValueError:
            pass
        if self._active == 0 and not self._waiters:
            self._notify_idle()

    def _grant_waiters(self) -> None:
        while self._waiters and self._can_admit(self._waiters[0].blocking):
            waiter = self._waiters.popleft()
            if waiter.future.done():
                continue
            waiter.granted = True
            self._active += 1
            waiter.future.set_result(None)

    def _release_capacity(self) -> None:
        if self._active <= 0:
            raise RuntimeError("capacity released without an active call")
        self._active -= 1
        self._grant_waiters()
        if self._active == 0 and not self._waiters:
            self._notify_idle()

    def _notify_idle(self) -> None:
        waiters, self._idle_waiters = self._idle_waiters, []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(None)
        callbacks, self._idle_callbacks = self._idle_callbacks, []
        for callback in callbacks:
            self._schedule_callback(callback)

    def _schedule_callback(self, callback: Callable[[], Awaitable[None] | None]) -> None:
        try:
            result = callback()
        except Exception:
            return
        if not inspect.isawaitable(result):
            return
        task = asyncio.ensure_future(result)
        self._background_tasks.add(task)

        def settle(done: asyncio.Task[Any]) -> None:
            self._background_tasks.discard(done)
            try:
                done.exception()
            except BaseException:
                pass

        task.add_done_callback(settle)

    def when_idle(self, callback: Callable[[], Awaitable[None] | None]) -> None:
        """Run a finalizer once when no active call remains."""
        if self._active == 0 and not self._waiters:
            self._schedule_callback(callback)
        else:
            self._idle_callbacks.append(callback)

    async def finish_with(self, finalizer: Callable[[], Awaitable[None] | None]) -> None:
        """Stop admission; finalize now, or defer until the last real call ends."""
        if self._finish_requested:
            return
        self._finish_requested = True
        self.stop_admission()
        if self._active == 0:
            result = finalizer()
            if inspect.isawaitable(result):
                await result
        else:
            self.when_idle(finalizer)

    async def wait_idle(self) -> None:
        while self._active or self._waiters:
            waiter = asyncio.get_running_loop().create_future()
            self._idle_waiters.append(waiter)
            try:
                await waiter
            except asyncio.CancelledError:
                try:
                    self._idle_waiters.remove(waiter)
                except ValueError:
                    pass
                raise

    def stop_admission(self) -> None:
        """Reject new calls and wake queued callers without granting a slot."""
        if self._admission_closed:
            return
        self._admission_closed = True
        pending, self._waiters = list(self._waiters), deque()
        for waiter in pending:
            if not waiter.future.done():
                waiter.future.set_result(None)
        if self._active == 0:
            self._notify_idle()

    def cancel_active_async(self) -> list[asyncio.Task[Any]]:
        tasks = [task for task in list(self._async_tasks) if not task.done()]
        for task in tasks:
            task.cancel()
        return tasks

    async def aclose(self, timeout_seconds: float | None = None) -> None:
        """Stop admission, wait for real completion, and close the worker pool."""
        self.stop_admission()
        if timeout_seconds is None:
            await self.wait_idle()
        else:
            await asyncio.wait_for(self.wait_idle(), timeout_seconds)
        if self._blocking is not None:
            await self._blocking.aclose()
        self._closed = True

    async def _admit(self, blocking: bool, write: bool) -> None:
        evidence = active_write() if write else None
        try:
            await self._acquire(blocking)
        except asyncio.CancelledError:
            if evidence is not None:
                evidence.cancelled_before_dispatch = True
            raise

    async def run_async(self, operation: Callable[[], Awaitable[T] | T], *, write: bool = False) -> T:
        """Create and await the operation only after a concurrency slot is won."""
        token, deadline = self._begin_budget()
        try:
            await self._admit(False, write)
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _timeout_error(not_sent=True)
                if write:
                    record_write_dispatch()
                result = operation()
                if not inspect.isawaitable(result):
                    return result
                task = asyncio.ensure_future(result)
                self._async_tasks.add(task)
                try:
                    done, _ = await asyncio.wait({task}, timeout=remaining)
                    if task not in done:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                        raise _timeout_error(not_sent=False)
                    return task.result()
                except asyncio.CancelledError:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    raise
                finally:
                    self._async_tasks.discard(task)
            finally:
                self._release_capacity()
        finally:
            if token is not None:
                _deadline.reset(token)

    async def run_blocking(self, operation: Callable[[], T], *, write: bool = False) -> T:
        """Run a blocking call on a bounded thread; late work still owns its slot."""
        token, deadline = self._begin_budget()
        try:
            await self._admit(True, write)
            state: dict[str, Any] = {
                "abandoned": False,
                "released": False,
            }

            def release() -> None:
                if not state["released"]:
                    state["released"] = True
                    self._release_capacity()

            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _timeout_error(not_sent=True)
                if self._blocking is None:
                    self._blocking = BlockingExecutor(
                        self._blocking_worker_count(), name=f"{self.name}-blocking"
                    )
                if write:
                    record_write_dispatch()
                future = self._blocking.submit(operation)
                loop = asyncio.get_running_loop()
                event = asyncio.Event()

                def finish() -> None:
                    event.set()
                    if state["abandoned"]:
                        release()

                def done_callback(done) -> None:
                    try:
                        loop.call_soon_threadsafe(finish)
                    except RuntimeError:
                        # The loop closed while the worker thread was still running.
                        if state["abandoned"] and not state["released"]:
                            state["released"] = True
                            self._active = max(0, self._active - 1)

                future.add_done_callback(done_callback)
                try:
                    await asyncio.wait_for(event.wait(), timeout=remaining)
                except TimeoutError:
                    state["abandoned"] = True
                    cancelled = future.cancel()
                    if cancelled:
                        release()
                        raise _timeout_error(not_sent=True) from None
                    raise _timeout_error(not_sent=False) from None
                except asyncio.CancelledError:
                    state["abandoned"] = True
                    if future.cancel():
                        release()
                    raise
                return future.result()
            finally:
                if not state["abandoned"] and not state["released"]:
                    release()
        finally:
            if token is not None:
                _deadline.reset(token)


class ExecutionSupervisor:
    """One shared absolute shutdown budget across all registered runners."""

    def __init__(self, shutdown_timeout_seconds: float = 15.0) -> None:
        if (
            isinstance(shutdown_timeout_seconds, bool)
            or not isinstance(shutdown_timeout_seconds, (int, float))
            or not math.isfinite(shutdown_timeout_seconds)
            or shutdown_timeout_seconds <= 0
        ):
            raise ValueError("shutdown_timeout_seconds must be a finite positive number")
        self.shutdown_timeout_seconds = float(shutdown_timeout_seconds)
        self._runners: list[CallRunner] = []
        self._stopping = False
        self._finished = False

    def attach(self, runner: CallRunner) -> None:
        if runner not in self._runners:
            self._runners.append(runner)
        if self._stopping:
            runner.stop_admission()

    @property
    def runners(self) -> tuple[CallRunner, ...]:
        return tuple(self._runners)

    async def shutdown(self, timeout_seconds: float | None = None) -> None:
        if self._finished:
            return
        if self._stopping:
            return
        self._stopping = True
        runners = list(self._runners)
        for runner in runners:
            runner.stop_admission()
        if not runners:
            self._finished = True
            return
        timeout = self.shutdown_timeout_seconds if timeout_seconds is None else timeout_seconds
        waiters = [asyncio.create_task(runner.wait_idle()) for runner in runners]
        pending: set[asyncio.Task[Any]] = set()
        try:
            _, pending = await asyncio.wait(waiters, timeout=timeout)
        finally:
            for waiter in waiters:
                if not waiter.done():
                    waiter.cancel()
            if waiters:
                await asyncio.gather(*waiters, return_exceptions=True)
        if pending:
            cancelled: list[asyncio.Task[Any]] = []
            for runner in runners:
                cancelled.extend(runner.cancel_active_async())
            if cancelled:
                await asyncio.gather(*cancelled, return_exceptions=True)
            await asyncio.sleep(0)
        self._finished = True
