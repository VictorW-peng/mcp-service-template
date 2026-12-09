"""MCP adapter for workbook structure reads."""

from __future__ import annotations

from typing import Any, Protocol

from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError

from app.modules.excel.schemas import ReadExcelInput, WorkbookReadResult
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class ReadExcelService(Protocol):
    async def read(self, request: ReadExcelInput) -> WorkbookReadResult: ...


async def invoke_read_excel(arguments: dict[str, Any], service: ReadExcelService) -> dict[str, Any]:
    try:
        request = ReadExcelInput.model_validate(arguments)
        result = await service.read(request)
    except ValidationError:
        raise RuntimeError(f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。") from None
    except DocumentProcessorError as exc:
        raise RuntimeError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise RuntimeError(f"{ErrorCode.INTERNAL_ERROR.value}: Excel 读取失败。") from None
    return result.model_dump(mode="json")


def register_read_excel_tool(mcp: FastMCP, service: ReadExcelService) -> None:
    @mcp.tool(name="read_excel", structured_output=True)
    async def read_excel(
        file_url: str,
        filename: str,
        sheet_names: list[str] | None = None,
        max_rows: int | None = None,
    ) -> dict[str, Any]:
        """Read bounded workbook structure from one Excel file."""
        return await invoke_read_excel(
            {
                "file_url": file_url,
                "filename": filename,
                "sheet_names": sheet_names,
                "max_rows": max_rows,
            },
            service,
        )
