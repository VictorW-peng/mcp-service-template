"""One invocation from SDK dispatch through final output validation."""

import asyncio
import logging
from contextlib import contextmanager
from dataclasses import dataclass, field
from time import monotonic, perf_counter_ns
from types import MappingProxyType

from app.core import request_context
from app.core.results.errors import PublicErrorCode
from app.observability.correlation import parse_context
from app.observability.models import (
    InvalidCorrelation,
    ToolAuditEvent,
    ToolStarted,
    TransportRejected,
)

_DENIED = {"UNAUTHENTICATED", "ACCESS_DENIED", "CONFIRMATION_REQUIRED", "CONFIRMATION_INVALID"}


@dataclass(frozen=True, slots=True)
class ToolCallOutcome:
    module_name: str
    tool_name: str
    status: str
    error_code: str | None
    duration_ms: float


@dataclass(slots=True)
class Invocation:
    request_id: str
    stage: str | None
    state: str | None = None
    code: str | None = None
    access: dict = field(default_factory=dict)
    result: dict = field(default_factory=dict)
    success: bool = False
    cancelled: bool = False
    timed_out: bool = False
    claimed: bool = False
    legacy_output_pending: bool = False

    def status(self, read_only):
        if read_only is False and self.state == "unknown":
            return "unknown"
        if self.cancelled:
            return "cancelled"
        if self.success:
            return "success"
        if self.code in _DENIED:
            return "rejected"
        if self.code == "DEPENDENCY_TIMEOUT" or self.timed_out:
            return "timeout"
        return "failed"


class ToolCallObserver:
    def __init__(self, settings, tools, audit, metrics):
        self.service = dict(
            service_name=settings.app_service_name,
            service_version=settings.app_service_version,
            environment=settings.app_env,
        )
        self.tools = MappingProxyType(dict(tools))
        self.audit = audit
        self.metrics = metrics
        self.include_start = settings.observability_audit_include_start
        self.propagate = settings.observability_propagate_correlation
        self._security_windows: dict[str, tuple[int, int]] = {}

    def _allow_diagnostic(self, category):
        # Fixed categories only. Counters include every rejection, even during a flood.
        now = int(monotonic())
        second, count = self._security_windows.get(category, (now, 0))
        if second != now:
            count = 0
        self._security_windows[category] = (now, count + 1)
        return count < 10

    def invalid(self, field, http_id, request=None):
        self.metrics.update("correlation_invalid_total", field)
        if not self._allow_diagnostic(field):
            return
        self.audit.emit(
            "correlation.invalid",
            lambda: InvalidCorrelation(
                **self.service, field=field, http_request_id=http_id, request_id=request
            ),
        )

    def reject(self, reason, status, http_id):
        self.metrics.update("transport_rejections_total", reason)
        if not self._allow_diagnostic(reason):
            return
        self.audit.emit(
            "transport.rejected",
            lambda: TransportRejected(
                **self.service, reason=reason, response_status=status, http_request_id=http_id
            ),
        )

    @contextmanager
    def observe(self, name, meta):
        start = perf_counter_ns()
        http_id = request_context.request_id.get()
        context = parse_context(meta, lambda field, rid: self.invalid(field, http_id, rid))
        module, tool, read_only = self.tools.get(name, ("unknown", "unknown", None))
        call = Invocation(context.request_id, "tool_lookup" if read_only is None else "protocol")
        fields = dict(
            **self.service,
            module_name=module,
            tool_name=tool,
            read_only=read_only,
            request_id=context.request_id,
            run_id=context.run_id,
            invocation_id=context.invocation_id,
            http_request_id=http_id,
        )
        scope = request_context.InvocationScope(context, self.propagate)
        token = request_context.invocation.set(scope)
        counted = False
        try:
            counted = self.metrics.update("tool_calls_in_progress", module, tool)
            if self.include_start:
                self.audit.emit("tool.started", lambda: ToolStarted.model_validate(fields))
            yield call
        except asyncio.CancelledError:
            call.cancelled = True
            raise
        finally:
            elapsed = perf_counter_ns() - start
            scope.active = False
            request_context.invocation.reset(token)
            try:
                outcome = ToolCallOutcome(
                    module,
                    tool,
                    call.status(read_only),
                    call.code if call.code in PublicErrorCode else None,
                    elapsed / 1e6,
                )
                self.audit.emit(
                    "tool.finished",
                    lambda: ToolAuditEvent.model_validate(
                        dict(
                            **fields,
                            status=outcome.status,
                            duration_ms=outcome.duration_ms,
                            error_code=outcome.error_code,
                            execution_state=call.state,
                            failure_stage=None if call.success else call.stage or "protocol",
                            **call.access,
                            **(call.result if call.success else {}),
                        )
                    ),
                )
                self.metrics.finish(outcome)
            except Exception:
                logging.getLogger("app.runtime").warning("observation_failed")
            finally:
                if counted:
                    self.metrics.update("tool_calls_in_progress", module, tool, action="dec")
