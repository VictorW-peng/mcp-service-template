"""Container entry point checks that do not require a Docker daemon."""

import runpy
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.build_artifact import release_files

ROOT = Path(__file__).resolve().parents[1]


def test_source_archive_supports_compose_build():
    files = release_files(ROOT)
    assert {"Dockerfile", ".dockerignore", "compose.yaml", "compose.override.yaml"} <= files.keys()
    assert b"build:" not in files["compose.yaml"]
    assert b"volumes:" not in files["compose.yaml"] + files["compose.override.yaml"]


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
