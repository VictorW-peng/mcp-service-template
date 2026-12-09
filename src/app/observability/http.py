"""HTTP metrics endpoint."""

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.observability.metrics import AppMetrics


def install_metrics_endpoint(app: FastAPI, metrics: AppMetrics) -> None:
    """Expose Prometheus metrics."""

    @app.get("/metrics", include_in_schema=False)
    def metrics_endpoint() -> Response:
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)
