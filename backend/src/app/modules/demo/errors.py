"""Stable public error codes for the demo module."""

from enum import Enum


class ErrorCode(str, Enum):
    INVALID_REQUEST = "DEMO_INVALID_REQUEST"
    LIMIT_EXCEEDED = "DEMO_LIMIT_EXCEEDED"
    INTERNAL_ERROR = "DEMO_INTERNAL_ERROR"


class DemoError(RuntimeError):
    """A failure whose message is safe to return to the caller."""

    def __init__(self, code: ErrorCode, public_message: str) -> None:
        self.code = code
        self.public_message = public_message
        super().__init__(f"{code.value}: {public_message}")


class DemoLimitError(DemoError):
    def __init__(self, limit: int) -> None:
        super().__init__(ErrorCode.LIMIT_EXCEEDED, f"最多允许 {limit} 项。")
