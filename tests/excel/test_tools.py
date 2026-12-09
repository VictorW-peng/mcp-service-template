from unittest.mock import AsyncMock

import pytest

from app.modules.excel.schemas import (
    ExcelContentResult,
    ExcelOutputResult,
    ExcelSheet,
    ExcelWriteResult,
    WorkbookReadResult,
)
from app.modules.excel.tools.content_to_excel import invoke_content_to_excel
from app.modules.excel.tools.excel_to_content import invoke_excel_to_content
from app.modules.excel.tools.fill_excel_template import invoke_fill_excel_template
from app.modules.excel.tools.read_excel import invoke_read_excel
from app.modules.excel.tools.write_excel_cells import invoke_write_excel_cells
from app.modules.excel.tools.write_excel_rows import invoke_write_excel_rows


def output_result(filename: str) -> ExcelOutputResult:
    return ExcelOutputResult(
        output_object_name=f"outputs/id/{filename}",
        download_url="https://objects.example/signed",
        filename=filename,
        size_bytes=10,
        sha256="0" * 64,
        modified_sheets=["Sheet1"],
    )


@pytest.mark.asyncio
async def test_excel_to_content_tool_delegates_with_ranges() -> None:
    service = AsyncMock()
    service.to_content.return_value = ExcelContentResult(
        filename="book.xlsx",
        output_format="json",
        sheets=[
            ExcelSheet(
                name="Sheet1",
                state="visible",
                used_range="A1:B2",
                max_row=2,
                max_column=2,
            )
        ],
    )

    result = await invoke_excel_to_content(
        {
            "file_url": "http://dify.example/book",
            "filename": "book.xlsx",
            "ranges": {"Sheet1": "A1:B2"},
            "output_format": "json",
        },
        service,
    )

    service.to_content.assert_awaited_once()
    assert result["sheets"][0]["name"] == "Sheet1"


@pytest.mark.asyncio
async def test_content_to_excel_tool_delegates() -> None:
    service = AsyncMock()
    service.create.return_value = output_result("report.xlsx")

    result = await invoke_content_to_excel(
        {
            "filename": "report.xlsx",
            "sheets": [
                {
                    "name": "Sheet1",
                    "columns": [{"key": "name", "title": "姓名"}],
                    "rows": [{"name": "Alice"}],
                }
            ],
        },
        service,
    )

    service.create.assert_awaited_once()
    assert result["filename"] == "report.xlsx"


@pytest.mark.asyncio
async def test_fill_excel_template_tool_delegates() -> None:
    service = AsyncMock()
    service.fill_template.return_value = output_result("template_filled.xlsx")

    result = await invoke_fill_excel_template(
        {
            "template_url": "http://dify.example/template",
            "filename": "template.xlsx",
            "operations": [
                {
                    "type": "set_cells",
                    "sheet_name": "Sheet1",
                    "writes": [{"cell": "B2", "value": "Alice"}],
                }
            ],
        },
        service,
    )

    service.fill_template.assert_awaited_once()
    assert result["filename"] == "template_filled.xlsx"


@pytest.mark.asyncio
async def test_read_tool_delegates_once() -> None:
    service = AsyncMock()
    service.read.return_value = WorkbookReadResult(
        filename="book.xlsx",
        sheets=[
            ExcelSheet(
                name="Sheet1",
                state="visible",
                used_range="A1:A1",
                max_row=1,
                max_column=1,
            )
        ],
    )

    result = await invoke_read_excel(
        {"file_url": "http://dify.example/book", "filename": "book.xlsx"},
        service,
    )

    service.read.assert_awaited_once()
    assert result["sheets"][0]["name"] == "Sheet1"


@pytest.mark.asyncio
async def test_write_rows_tool_delegates_once() -> None:
    service = AsyncMock()
    service.write_rows.return_value = ExcelWriteResult(
        output_object_name="outputs/id/book_filled.xlsx",
        download_url="https://objects.example/signed",
        modified_sheet="Sheet1",
        written_cells=["A2"],
    )

    result = await invoke_write_excel_rows(
        {
            "file_url": "http://dify.example/book",
            "filename": "book.xlsx",
            "sheet_name": "Sheet1",
            "header_row": 1,
            "rows": [{"姓名": "Alice"}],
            "mode": "append",
        },
        service,
    )

    service.write_rows.assert_awaited_once()
    assert result["written_cells"] == ["A2"]


@pytest.mark.asyncio
async def test_write_cells_tool_delegates_once() -> None:
    service = AsyncMock()
    service.write_cells.return_value = ExcelWriteResult(
        output_object_name="outputs/id/book_filled.xlsx",
        download_url="https://objects.example/signed",
        modified_sheet="Sheet1",
        written_cells=["B2"],
    )

    result = await invoke_write_excel_cells(
        {
            "file_url": "http://dify.example/book",
            "filename": "book.xlsx",
            "sheet_name": "Sheet1",
            "writes": [{"cell": "B2", "value": "Alice"}],
        },
        service,
    )

    service.write_cells.assert_awaited_once()
    assert result["written_cells"] == ["B2"]


@pytest.mark.asyncio
async def test_tool_validation_error_is_sanitized() -> None:
    service = AsyncMock()

    with pytest.raises(RuntimeError, match="INVALID_REQUEST") as exc_info:
        await invoke_read_excel(
            {
                "file_url": "http://dify.example/book?token=secret",
                "filename": "book.xls",
            },
            service,
        )

    assert "secret" not in str(exc_info.value)
    service.read.assert_not_awaited()
