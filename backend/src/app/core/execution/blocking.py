"""A bounded thread pool whose active work outlives a cancelled wait."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
import threading
from typing import TypeVar

from app.core.execution.policy import MAX_BLOCKING_WORKERS

T = TypeVar("T")


class BlockingExecutor:
    """Own a fixed number of worker threads for blocking SDK calls."""

    def __init__(self, max_workers: int = 4, *, name: str = "blocking") -> None:
        if isinstance(max_workers, bool) or not isinstance(max_workers, int):
            raise ValueError("max_workers must be an integer")
        if not 1 <= max_workers <= MAX_BLOCKING_WORKERS:
            raise ValueError(f"max_workers must be between 1 and {MAX_BLOCKING_WORKERS}")
        self._max_workers = max_workers
        self._name = name
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix=name)
        self._lock = threading.Lock()
        self._pending = 0
        self._closed = False
        self._idle_waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Future[None]]] = []

    @property
    def max_workers(self) -> int:
        return self._max_workers

    @property
    def pending(self) -> int:
        with self._lock:
            return self._pending

    def submit(self, operation: Callable[[], T]) -> Future[T]:
        with self._lock:
            if self._closed:
                raise RuntimeError("blocking executor is closed")
            self._pending += 1
        try:
            # One snapshot per submission, restored before this worker is reused.
            return self._pool.submit(copy_context().run, self._run, operation)
        except BaseException:
            self._work_finished()
            raise

    def _run(self, operation: Callable[[], T]) -> T:
        try:
            return operation()
        finally:
            self._work_finished()

    def _work_finished(self) -> None:
        with self._lock:
            self._pending -= 1
            waiters = []
            if self._pending == 0:
                waiters = self._idle_waiters
                self._idle_waiters = []
        for loop, waiter in waiters:
            try:
                loop.call_soon_threadsafe(self._resolve, waiter)
            except RuntimeError:
                # The caller loop is gone; no asyncio callback may be relied on.
                pass

    @staticmethod
    def _resolve(waiter: asyncio.Future[None]) -> None:
        if not waiter.done():
            waiter.set_result(None)

    async def wait_idle(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            with self._lock:
                if self._pending == 0:
                    return
                waiter = loop.create_future()
                self._idle_waiters.append((loop, waiter))
            try:
                await waiter
            except asyncio.CancelledError:
                with self._lock:
                    self._idle_waiters = [item for item in self._idle_waiters if item[1] is not waiter]
                raise

    def shutdown(self, *, cancel_futures: bool = True) -> None:
        """Stop accepting work without blocking the event loop on a running call."""
        with self._lock:
            self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=cancel_futures)

    async def aclose(self) -> None:
        """Refuse new work, wait for real completion, then stop the pool."""
        with self._lock:
            self._closed = True
        await self.wait_idle()
        self._pool.shutdown(wait=False)

    def __repr__(self) -> str:
        return f"BlockingExecutor(max_workers={self._max_workers}, pending={self.pending})"
