"""Stable dependency errors and the execution state of one upstream call."""

from enum import Enum


class DependencyErrorCode(str, Enum):
    DEPENDENCY_TIMEOUT = "DEPENDENCY_TIMEOUT"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    DEPENDENCY_REJECTED = "DEPENDENCY_REJECTED"
    DEPENDENCY_INVALID_RESPONSE = "DEPENDENCY_INVALID_RESPONSE"
    DEPENDENCY_CONNECTION_FAILED = "DEPENDENCY_CONNECTION_FAILED"
    CONCURRENCY_EXCEEDED = "CONCURRENCY_EXCEEDED"
    RESPONSE_TOO_LARGE = "RESPONSE_TOO_LARGE"
    QUERY_LIMIT_EXCEEDED = "QUERY_LIMIT_EXCEEDED"
    QUERY_SCOPE_DENIED = "QUERY_SCOPE_DENIED"


class ExecutionState(str, Enum):
    """What this MCP service can prove about the upstream request."""

    NOT_SENT = "not_sent"
    REJECTED = "rejected"
    COMPLETED = "completed"
    UNKNOWN = "unknown"


class DependencyError(Exception):
    """A safe dependency failure with an independent execution state."""

    def __init__(
        self,
        code: DependencyErrorCode,
        execution_state: ExecutionState,
        public_message: str,
    ) -> None:
        if not isinstance(code, DependencyErrorCode):
            raise TypeError("code must be a DependencyErrorCode")
        if not isinstance(execution_state, ExecutionState):
            raise TypeError("execution_state must be an ExecutionState")
        if not isinstance(public_message, str) or not public_message.strip():
            raise ValueError("public_message must be a non-empty string")
        self.code = code
        self.execution_state = execution_state
        self.public_message = public_message
        super().__init__(code.value + ": " + public_message)

    def __repr__(self) -> str:
        return (
            "DependencyError(code=%r, execution_state=%r, public_message=%r)"
            % (self.code.value, self.execution_state.value, self.public_message)
        )
