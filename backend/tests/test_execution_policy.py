import dataclasses
import math

import pytest

from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.execution.policy import ExecutionPolicy


def test_policy_defaults_match_the_public_config_contract():
    policy = ExecutionPolicy()
    assert policy.timeout_seconds == 10
    assert policy.http_connect_timeout_seconds == 3
    assert policy.http_read_timeout_seconds == 8
    assert policy.http_max_concurrency == 20
    assert policy.async_max_concurrency == 20
    assert policy.blocking_max_workers == 4
    assert policy.queue_max_size == 20
    assert policy.queue_timeout_ms == 500
    assert policy.query_max_rows == 100
    assert policy.http_max_response_bytes == 2 * 1024 * 1024


def test_with_overrides_returns_a_new_validated_copy_and_ignores_none():
    base = ExecutionPolicy()
    changed = base.with_overrides(timeout_seconds=5, http_max_concurrency=None)
    assert changed is not base
    assert changed.timeout_seconds == 5
    assert changed.http_connect_timeout_seconds == base.http_connect_timeout_seconds
    assert base.timeout_seconds == 10
    assert base.with_overrides() == base
    assert base.with_overrides() is not base


def test_policy_is_frozen():
    policy = ExecutionPolicy()
    with pytest.raises(dataclasses.FrozenInstanceError):
        policy.timeout_seconds = 5


def test_with_overrides_rejects_unknown_and_invalid_fields():
    with pytest.raises(ValueError, match="unknown"):
        ExecutionPolicy().with_overrides(unknown_field=1)
    with pytest.raises(ValueError):
        ExecutionPolicy().with_overrides(timeout_seconds=0)
    with pytest.raises(ValueError):
        ExecutionPolicy().with_overrides(timeout_seconds=float("nan"))
    with pytest.raises(ValueError):
        ExecutionPolicy().with_overrides(timeout_seconds=math.inf)
    with pytest.raises(ValueError):
        ExecutionPolicy().with_overrides(queue_max_size=-1)
    with pytest.raises(ValueError):
        ExecutionPolicy().with_overrides(queue_max_size=True)


@pytest.mark.parametrize(
    "field, maximum",
    [
        ("timeout_seconds", 60),
        ("http_max_concurrency", 100),
        ("async_max_concurrency", 100),
        ("blocking_max_workers", 32),
        ("query_max_rows", 1000),
        ("http_max_response_bytes", 10 * 1024 * 1024),
    ],
)
def test_hard_limits_accept_the_limit_and_reject_one_more(field, maximum):
    value = ExecutionPolicy().with_overrides(**{field: maximum})
    assert getattr(value, field) == maximum
    with pytest.raises(ValueError):
        ExecutionPolicy().with_overrides(**{field: maximum + 1})


def test_dependency_error_keeps_code_state_and_safe_message_separate():
    error = DependencyError(
        DependencyErrorCode.DEPENDENCY_TIMEOUT,
        ExecutionState.UNKNOWN,
        "依赖调用超时",
    )
    assert error.code is DependencyErrorCode.DEPENDENCY_TIMEOUT
    assert error.execution_state is ExecutionState.UNKNOWN
    assert error.public_message == "依赖调用超时"
    assert "DEPENDENCY_TIMEOUT" in str(error)
    assert ExecutionState.NOT_SENT.value == "not_sent"
