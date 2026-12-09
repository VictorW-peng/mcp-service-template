import pytest
from pydantic import ValidationError

from app.modules.excel.schemas import (
    ContentToExcelInput,
    ExcelToContentInput,
    FillExcelTemplateInput,
    ReadExcelInput,
    WriteExcelCellsInput,
    WriteExcelRowsInput,
)


def test_excel_to_content_normalizes_ranges_and_checks_selected_sheets() -> None:
    request = ExcelToContentInput(
        file_url="http://dify.example/a",
        filename="book.xlsx",
        sheet_names=["数据"],
        ranges={" 数据 ": "$a$2:$b$20"},
        output_format="markdown",
    )

    assert request.ranges == {"数据": "A2:B20"}
    assert request.output_format == "markdown"

    with pytest.raises(ValidationError):
        ExcelToContentInput(
            file_url="http://dify.example/a",
            filename="book.xlsx",
            sheet_names=["数据"],
            ranges={"其他": "A1:B2"},
        )
    with pytest.raises(ValidationError):
        ExcelToContentInput(
            file_url="http://dify.example/a",
            filename="book.xlsx",
            ranges={"数据": "B2:A1"},
        )


def test_content_to_excel_requires_unique_columns_and_known_row_keys() -> None:
    request = ContentToExcelInput(
        filename="report.xlsx",
        sheets=[
            {
                "name": "汇总",
                "columns": [
                    {"key": "date", "title": "日期", "data_type": "date"},
                    {"key": "amount", "title": "金额", "data_type": "number"},
                ],
                "rows": [{"date": "2026-07-18", "amount": 12.5}],
            }
        ],
    )

    assert request.sheets[0].columns[1].key == "amount"

    with pytest.raises(ValidationError):
        ContentToExcelInput(
            filename="report.xlsx",
            sheets=[
                {
                    "name": "汇总",
                    "columns": [{"key": "name", "title": "姓名"}],
                    "rows": [{"unknown": "Alice"}],
                }
            ],
        )

    with pytest.raises(ValidationError):
        ContentToExcelInput(
            filename="report.xlsx",
            sheets=[
                {
                    "name": "invalid/name",
                    "columns": [{"key": "name", "title": "姓名"}],
                }
            ],
        )


def test_fill_template_accepts_discriminated_operations_and_rejects_formulas() -> None:
    request = FillExcelTemplateInput(
        template_url="http://dify.example/a",
        filename="template.xlsx",
        operations=[
            {
                "type": "set_cells",
                "sheet_name": "报表",
                "writes": [{"cell": "b2", "value": "已完成"}],
            },
            {
                "type": "replace_range",
                "sheet_name": "明细",
                "start_cell": "a2",
                "rows": [["Alice", 10], ["Bob", 20]],
            },
        ],
    )

    assert request.operations[0].type == "set_cells"
    assert request.operations[1].start_cell == "A2"

    with pytest.raises(ValidationError):
        FillExcelTemplateInput(
            template_url="http://dify.example/a",
            filename="template.xlsx",
            operations=[
                {
                    "type": "fill_named_ranges",
                    "values": {"ReportTitle": "=NOW()"},
                }
            ],
        )


def test_read_input_normalizes_and_deduplicates_sheet_names() -> None:
    request = ReadExcelInput(
        file_url="http://dify.example/a",
        filename="book.xlsx",
        sheet_names=[" Sheet1 ", "Sheet1", "数据"],
        max_rows=20,
    )

    assert request.sheet_names == ["Sheet1", "数据"]


@pytest.mark.parametrize(
    "filename",
    ["book.xls", "dir/book.xlsx", "..\\book.xlsx", "book?.xlsx", ""],
)
def test_inputs_reject_unsupported_or_path_filenames(filename: str) -> None:
    with pytest.raises(ValidationError):
        ReadExcelInput(file_url="http://dify.example/a", filename=filename)


def test_write_cells_accepts_only_single_a1_addresses() -> None:
    request = WriteExcelCellsInput(
        file_url="http://dify.example/a",
        filename="a.xlsx",
        sheet_name="Sheet1",
        writes=[{"cell": "b2", "value": "Alice"}],
    )
    assert request.writes[0].cell == "B2"

    for invalid in ("A1:B2", "1:1", "A:A", "R1C1", "XFE1"):
        with pytest.raises(ValidationError):
            WriteExcelCellsInput(
                file_url="http://dify.example/a",
                filename="a.xlsx",
                sheet_name="Sheet1",
                writes=[{"cell": invalid, "value": "x"}],
            )


def test_write_rows_require_non_empty_objects_and_append_mode() -> None:
    with pytest.raises(ValidationError):
        WriteExcelRowsInput(
            file_url="http://dify.example/a",
            filename="a.xlsx",
            sheet_name="Sheet1",
            header_row=1,
            rows=[{}],
            mode="append",
        )
    with pytest.raises(ValidationError):
        WriteExcelRowsInput(
            file_url="http://dify.example/a",
            filename="a.xlsx",
            sheet_name="Sheet1",
            header_row=1,
            rows=[{"姓名": "Alice"}],
            mode="replace",
        )


def test_write_inputs_reject_formula_values() -> None:
    with pytest.raises(ValidationError):
        WriteExcelCellsInput(
            file_url="http://dify.example/a",
            filename="a.xlsx",
            sheet_name="Sheet1",
            writes=[{"cell": "A1", "value": "=SUM(B1:B2)"}],
        )
    with pytest.raises(ValidationError):
        WriteExcelRowsInput(
            file_url="http://dify.example/a",
            filename="a.xlsx",
            sheet_name="Sheet1",
            header_row=1,
            rows=[{"总计": "=SUM(B1:B2)"}],
        )


@pytest.mark.parametrize("prefix", ["/absolute", "\\absolute", "C:/windows", "https://host/path"])
def test_write_inputs_reject_absolute_or_url_output_prefix(prefix: str) -> None:
    with pytest.raises(ValidationError):
        WriteExcelCellsInput(
            file_url="http://dify.example/a",
            filename="a.xlsx",
            sheet_name="Sheet1",
            writes=[{"cell": "A1", "value": "x"}],
            output_prefix=prefix,
        )
