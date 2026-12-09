"""MCP adapter for creating workbooks from structured content."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from app.modules.excel.schemas import ContentToExcelInput, ExcelOutputResult, ExcelSheetContent
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class ContentToExcelService(Protocol):
    async def create(self, request: ContentToExcelInput) -> ExcelOutputResult: ...


async def invoke_content_to_excel(
    arguments: dict[str, Any],
    service: ContentToExcelService,
) -> dict[str, Any]:
    try:
        request = ContentToExcelInput.model_validate(arguments)
        result = await service.create(request)
    except ValidationError:
        raise RuntimeError(f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。") from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(f"{ErrorCode.INTERNAL_ERROR.value}: Excel 创建失败。") from None
    return result.model_dump(mode="json")


def register_content_to_excel_tool(mcp: FastMCP, service: ContentToExcelService) -> None:
    @mcp.tool(name="content_to_excel", structured_output=True)
    async def content_to_excel(
        filename: str,
        sheets: list[ExcelSheetContent],
        style_template: Literal["company-default", "plain"] = "company-default",
        output_prefix: str | None = None,
        download_url_expiry_seconds: int = 3600,
    ) -> dict[str, Any]:
        """Create a new .xlsx file from structured tables.

        Use this when the user asks to generate, export, or download a new Excel file.
        Each sheet declares unique columns with ``key``, ``title``, optional
        ``data_type``, ``number_format`` and ``width``; row objects use the column keys.
        This tool creates a new workbook and returns a MinIO download URL. To modify an
        uploaded template, use ``fill_excel_template`` instead.
        """
        return await invoke_content_to_excel(
            {
                "filename": filename,
                "sheets": sheets,
                "style_template": style_template,
                "output_prefix": output_prefix,
                "download_url_expiry_seconds": download_url_expiry_seconds,
            },
            service,
        )
