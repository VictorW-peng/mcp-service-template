"""Install process-wide redaction before handlers can render third-party payloads."""

import asyncio
import json
import logging
import os
import sys
from collections import deque
from datetime import UTC, datetime
from threading import Lock, Thread

_CODES = {
    "audit_redaction_failed",
    "temporary_audit_key_changes_on_restart",
    "audit_consumer_failed",
    "metrics_update_failed",
    "observation_failed",
    "Access observation unavailable",
}
_LOSSES = {
    "queue_full",
    "oversize",
    "invalid_event",
    "shutdown",
    "sink_error",
    "timeout",
    "in_flight_unknown",
}


def _safe_message(record):
    message, args = record.msg, record.args
    if type(message) is str and message in _CODES and not args:
        return message
    if isinstance(args, tuple):
        if (
            message == "audit_loss %s"
            and len(args) == 1
            and type(args[0]) is str
            and args[0] in _LOSSES
        ):
            return record.getMessage()
        if (
            message == "audit_close pending=%d in_flight_unknown=%d losses_total=%d"
            and len(args) == 3
            and all(type(n) is int for n in args)
        ):
            return record.getMessage()
    return "framework_diagnostic_suppressed"


def _install_record_factory():
    current = logging.getLogRecordFactory()
    if getattr(current, "_mcp_result_safe", False):
        return

    def safe_factory(*args, **kwargs):
        record = current(*args, **kwargs)
        if record.name.startswith(
            ("app.runtime", "app.security", "app.resources", "app.access", "app.result_tools")
        ):
            record.msg = _safe_message(record)
            record.args = ()
            record.exc_info = record.exc_text = record.stack_info = None
        elif record.name == "root" or record.name.startswith(
            ("mcp", "httpx", "httpcore", "uvicorn", "asyncio", "v2.nacos")
        ):
            record.msg = "MCP SDK diagnostic suppressed to avoid leaking request data."
            record.args = ()
            record.exc_info = record.exc_text = record.stack_info = None
        return record

    setattr(safe_factory, "_mcp_result_safe", True)
    logging.setLogRecordFactory(safe_factory)


class _Formatter(logging.Formatter):
    def __init__(self, as_json):
        super().__init__()
        self.as_json = as_json

    def format(self, record):
        timestamp = datetime.now(UTC).isoformat(timespec="milliseconds")
        message = record.getMessage()
        if self.as_json:
            return json.dumps(
                dict(
                    timestamp=timestamp, level=record.levelname, logger=record.name, message=message
                )
            )
        return f"{timestamp} {record.levelname} {record.name} {message!r}"


_stdout_lock = Lock()


def _write_line(stream, line):
    if stream is sys.__stdout__ or stream is sys.__stderr__:
        # A blocked OS pipe must not hold TextIOWrapper's lock at interpreter exit.
        data = memoryview((line + "\n").encode("utf-8"))
        while data:
            written = os.write(stream.fileno(), data)
            if not written:
                raise OSError("log stream closed")
            data = data[written:]
    else:
        stream.write(line + "\n")
        stream.flush()


class _RuntimeHandler(logging.Handler):
    """A stalled stdout must not stall dispatch, even for an audit-loss warning."""

    def __init__(self, *, diagnostic=False):
        super().__init__()
        self.diagnostic = diagnostic
        self.pending = deque()
        self.guard = Lock()
        self.writing = False

    def emit(self, record):
        line = self.format(record)
        with self.guard:
            if len(self.pending) >= 128:
                return
            self.pending.append(line)
            if not self.writing:
                self.writing = True
                try:
                    Thread(target=self._flush_pending, daemon=True, name="runtime-log").start()
                except RuntimeError:
                    self.writing = False

    def _flush_pending(self):
        while True:
            with self.guard:
                if not self.pending:
                    self.writing = False
                    return
                line = self.pending.popleft()
            try:
                if self.diagnostic:
                    _write_line(sys.stderr, line)
                else:
                    with _stdout_lock:
                        _write_line(sys.stdout, line)
            except Exception:
                pass


# Loss diagnostics must survive both a failed audit sink and the runtime log threshold.
audit_diagnostics = logging.getLogger("app.runtime.audit")
_loss_handler = _RuntimeHandler(diagnostic=True)


async def flush_diagnostics():
    # Give the independent writer a bounded chance to publish the final count.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 0.05
    while _loss_handler.writing and loop.time() < deadline:
        await asyncio.sleep(0.001)


class _AuditHandler(logging.Handler):
    def handle(self, record):
        # logging.shutdown acquires every handler lock. Serialize writes separately.
        allowed = self.filter(record)
        if allowed:
            self.emit(allowed if isinstance(allowed, logging.LogRecord) else record)
        return allowed

    def emit(self, record):
        # Propagate write errors to the consumer, not logging.handleError(stderr).
        with _stdout_lock:
            _write_line(sys.stdout, record.getMessage())


def configure_logging(level: str, log_format: str = "text") -> None:
    _install_record_factory()
    root = logging.getLogger()
    handler = next((h for h in root.handlers if isinstance(h, _RuntimeHandler)), None)
    if handler is None and not root.handlers:
        handler = _RuntimeHandler()
        root.addHandler(handler)
    if handler:
        handler.setFormatter(_Formatter(log_format == "json"))
        root.setLevel(getattr(logging, level.upper(), logging.INFO))
    audit_diagnostics.propagate = False
    audit_diagnostics.setLevel(logging.WARNING)
    _loss_handler.setFormatter(_Formatter(log_format == "json"))
    audit_diagnostics.addHandler(_loss_handler)
    audit = logging.getLogger("app.audit")
    audit.propagate = False
    audit.setLevel(logging.INFO)
    if not audit.handlers:
        audit.addHandler(_AuditHandler())
    # Uvicorn's AccessFormatter requires the original URL-bearing argument tuple.
    # Route sanitized diagnostics through the ordinary formatter instead.
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = True
    for name in ("mcp", "httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(name).setLevel(logging.WARNING)
