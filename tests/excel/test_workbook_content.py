from app.modules.excel.schemas import ExcelCell, ExcelSheet, WorkbookReadResult
from app.modules.excel.workbook_content import WorkbookContentFormatter


def workbook_result() -> WorkbookReadResult:
    return WorkbookReadResult(
        filename="report.xlsx",
        sheets=[
            ExcelSheet(
                name="销售|汇总",
                state="visible",
                used_range="A1:B2",
                selected_range="A1:B2",
                max_row=2,
                max_column=2,
                cells=[
                    [
                        ExcelCell(address="A1", value="客户", data_type="s"),
                        ExcelCell(address="B1", value="金额", data_type="s"),
                    ],
                    [
                        ExcelCell(address="A2", value="公司A", data_type="s"),
                        ExcelCell(address="B2", value=12000, data_type="n"),
                    ],
                ],
            )
        ],
    )


def test_json_content_returns_structured_sheets_without_duplicate_text() -> None:
    result = WorkbookContentFormatter().format(workbook_result(), output_format="json")

    assert result.sheets is not None
    assert result.content is None
    assert result.sheets[0].cells[1][1].value == 12000


def test_markdown_content_returns_escaped_table_without_duplicate_sheets() -> None:
    result = WorkbookContentFormatter().format(
        workbook_result(),
        output_format="markdown",
    )

    assert result.sheets is None
    assert result.content is not None
    assert "## 销售\\|汇总" in result.content
    assert "| 2 | 公司A | 12000 |" in result.content
