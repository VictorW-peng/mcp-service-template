"""MCP adapter for deterministic PDF generation."""

from __future__ import annotations

from typing import Any, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import JsonValue, ValidationError

from app.modules.pdf.schemas.pdf_generation import ContentFormat, ContentToPdfInput, ContentToPdfResult
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode


class PdfGenerationServiceProtocol(Protocol):
    async def generate(self, request: ContentToPdfInput) -> ContentToPdfResult: ...


async def invoke_content_to_pdf(
    arguments: dict[str, Any],
    service: PdfGenerationServiceProtocol,
) -> dict[str, Any]:
    try:
        request = ContentToPdfInput.model_validate(arguments)
        result = await service.generate(request)
    except ValidationError:
        raise RuntimeError(
            f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。"
        ) from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(
            f"{ErrorCode.INTERNAL_ERROR.value}: PDF 生成失败。"
        ) from None
    return result.model_dump(mode="json")


def register_content_to_pdf_tool(
    mcp: FastMCP,
    service: PdfGenerationServiceProtocol,
) -> None:
    @mcp.tool(name="content_to_pdf", structured_output=True)
    async def content_to_pdf(
        filename: str,
        content_format: ContentFormat = "markdown",
        content: str | None = None,
        template_id: str | None = None,
        template_data: dict[str, JsonValue] | None = None,
        output_prefix: str | None = None,
        download_url_expiry_seconds: int = 3600,
    ) -> dict[str, Any]:
        """Create a PDF from Markdown, restricted HTML, or an approved template."""
        return await invoke_content_to_pdf(
            {
                "filename": filename,
                "content_format": content_format,
                "content": content,
                "template_id": template_id,
                "template_data": template_data,
                "output_prefix": output_prefix,
                "download_url_expiry_seconds": download_url_expiry_seconds,
            },
            service,
        )
