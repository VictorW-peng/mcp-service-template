"""MCP adapter for converting PDF files into LLM-ready content."""

from __future__ import annotations

from typing import Any, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from app.modules.pdf.schemas.pdf_content import (
    OutputFormat,
    ParseMode,
    PdfToContentInput,
    PdfToContentResult,
)
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode


class PdfContentServiceProtocol(Protocol):
    async def convert(self, request: PdfToContentInput) -> PdfToContentResult: ...


async def invoke_pdf_to_content(
    arguments: dict[str, Any],
    service: PdfContentServiceProtocol,
) -> dict[str, Any]:
    try:
        request = PdfToContentInput.model_validate(arguments)
        result = await service.convert(request)
    except ValidationError:
        raise RuntimeError(
            f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。"
        ) from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(
            f"{ErrorCode.INTERNAL_ERROR.value}: PDF 内容转换失败。"
        ) from None
    return result.model_dump(mode="json")


def register_pdf_to_content_tool(
    mcp: FastMCP,
    service: PdfContentServiceProtocol,
) -> None:
    @mcp.tool(name="pdf_to_content", structured_output=True)
    async def pdf_to_content(
        file_url: str,
        filename: str,
        pages: str | None = None,
        parse_mode: ParseMode = "auto",
        output_format: OutputFormat = "markdown",
        include_tables: bool = True,
    ) -> dict[str, Any]:
        """Convert selected PDF pages into bounded text, Markdown, or JSON content."""
        return await invoke_pdf_to_content(
            {
                "file_url": file_url,
                "filename": filename,
                "pages": pages,
                "parse_mode": parse_mode,
                "output_format": output_format,
                "include_tables": include_tables,
            },
            service,
        )
