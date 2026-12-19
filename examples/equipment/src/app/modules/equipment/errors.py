"""Safe public translation for equipment dependency and scope failures."""

from app.extensions import DependencyError, DependencyErrorCode, ExecutionState, PublicToolError

_STATE_HINT = {
    ExecutionState.NOT_SENT: "未发送上游请求",
    ExecutionState.REJECTED: "上游明确拒绝执行",
    ExecutionState.COMPLETED: "上游调用已经完成",
    ExecutionState.UNKNOWN: "无法确认上游执行结果",
}


def public_dependency_message(error: DependencyError) -> str:
    hint = _STATE_HINT[error.execution_state]
    return (
        f"{error.code.value}: {error.public_message}"
        f"（执行状态：{error.execution_state.value}；{hint}）"
    )


def as_public_tool_error(error: DependencyError) -> PublicToolError:
    return PublicToolError(public_dependency_message(error))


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
