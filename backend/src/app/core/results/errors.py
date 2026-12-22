"""Public result error codes and the internal safe-failure carrier."""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum
import re

from app.core.execution.errors import DependencyError, DependencyErrorCode, ExecutionState


class PublicErrorCode(str, Enum):
    UNAUTHENTICATED = "UNAUTHENTICATED"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    CONFIRMATION_INVALID = "CONFIRMATION_INVALID"
    OPERATION_CONFLICT = "OPERATION_CONFLICT"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    ACCESS_DENIED = "ACCESS_DENIED"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    CONCURRENCY_EXCEEDED = "CONCURRENCY_EXCEEDED"
    DEPENDENCY_TIMEOUT = "DEPENDENCY_TIMEOUT"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    DEPENDENCY_REJECTED = "DEPENDENCY_REJECTED"
    DEPENDENCY_INVALID_RESPONSE = "DEPENDENCY_INVALID_RESPONSE"
    OUTPUT_TOO_LARGE = "OUTPUT_TOO_LARGE"
    BUSINESS_ERROR = "BUSINESS_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


DEFAULT_MESSAGES = {
    PublicErrorCode.UNAUTHENTICATED: "无法验证调用身份。",
    PublicErrorCode.CONFIRMATION_REQUIRED: "本次操作需要用户确认。",
    PublicErrorCode.CONFIRMATION_INVALID: "确认证明无效，请重新确认。",
    PublicErrorCode.OPERATION_CONFLICT: "操作标识与已登记的操作不一致。",
    PublicErrorCode.INVALID_ARGUMENT: "输入参数不符合工具的公开字段约束。",
    PublicErrorCode.ACCESS_DENIED: "无权执行该请求。",
    PublicErrorCode.LIMIT_EXCEEDED: "查询或依赖响应超出允许的范围。",
    PublicErrorCode.CONCURRENCY_EXCEEDED: "当前并发已满，暂时无法处理该请求。",
    PublicErrorCode.DEPENDENCY_TIMEOUT: "依赖响应超时，无法确认上游执行结果。",
    PublicErrorCode.DEPENDENCY_UNAVAILABLE: "依赖暂不可用，无法完成本次查询。",
    PublicErrorCode.DEPENDENCY_REJECTED: "上游明确拒绝了本次查询。",
    PublicErrorCode.DEPENDENCY_INVALID_RESPONSE: "上游数据无法核实或不符合接口约定。",
    PublicErrorCode.OUTPUT_TOO_LARGE: "结果超过允许的大小限制，无法合法交付。",
    PublicErrorCode.BUSINESS_ERROR: "业务规则拒绝了本次请求。",
    PublicErrorCode.INTERNAL_ERROR: "工具执行发生内部错误，无法完成本次请求。",
}

_BUSINESS_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_MAX_PUBLIC_MESSAGE_LENGTH = 300


class BusinessError(Exception):
    """A business rule rejection with a reviewed stable public code and message."""

    def __init__(
        self,
        *,
        business_code: str,
        public_message: str,
        execution_state: ExecutionState,
    ) -> None:
        if not isinstance(business_code, str) or not _BUSINESS_CODE.fullmatch(business_code):
            raise ValueError("business_code must be an audited uppercase identifier")
        if (
            not isinstance(public_message, str)
            or not public_message.strip()
            or len(public_message) > _MAX_PUBLIC_MESSAGE_LENGTH
        ):
            raise ValueError("public_message must be a bounded non-empty public message")
        if not isinstance(execution_state, ExecutionState):
            raise ValueError("execution_state must be an ExecutionState")
        self.business_code = business_code
        self.public_message = public_message
        self.execution_state = execution_state
        super().__init__(business_code)


class ToolFailure(Exception):
    """Internal safe carrier for one public tool failure."""

    def __init__(
        self,
        code: PublicErrorCode,
        public_message: str,
        execution_state: ExecutionState,
        business_code: str | None = None,
    ) -> None:
        if not isinstance(code, PublicErrorCode):
            raise TypeError("code must be a PublicErrorCode")
        if not isinstance(execution_state, ExecutionState):
            raise TypeError("execution_state must be an ExecutionState")
        if not isinstance(public_message, str) or not public_message.strip():
            raise ValueError("public_message must be non-empty")
        self.code = code
        self.public_message = public_message
        self.execution_state = execution_state
        self.business_code = business_code
        super().__init__(code.value)


def _state_aware_message(message: str, state: ExecutionState) -> str:
    if state is ExecutionState.UNKNOWN:
        message = message.rstrip("。")
        additions = []
        if "未知" not in message:
            additions.append("执行结果未知")
        if "请勿自动重试" not in message:
            additions.append("请勿自动重试")
        if additions:
            message += "。" + "，".join(additions)
        message += "。"
    return message


def invalid_argument_failure(fields: Iterable[str] | None = None) -> ToolFailure:
    names = tuple(dict.fromkeys(fields or ()))
    message = DEFAULT_MESSAGES[PublicErrorCode.INVALID_ARGUMENT]
    if names:
        message += "请检查字段：" + "、".join(names) + "。"
    return ToolFailure(PublicErrorCode.INVALID_ARGUMENT, message, ExecutionState.NOT_SENT)


def internal_failure(execution_state: ExecutionState = ExecutionState.UNKNOWN) -> ToolFailure:
    return ToolFailure(
        PublicErrorCode.INTERNAL_ERROR,
        _state_aware_message(DEFAULT_MESSAGES[PublicErrorCode.INTERNAL_ERROR], execution_state),
        execution_state,
    )


def output_too_large_failure() -> ToolFailure:
    return ToolFailure(
        PublicErrorCode.OUTPUT_TOO_LARGE,
        DEFAULT_MESSAGES[PublicErrorCode.OUTPUT_TOO_LARGE],
        ExecutionState.COMPLETED,
    )


def dependency_failure(error: DependencyError) -> ToolFailure:
    """Map one dependency error without copying its raw exception text."""
    mapping = {
        DependencyErrorCode.QUERY_SCOPE_DENIED: PublicErrorCode.ACCESS_DENIED,
        DependencyErrorCode.QUERY_LIMIT_EXCEEDED: PublicErrorCode.LIMIT_EXCEEDED,
        DependencyErrorCode.RESPONSE_TOO_LARGE: PublicErrorCode.LIMIT_EXCEEDED,
        DependencyErrorCode.CONCURRENCY_EXCEEDED: PublicErrorCode.CONCURRENCY_EXCEEDED,
        DependencyErrorCode.DEPENDENCY_TIMEOUT: PublicErrorCode.DEPENDENCY_TIMEOUT,
        DependencyErrorCode.DEPENDENCY_UNAVAILABLE: PublicErrorCode.DEPENDENCY_UNAVAILABLE,
        DependencyErrorCode.DEPENDENCY_CONNECTION_FAILED: PublicErrorCode.DEPENDENCY_UNAVAILABLE,
        DependencyErrorCode.DEPENDENCY_REJECTED: PublicErrorCode.DEPENDENCY_REJECTED,
        DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE: PublicErrorCode.DEPENDENCY_INVALID_RESPONSE,
    }
    public = mapping.get(error.code, PublicErrorCode.INTERNAL_ERROR)
    message = (error.public_message or "").strip()
    if not message or len(message) > _MAX_PUBLIC_MESSAGE_LENGTH:
        message = DEFAULT_MESSAGES[public]
    message = _state_aware_message(message, error.execution_state)
    return ToolFailure(public, message, error.execution_state)


def business_failure(error: BusinessError) -> ToolFailure:
    return ToolFailure(
        PublicErrorCode.BUSINESS_ERROR,
        _state_aware_message(error.public_message, error.execution_state),
        error.execution_state,
        error.business_code,
    )


def capability_unavailable_failure(execution_state: ExecutionState) -> ToolFailure:
    """Map a local capability failure without exposing its resource name."""
    return ToolFailure(
        PublicErrorCode.DEPENDENCY_UNAVAILABLE,
        _state_aware_message(DEFAULT_MESSAGES[PublicErrorCode.DEPENDENCY_UNAVAILABLE], execution_state),
        execution_state,
    )


def with_execution_state(failure: ToolFailure, state: ExecutionState) -> ToolFailure:
    if failure.execution_state is state:
        return failure
    # A corrected state must not carry a stale retry warning or upstream verdict.
    message = DEFAULT_MESSAGES[failure.code]
    if failure.code is PublicErrorCode.DEPENDENCY_TIMEOUT:
        message = "依赖调用超时。"
    return ToolFailure(failure.code, _state_aware_message(message, state), state, failure.business_code)
