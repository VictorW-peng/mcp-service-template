"""Container entry point checks that do not require a Docker daemon."""

import runpy
from pathlib import Path
from unittest.mock import patch

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_compose_build_is_local_only():
    production = (ROOT / "deploy/compose/compose.yaml").read_text()
    local = (ROOT / "compose.yaml").read_text()
    assert "build:\n      context: .\n      target: runtime" in local
    assert not (ROOT / "compose.override.yaml").exists()
    assert "build:" not in production and "volumes:" not in production
    assert "pull_policy: never" in production and "restart: unless-stopped" in production
    assert "RELEASE_IMAGE:?" in production
    assert "python:3.13-slim@sha256:" in (ROOT / "Dockerfile").read_text()


def test_container_runs_with_the_validated_listener_and_shutdown_budget(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("SERVER_PORT", "18083")
    monkeypatch.setenv("MCP_SHUTDOWN_TIMEOUT_SECONDS", "2.5")
    with patch("uvicorn.run") as run:
        with pytest.raises(ValueError, match="SECURITY_BEARER_TOKEN"):
            runpy.run_module("app.main", run_name="__main__")
        monkeypatch.setenv("SECURITY_BEARER_TOKEN", "protocol-test-token")
        with pytest.raises(ValueError, match="OBSERVABILITY_METRICS_TOKEN"):
            runpy.run_module("app.main", run_name="__main__")
        run.assert_not_called()
        monkeypatch.setenv("OBSERVABILITY_METRICS_TOKEN", "metrics-test-token")
        # Keep startup independent of the derived project's business modules.
        with patch("app.core.application.create_app") as create:
            runpy.run_module("app.main", run_name="__main__")
        run.assert_called_once_with(
            create.return_value,
            host="0.0.0.0",
            port=18083,
            workers=1,
            access_log=False,
            timeout_graceful_shutdown=3,
        )
