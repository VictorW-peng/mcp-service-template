"""MCP adapter for controlled edits to an uploaded workbook template."""

from __future__ import annotations

from typing import Any, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from app.modules.excel.schemas import ExcelOutputResult, FillExcelTemplateInput, TemplateOperation
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class FillExcelTemplateService(Protocol):
    async def fill_template(self, request: FillExcelTemplateInput) -> ExcelOutputResult: ...


async def invoke_fill_excel_template(
    arguments: dict[str, Any],
    service: FillExcelTemplateService,
) -> dict[str, Any]:
    try:
        request = FillExcelTemplateInput.model_validate(arguments)
        result = await service.fill_template(request)
    except ValidationError:
        raise RuntimeError(f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。") from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(f"{ErrorCode.INTERNAL_ERROR.value}: Excel 模板填写失败。") from None
    return result.model_dump(mode="json")


def register_fill_excel_template_tool(
    mcp: FastMCP,
    service: FillExcelTemplateService,
) -> None:
    @mcp.tool(name="fill_excel_template", structured_output=True)
    async def fill_excel_template(
        template_url: str,
        filename: str,
        operations: list[TemplateOperation],
        output_prefix: str | None = None,
        download_url_expiry_seconds: int = 3600,
    ) -> dict[str, Any]:
        """Fill a copy of an uploaded .xlsx template without changing the original.

        Use this after ``excel_to_content`` when the user wants to preserve an uploaded
        template. Supported operation types are ``set_cells`` (explicit A1 writes),
        ``append_rows`` (exact header mapping), ``fill_named_ranges`` (single-cell
        names), and ``replace_range`` (rectangular values from a start cell). Formula
        targets, protected sheets, and non-anchor merged cells are rejected. The result
        is a verified copy uploaded to MinIO.
        """
        return await invoke_fill_excel_template(
            {
                "template_url": template_url,
                "filename": filename,
                "operations": operations,
                "output_prefix": output_prefix,
                "download_url_expiry_seconds": download_url_expiry_seconds,
            },
            service,
        )
