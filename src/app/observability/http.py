"""Independent credentials for Prometheus, never shared with /mcp."""

from secrets import compare_digest

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import SecretStr

from app.observability.metrics import AppMetrics


def install_metrics_endpoint(app: FastAPI, metrics: AppMetrics, token: SecretStr | None) -> None:
    if not metrics.enabled:
        return

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint(request: Request) -> Response:
        if token and not compare_digest(
            request.headers.get("authorization", "").encode(),
            f"Bearer {token.get_secret_value()}".encode(),
        ):
            return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
        resources = app.state.resources
        metrics.snapshot(resources.statuses(), app.state.ready and resources.ready())
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)
