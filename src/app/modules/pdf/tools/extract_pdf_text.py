"""MCP adapter for deterministic PDF text extraction."""

from __future__ import annotations

from typing import Any, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from app.modules.pdf.schemas.pdf_text import ExtractPdfTextInput, ExtractPdfTextResult
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode


class PdfTextServiceProtocol(Protocol):
    async def extract(self, request: ExtractPdfTextInput) -> ExtractPdfTextResult: ...


async def invoke_extract_pdf_text(
    arguments: dict[str, Any],
    service: PdfTextServiceProtocol,
) -> dict[str, Any]:
    try:
        request = ExtractPdfTextInput.model_validate(arguments)
        result = await service.extract(request)
    except ValidationError:
        raise RuntimeError(
            f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。"
        ) from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(
            f"{ErrorCode.INTERNAL_ERROR.value}: PDF 文本提取失败。"
        ) from None
    return result.model_dump(mode="json")


def register_extract_pdf_text_tool(
    mcp: FastMCP,
    service: PdfTextServiceProtocol,
) -> None:
    @mcp.tool(name="extract_pdf_text", structured_output=True)
    async def extract_pdf_text(file_url: str, filename: str) -> dict[str, Any]:
        """Extract bounded page text from one PDF file."""
        return await invoke_extract_pdf_text(
            {"file_url": file_url, "filename": filename},
            service,
        )
