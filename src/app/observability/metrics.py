"""One private Prometheus registry per application."""

import logging
from time import monotonic

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 15, 30, 60)


class AppMetrics:
    def __init__(self, namespace: str, enabled: bool = True):
        self.namespace = namespace
        self.registry = CollectorRegistry()
        self.enabled = enabled
        self.collectors = {}
        self._warn_after = 0.0
        if not enabled:
            return
        tool = ("module", "tool")
        for kind, name, labels in (
            (Counter, "tool_calls_total", (*tool, "status")),
            (Histogram, "tool_call_duration_seconds", (*tool, "status")),
            (Gauge, "tool_calls_in_progress", tool),
            (Counter, "tool_errors_total", (*tool, "error_code")),
            (Counter, "transport_rejections_total", ("reason",)),
            (Counter, "correlation_invalid_total", ("field",)),
            (Gauge, "resource_status", ("resource", "state")),
            (Gauge, "service_ready", ()),
            (Counter, "audit_write_failures_total", ("reason",)),
            (Counter, "audit_events_dropped_total", ("reason", "event_type")),
            (Gauge, "audit_queue_size", ()),
            (Gauge, "audit_queue_capacity", ()),
            (Gauge, "audit_consumer_up", ()),
            (Counter, "audit_consumer_restarts_total", ()),
        ):
            if kind is Histogram:
                self.collectors[name] = Histogram(
                    name, name, labels, buckets=BUCKETS, namespace=namespace, registry=self.registry
                )
            else:
                self.collectors[name] = kind(
                    name, name, labels, namespace=namespace, registry=self.registry
                )

    def update(self, name: str, *labels: str, action: str = "inc", value: float = 1) -> bool:
        if not self.enabled:
            return False
        try:
            metric = self.collectors[name]
            if labels:
                metric = metric.labels(*labels)
            getattr(metric, action)(value)
            return True
        except Exception:
            if monotonic() >= self._warn_after:
                self._warn_after = monotonic() + 30
                logging.getLogger("app.runtime").warning("metrics_update_failed")
            return False

    def snapshot(self, statuses: dict[str, str], ready: bool):
        self.update("service_ready", action="set", value=int(ready))
        for resource, current in statuses.items():
            if resource != "nacos":
                for state in ("disabled", "configured", "ready", "error"):
                    self.update(
                        "resource_status",
                        resource,
                        state,
                        action="set",
                        value=int(state == current),
                    )

    def finish(self, outcome):
        tool = (outcome.module_name, outcome.tool_name)
        self.update("tool_calls_total", *tool, outcome.status)
        self.update(
            "tool_call_duration_seconds",
            *tool,
            outcome.status,
            action="observe",
            value=outcome.duration_ms / 1000,
        )
        if outcome.status not in ("success", "cancelled"):
            self.update("tool_errors_total", *tool, outcome.error_code or "unclassified")
