"""Stable public errors for Excel Processor."""

from enum import StrEnum


class ErrorCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    INPUT_FILE_NOT_FOUND = "INPUT_FILE_NOT_FOUND"
    INPUT_FILE_TOO_LARGE = "INPUT_FILE_TOO_LARGE"
    UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
    WORKBOOK_PARSE_FAILED = "WORKBOOK_PARSE_FAILED"
    SHEET_NOT_FOUND = "SHEET_NOT_FOUND"
    HEADER_NOT_FOUND = "HEADER_NOT_FOUND"
    CELL_WRITE_REJECTED = "CELL_WRITE_REJECTED"
    WORKBOOK_INTEGRITY_FAILED = "WORKBOOK_INTEGRITY_FAILED"
    OUTPUT_UPLOAD_FAILED = "OUTPUT_UPLOAD_FAILED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class DocumentProcessorError(RuntimeError):
    def __init__(self, code: ErrorCode, public_message: str) -> None:
        super().__init__(public_message)
        self.code = code
        self.public_message = public_message
