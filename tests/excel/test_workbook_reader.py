from datetime import date
from pathlib import Path

from openpyxl import Workbook
import pytest

from app.modules.excel.errors import DocumentProcessorError, ErrorCode
from app.modules.excel.workbook_reader import WorkbookReader


@pytest.fixture
def workbook_file(tmp_path: Path) -> Path:
    path = tmp_path / "book.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "人才储备"
    sheet.append(["姓名", "电话", "入职日期"])
    sheet.append(["Alice", "13800000000", date(2026, 7, 1)])
    sheet.append(["Bob", "13900000000", "=DATE(2026,7,2)"])
    sheet.merge_cells("A4:B4")
    sheet["A4"] = "备注"
    sheet.freeze_panes = "A2"
    hidden = workbook.create_sheet("内部")
    hidden.sheet_state = "hidden"
    hidden["A1"] = "secret"
    workbook.save(path)
    workbook.close()
    return path


def test_reads_visible_sheet_structure(workbook_file: Path) -> None:
    result = WorkbookReader(max_rows=50, max_columns=20).read(
        workbook_file,
        filename="book.xlsx",
        sheet_names=None,
        max_rows=None,
    )

    assert result.filename == "book.xlsx"
    assert [sheet.name for sheet in result.sheets] == ["人才储备"]
    sheet = result.sheets[0]
    assert sheet.state == "visible"
    assert sheet.used_range == "A1:C4"
    assert sheet.freeze_panes == "A2"
    assert sheet.merged_ranges == ["A4:B4"]
    assert sheet.header_candidates == [1]
    assert sheet.cells[0][0].address == "A1"
    assert sheet.cells[0][0].value == "姓名"
    assert sheet.cells[1][2].value == "2026-07-01"
    assert sheet.cells[2][2].is_formula is True


def test_explicitly_reads_hidden_sheet(workbook_file: Path) -> None:
    result = WorkbookReader(max_rows=50, max_columns=20).read(
        workbook_file,
        filename="book.xlsx",
        sheet_names=["内部"],
        max_rows=None,
    )

    assert result.sheets[0].state == "hidden"
    assert result.sheets[0].cells[0][0].value == "secret"


def test_missing_requested_sheet_returns_stable_error(workbook_file: Path) -> None:
    with pytest.raises(DocumentProcessorError) as exc_info:
        WorkbookReader(max_rows=50, max_columns=20).read(
            workbook_file,
            filename="book.xlsx",
            sheet_names=["missing"],
            max_rows=None,
        )

    assert exc_info.value.code is ErrorCode.SHEET_NOT_FOUND


def test_row_limit_truncates_result_with_warning(workbook_file: Path) -> None:
    result = WorkbookReader(max_rows=50, max_columns=20).read(
        workbook_file,
        filename="book.xlsx",
        sheet_names=["人才储备"],
        max_rows=2,
    )

    assert len(result.sheets[0].cells) == 2
    assert result.warnings == ["ROWS_TRUNCATED:人才储备"]


def test_reads_selected_a1_range_with_real_row_numbers(workbook_file: Path) -> None:
    result = WorkbookReader(max_rows=50, max_columns=20).read(
        workbook_file,
        filename="book.xlsx",
        sheet_names=["人才储备"],
        max_rows=None,
        ranges={"人才储备": "B2:C3"},
    )

    sheet = result.sheets[0]
    assert sheet.selected_range == "B2:C3"
    assert [[cell.address for cell in row] for row in sheet.cells] == [
        ["B2", "C2"],
        ["B3", "C3"],
    ]
    assert sheet.cells[0][0].value == "13800000000"
