import pytest

from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState
from app.core.results.errors import (
    BusinessError,
    PublicErrorCode,
    ToolFailure,
    dependency_failure,
    invalid_argument_failure,
    internal_failure,
    business_failure,
    capability_unavailable_failure,
)


def test_public_error_codes_are_exactly_the_fifteen_contract_values():
    assert {code.value for code in PublicErrorCode} == {
        "INVALID_ARGUMENT", "ACCESS_DENIED", "LIMIT_EXCEEDED",
        "CONCURRENCY_EXCEEDED", "DEPENDENCY_TIMEOUT", "DEPENDENCY_UNAVAILABLE",
        "DEPENDENCY_REJECTED", "DEPENDENCY_INVALID_RESPONSE", "OUTPUT_TOO_LARGE",
        "BUSINESS_ERROR", "INTERNAL_ERROR",
        "UNAUTHENTICATED", "CONFIRMATION_REQUIRED", "CONFIRMATION_INVALID", "OPERATION_CONFLICT",
    }


@pytest.mark.parametrize(
    "code, expected, state",
    [
        (DependencyErrorCode.QUERY_SCOPE_DENIED, PublicErrorCode.ACCESS_DENIED, ExecutionState.NOT_SENT),
        (DependencyErrorCode.QUERY_LIMIT_EXCEEDED, PublicErrorCode.LIMIT_EXCEEDED, ExecutionState.COMPLETED),
        (DependencyErrorCode.RESPONSE_TOO_LARGE, PublicErrorCode.LIMIT_EXCEEDED, ExecutionState.COMPLETED),
        (DependencyErrorCode.CONCURRENCY_EXCEEDED, PublicErrorCode.CONCURRENCY_EXCEEDED, ExecutionState.UNKNOWN),
        (DependencyErrorCode.DEPENDENCY_TIMEOUT, PublicErrorCode.DEPENDENCY_TIMEOUT, ExecutionState.UNKNOWN),
        (DependencyErrorCode.DEPENDENCY_UNAVAILABLE, PublicErrorCode.DEPENDENCY_UNAVAILABLE, ExecutionState.UNKNOWN),
        (DependencyErrorCode.DEPENDENCY_CONNECTION_FAILED, PublicErrorCode.DEPENDENCY_UNAVAILABLE, ExecutionState.UNKNOWN),
        (DependencyErrorCode.DEPENDENCY_REJECTED, PublicErrorCode.DEPENDENCY_REJECTED, ExecutionState.REJECTED),
        (DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE, PublicErrorCode.DEPENDENCY_INVALID_RESPONSE, ExecutionState.UNKNOWN),
    ],
)
def test_dependency_errors_map_to_public_codes_and_keep_execution_state(code, expected, state):
    failure = dependency_failure(DependencyError(code, state, "安全公开说明。"))
    assert failure.code is expected
    assert failure.execution_state is state
    assert failure.public_message.startswith("安全公开说明")


def test_unknown_execution_state_is_visible_in_the_safe_message():
    failure = dependency_failure(
        DependencyError(DependencyErrorCode.DEPENDENCY_TIMEOUT, ExecutionState.UNKNOWN, "依赖超时。")
    )
    assert "未知" in failure.public_message and "重试" in failure.public_message


def test_unknown_state_always_adds_the_no_automatic_retry_warning():
    failure = dependency_failure(
        DependencyError(
            DependencyErrorCode.DEPENDENCY_TIMEOUT,
            ExecutionState.UNKNOWN,
            "结果未知。",
        )
    )
    assert "请勿自动重试" in failure.public_message


def test_overlong_dependency_message_uses_the_public_default_instead_of_raw_text():
    failure = dependency_failure(
        DependencyError(DependencyErrorCode.DEPENDENCY_REJECTED, ExecutionState.UNKNOWN, "x" * 500)
    )
    assert "x" * 20 not in failure.public_message


def test_business_error_requires_audited_code_bounded_text_and_known_state():
    with pytest.raises(ValueError):
        BusinessError(business_code="lowercase", public_message="m", execution_state=ExecutionState.NOT_SENT)
    with pytest.raises(ValueError):
        BusinessError(business_code="OUT_OF_STOCK", public_message=" ", execution_state=ExecutionState.NOT_SENT)
    with pytest.raises(ValueError):
        BusinessError(business_code="OUT_OF_STOCK", public_message="m", execution_state="not_sent")
    failure = business_failure(BusinessError(
        business_code="OUT_OF_STOCK", public_message="库存不足。", execution_state=ExecutionState.REJECTED,
    ))
    assert failure.code is PublicErrorCode.BUSINESS_ERROR
    assert failure.business_code == "OUT_OF_STOCK"
    assert failure.execution_state is ExecutionState.REJECTED


def test_input_failure_names_only_declared_fields_and_is_not_sent():
    failure = invalid_argument_failure(["workshop_id", "device_id"])
    assert "workshop_id" in failure.public_message and "device_id" in failure.public_message
    assert failure.execution_state is ExecutionState.NOT_SENT


def test_internal_failure_is_a_fixed_generic_message():
    failure = internal_failure()
    assert failure.code is PublicErrorCode.INTERNAL_ERROR
    assert "x" not in failure.public_message
    assert failure.execution_state is ExecutionState.UNKNOWN


def test_capability_failure_does_not_include_the_resource_name():
    failure = capability_unavailable_failure(ExecutionState.NOT_SENT)
    assert failure.code is PublicErrorCode.DEPENDENCY_UNAVAILABLE
    assert "equipment" not in failure.public_message


def test_tool_failure_holds_the_machine_readable_facts():
    failure = ToolFailure(PublicErrorCode.OUTPUT_TOO_LARGE, "结果过大。", ExecutionState.COMPLETED)
    assert failure.code is PublicErrorCode.OUTPUT_TOO_LARGE
    assert failure.business_code is None
