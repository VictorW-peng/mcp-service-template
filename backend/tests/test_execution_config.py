import math

import pytest
from pydantic import ValidationError

from app.core.config import Settings, build_execution_policy
from app.core.environment import FRAMEWORK_KEYS
from app.core.execution.policy import ExecutionPolicy


def test_execution_settings_defaults_map_one_to_one_to_the_policy():
    settings = Settings()
    policy = build_execution_policy(settings)
    assert settings.mcp_dependency_timeout_seconds == 10
    assert settings.mcp_http_connect_timeout_seconds == 3
    assert settings.mcp_http_read_timeout_seconds == 8
    assert settings.mcp_http_max_concurrency == 20
    assert settings.mcp_async_max_concurrency == 20
    assert settings.mcp_blocking_max_workers == 4
    assert settings.mcp_queue_max_size == 20
    assert settings.mcp_queue_timeout_ms == 500
    assert settings.mcp_query_max_rows == 100
    assert settings.mcp_http_max_response_bytes == 2097152
    assert settings.mcp_shutdown_timeout_seconds == 15
    assert policy.timeout_seconds == 10
    assert policy.http_connect_timeout_seconds == 3
    assert policy.http_read_timeout_seconds == 8
    assert policy.http_max_concurrency == 20
    assert policy.async_max_concurrency == 20
    assert policy.blocking_max_workers == 4
    assert policy.queue_max_size == 20
    assert policy.queue_timeout_ms == 500
    assert policy.query_max_rows == 100
    assert policy.http_max_response_bytes == 2097152
    assert not hasattr(policy, "shutdown_timeout_seconds")


@pytest.mark.parametrize(
    "name, value",
    [
        ("mcp_dependency_timeout_seconds", 0),
        ("mcp_dependency_timeout_seconds", 60.01),
        ("mcp_dependency_timeout_seconds", math.inf),
        ("mcp_dependency_timeout_seconds", math.nan),
        ("mcp_http_connect_timeout_seconds", 0),
        ("mcp_http_read_timeout_seconds", 0),
        ("mcp_http_max_concurrency", 0),
        ("mcp_http_max_concurrency", 101),
        ("mcp_async_max_concurrency", 101),
        ("mcp_blocking_max_workers", 0),
        ("mcp_blocking_max_workers", 33),
        ("mcp_queue_max_size", -1),
        ("mcp_queue_timeout_ms", -1),
        ("mcp_query_max_rows", 0),
        ("mcp_query_max_rows", 1001),
        ("mcp_http_max_response_bytes", 0),
        ("mcp_http_max_response_bytes", 10485761),
        ("mcp_shutdown_timeout_seconds", 0),
        ("mcp_shutdown_timeout_seconds", math.inf),
    ],
)
def test_execution_settings_boundaries_are_rejected(name, value):
    with pytest.raises(ValidationError):
        Settings(**{name: value})


def test_execution_settings_accept_the_shared_policy_hard_limits():
    settings = Settings(
        mcp_dependency_timeout_seconds=60,
        mcp_http_max_concurrency=100,
        mcp_async_max_concurrency=100,
        mcp_blocking_max_workers=32,
        mcp_query_max_rows=1000,
        mcp_http_max_response_bytes=10485760,
    )
    policy = build_execution_policy(settings)
    assert policy == ExecutionPolicy(
        timeout_seconds=60,
        http_max_concurrency=100,
        async_max_concurrency=100,
        blocking_max_workers=32,
        query_max_rows=1000,
        http_max_response_bytes=10485760,
    )


def test_framework_keys_include_the_new_execution_settings():
    for key in (
        "MCP_DEPENDENCY_TIMEOUT_SECONDS",
        "MCP_HTTP_CONNECT_TIMEOUT_SECONDS",
        "MCP_HTTP_READ_TIMEOUT_SECONDS",
        "MCP_HTTP_MAX_CONCURRENCY",
        "MCP_ASYNC_MAX_CONCURRENCY",
        "MCP_BLOCKING_MAX_WORKERS",
        "MCP_QUEUE_MAX_SIZE",
        "MCP_QUEUE_TIMEOUT_MS",
        "MCP_QUERY_MAX_ROWS",
        "MCP_HTTP_MAX_RESPONSE_BYTES",
        "MCP_SHUTDOWN_TIMEOUT_SECONDS",
    ):
        assert key in FRAMEWORK_KEYS
