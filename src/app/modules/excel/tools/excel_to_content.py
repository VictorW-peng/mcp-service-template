"""MCP adapter for model-friendly workbook content extraction."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from app.modules.excel.schemas import ExcelContentResult, ExcelToContentInput
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class ExcelToContentService(Protocol):
    async def to_content(self, request: ExcelToContentInput) -> ExcelContentResult: ...


async def invoke_excel_to_content(
    arguments: dict[str, Any],
    service: ExcelToContentService,
) -> dict[str, Any]:
    try:
        request = ExcelToContentInput.model_validate(arguments)
        result = await service.to_content(request)
    except ValidationError:
        raise RuntimeError(f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。") from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(f"{ErrorCode.INTERNAL_ERROR.value}: Excel 内容提取失败。") from None
    return result.model_dump(mode="json")


def register_excel_to_content_tool(mcp: FastMCP, service: ExcelToContentService) -> None:
    @mcp.tool(name="excel_to_content", structured_output=True)
    async def excel_to_content(
        file_url: str,
        filename: str,
        sheet_names: list[str] | None = None,
        ranges: dict[str, str] | None = None,
        max_rows: int | None = None,
        output_format: Literal["json", "markdown"] = "json",
    ) -> dict[str, Any]:
        """Extract .xlsx content for AI analysis.

        Use this when the user asks to read, inspect, summarize, compare, or analyze an
        uploaded Excel workbook. ``file_url`` is the signed Dify file URL. Choose
        ``json`` for structured cells or ``markdown`` for compact model-readable text.
        Limit large workbooks with ``sheet_names``, per-sheet A1 ``ranges``, or
        ``max_rows``. Formula cells are returned as content but are never recalculated.
        """
        return await invoke_excel_to_content(
            {
                "file_url": file_url,
                "filename": filename,
                "sheet_names": sheet_names,
                "ranges": ranges,
                "max_rows": max_rows,
                "output_format": output_format,
            },
            service,
        )
