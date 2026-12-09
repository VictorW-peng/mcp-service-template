"""MCP adapter for header-mapped row appends."""

from __future__ import annotations

from typing import Any, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from app.modules.excel.schemas import ExcelWriteResult, ScalarValue, WriteExcelRowsInput
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class WriteRowsService(Protocol):
    async def write_rows(self, request: WriteExcelRowsInput) -> ExcelWriteResult: ...


async def invoke_write_excel_rows(
    arguments: dict[str, Any],
    service: WriteRowsService,
) -> dict[str, Any]:
    try:
        request = WriteExcelRowsInput.model_validate(arguments)
        result = await service.write_rows(request)
    except ValidationError:
        raise RuntimeError(f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。") from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(f"{ErrorCode.INTERNAL_ERROR.value}: Excel 行写入失败。") from None
    return result.model_dump(mode="json")


def register_write_excel_rows_tool(mcp: FastMCP, service: WriteRowsService) -> None:
    @mcp.tool(name="write_excel_rows", structured_output=True)
    async def write_excel_rows(
        file_url: str,
        filename: str,
        sheet_name: str,
        header_row: int,
        rows: list[dict[str, ScalarValue]],
        mode: str = "append",
        output_prefix: str | None = None,
        download_url_expiry_seconds: int = 3600,
    ) -> dict[str, Any]:
        """Append rows by exact trimmed header names to a workbook copy."""
        return await invoke_write_excel_rows(
            {
                "file_url": file_url,
                "filename": filename,
                "sheet_name": sheet_name,
                "header_row": header_row,
                "rows": rows,
                "mode": mode,
                "output_prefix": output_prefix,
                "download_url_expiry_seconds": download_url_expiry_seconds,
            },
            service,
        )
