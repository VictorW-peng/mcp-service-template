"""Stable public errors for PDF Processor."""

from enum import StrEnum


class ErrorCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    INPUT_FILE_NOT_FOUND = "INPUT_FILE_NOT_FOUND"
    INPUT_FILE_TOO_LARGE = "INPUT_FILE_TOO_LARGE"
    UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
    PDF_TEXT_NOT_AVAILABLE = "PDF_TEXT_NOT_AVAILABLE"
    PDF_PARSE_FAILED = "PDF_PARSE_FAILED"
    OCR_NOT_AVAILABLE = "OCR_NOT_AVAILABLE"
    TEMPLATE_NOT_FOUND = "TEMPLATE_NOT_FOUND"
    PDF_GENERATION_FAILED = "PDF_GENERATION_FAILED"
    OUTPUT_UPLOAD_FAILED = "OUTPUT_UPLOAD_FAILED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class DocumentProcessorError(RuntimeError):
    def __init__(self, code: ErrorCode, public_message: str) -> None:
        super().__init__(public_message)
        self.code = code
        self.public_message = public_message
