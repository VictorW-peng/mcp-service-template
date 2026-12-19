"""Safe classification helpers for equipment dependency failures."""

from app.extensions import DependencyError, DependencyErrorCode, ExecutionState


def invalid_response(message: str = "上游响应不符合设备接口约定。") -> DependencyError:
    return DependencyError(
        DependencyErrorCode.DEPENDENCY_INVALID_RESPONSE,
        ExecutionState.UNKNOWN,
        message,
    )


def scope_denied() -> DependencyError:
    return DependencyError(
        DependencyErrorCode.QUERY_SCOPE_DENIED,
        ExecutionState.NOT_SENT,
        "请求的设备不在允许的查询范围内。",
    )
