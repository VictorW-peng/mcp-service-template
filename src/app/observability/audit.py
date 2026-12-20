"""Bounded best-effort delivery, independent of tool return and execution."""

import asyncio
import inspect
import logging
import time
from concurrent.futures import Future
from contextlib import suppress
from contextvars import Context
from queue import Empty, Queue, ShutDown
from threading import Thread
from typing import Protocol

from app.observability.logging import audit_diagnostics, flush_diagnostics
from app.observability.metrics import AppMetrics
from app.observability.models import AuditEvent

MAX_EVENT_BYTES = 8192


class AuditSink(Protocol):
    async def write(self, event: AuditEvent) -> None: ...


class JsonLogAuditSink:
    """One daemon writer per active sink, never joined by asyncio or the executor."""

    def __init__(self):
        self._work: Queue[tuple[str, Future[None]]] = Queue(maxsize=1)
        self._pending: Future[None] | None = None
        self._writer: Thread | None = None

    @property
    def in_flight(self) -> bool:
        return self._pending is not None and self._pending.running()

    @property
    def cancelled_before_write(self) -> bool:
        return self._pending is not None and self._pending.cancelled()

    async def wait_idle(self) -> None:
        # A timeout cancels the asyncio waiter, not the running OS write.
        # Its delivery was already counted as unknown, including on late failure.
        if self._pending is not None:
            with suppress(Exception):
                await asyncio.wrap_future(self._pending)

    async def write(self, event: AuditEvent) -> None:
        if self._pending and not self._pending.done():
            raise RuntimeError("audit writer busy")
        if self._writer is None:
            writer = Thread(target=self._run, name="audit-stdout", daemon=True)
            writer.start()
            self._writer = writer
        line = event.model_dump_json()
        self._pending = Future()
        self._work.put_nowait((line, self._pending))
        try:
            await asyncio.wrap_future(self._pending)
        except asyncio.CancelledError:
            # The single producer cannot submit another line until this one returns.
            # If the writer already took it, set_running_or_notify_cancel handles the race.
            if self._pending.cancel():
                with suppress(Empty):
                    self._work.get_nowait()
                    self._work.task_done()
            raise

    def _run(self):
        while True:
            try:
                line, pending = self._work.get()
            except ShutDown:
                return
            try:
                if not pending.set_running_or_notify_cancel():
                    continue
                logging.getLogger("app.audit").info(line)
            except Exception:
                pending.set_exception(OSError("audit output failed"))
            else:
                pending.set_result(None)
            finally:
                self._work.task_done()

    def stop(self):
        # Shutdown wakes an idle writer without consuming a queue slot.
        self._work.shutdown()


class AuditRecorder:
    def __init__(self, sink: AuditSink, metrics: AppMetrics, capacity: int, drain: float):
        if not inspect.iscoroutinefunction(getattr(sink, "write", None)):
            raise ValueError("expected asynchronous audit sink")
        try:
            inspect.signature(sink.write).bind(object())
        except (TypeError, ValueError):
            raise ValueError("invalid audit sink signature") from None
        self.sink = sink
        self._stdout = sink if isinstance(sink, JsonLogAuditSink) else None
        self._cancelled_before_write = False
        self.metrics = metrics
        self.drain = drain
        self.queue: asyncio.Queue[AuditEvent] = asyncio.Queue(capacity)
        self.task: asyncio.Task | None = None
        self.closing = False
        self.last_warning: dict[str, float] = {}
        self.losses = 0
        self.unconfirmed = 0
        metrics.update("audit_queue_capacity", action="set", value=capacity)

    def start(self):
        self.task = asyncio.create_task(
            self._supervise(), context=Context(), name="audit-supervisor"
        )

    def _depth(self):
        self.metrics.update("audit_queue_size", action="set", value=self.queue.qsize())

    def _loss(self, reason, event_type=None):
        self.losses += 1
        if reason == "in_flight_unknown":
            self.unconfirmed += 1
        if event_type:
            self.metrics.update("audit_events_dropped_total", reason, event_type)
        else:
            self.metrics.update("audit_write_failures_total", reason)
        now = time.monotonic()
        if now - self.last_warning.get(reason, -60) >= 30:
            self.last_warning[reason] = now
            audit_diagnostics.warning("audit_loss %s", reason)

    def emit(self, event_type, build):
        try:
            event = build()
            if self.closing:
                self._loss("shutdown", event_type)
                return
            if len(event.model_dump_json().encode()) > MAX_EVENT_BYTES:
                self._loss("oversize", event_type)
                return
            self.queue.put_nowait(event)
            self._depth()
        except asyncio.QueueFull:
            self._loss("queue_full", event_type)
        except Exception:
            self._loss("invalid_event", event_type)

    async def _consume(self):
        while True:
            event = await self.queue.get()
            self._depth()
            try:
                async with asyncio.timeout(5):
                    await self.sink.write(event)
            except TimeoutError:
                if self._stdout is not None and self._stdout.in_flight:
                    self._loss("in_flight_unknown")
                    # Keep later events in the bounded queue until the writer is free.
                    # Cancellation here propagates without counting this event again.
                    await self._stdout.wait_idle()
                else:
                    self._loss("timeout")
            except asyncio.CancelledError:
                if (
                    self.closing
                    and self._stdout is not None
                    and self._stdout.cancelled_before_write
                ):
                    self._cancelled_before_write = True
                    self._loss("shutdown", event.event_type)
                else:
                    self._loss("in_flight_unknown")
                raise
            except Exception:
                self._loss("sink_error")
            finally:
                self.queue.task_done()

    async def _supervise(self):
        delay = 1
        while True:
            began = time.monotonic()
            self.metrics.update("audit_consumer_up", action="set")
            worker = asyncio.create_task(self._consume(), name="audit-consumer")
            try:
                await worker
            except asyncio.CancelledError:
                if self.closing or (self.task and self.task.cancelling()):
                    raise
            except Exception:
                audit_diagnostics.warning("audit_consumer_failed")
            finally:
                self.metrics.update("audit_consumer_up", action="set", value=0)
            if self.closing:
                return
            if time.monotonic() - began > 60:
                delay = 1
            await asyncio.sleep(delay)
            if self.closing:
                return
            self.metrics.update("audit_consumer_restarts_total")
            delay = min(30, delay * 2)

    async def close(self):
        self.closing = True
        previous = self.unconfirmed
        try:
            async with asyncio.timeout(self.drain):
                await self.queue.join()
        except TimeoutError:
            pass
        finally:
            if self.task:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
            if self._stdout is not None:
                # Report the writer at shutdown, even if it timed out before close.
                unknown = int(self._stdout.in_flight)
                self._stdout.stop()
            else:
                unknown = self.unconfirmed - previous
            remaining = self.queue.qsize() + int(self._cancelled_before_write)
            while not self.queue.empty():
                self._loss("shutdown", self.queue.get_nowait().event_type)
                self.queue.task_done()
            self._depth()
            if self.losses:
                audit_diagnostics.warning(
                    "audit_close pending=%d in_flight_unknown=%d losses_total=%d",
                    remaining,
                    unknown,
                    self.losses,
                )
                await flush_diagnostics()
