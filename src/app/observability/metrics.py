"""Prometheus metrics registry."""

from prometheus_client import CollectorRegistry


class AppMetrics:
    """Small metrics holder using a private collector registry."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self.registry = CollectorRegistry()
