"""MCP adapter for explicit A1 cell writes."""

from __future__ import annotations

from typing import Any, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from app.modules.excel.schemas import ExcelWriteResult, ScalarValue, WriteExcelCellsInput
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class WriteCellsService(Protocol):
    async def write_cells(self, request: WriteExcelCellsInput) -> ExcelWriteResult: ...


async def invoke_write_excel_cells(
    arguments: dict[str, Any],
    service: WriteCellsService,
) -> dict[str, Any]:
    try:
        request = WriteExcelCellsInput.model_validate(arguments)
        result = await service.write_cells(request)
    except ValidationError:
        raise RuntimeError(f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。") from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(f"{ErrorCode.INTERNAL_ERROR.value}: Excel 单元格写入失败。") from None
    return result.model_dump(mode="json")


def register_write_excel_cells_tool(mcp: FastMCP, service: WriteCellsService) -> None:
    @mcp.tool(name="write_excel_cells", structured_output=True)
    async def write_excel_cells(
        file_url: str,
        filename: str,
        sheet_name: str,
        writes: list[dict[str, ScalarValue]],
        output_prefix: str | None = None,
        download_url_expiry_seconds: int = 3600,
    ) -> dict[str, Any]:
        """Write explicit non-formula values to allowed A1 cells in a copy."""
        return await invoke_write_excel_cells(
            {
                "file_url": file_url,
                "filename": filename,
                "sheet_name": sheet_name,
                "writes": writes,
                "output_prefix": output_prefix,
                "download_url_expiry_seconds": download_url_expiry_seconds,
            },
            service,
        )
