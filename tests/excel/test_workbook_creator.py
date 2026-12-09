from pathlib import Path

from openpyxl import load_workbook
import pytest

from app.modules.excel.schemas import ContentToExcelInput
from app.modules.excel.errors import DocumentProcessorError, ErrorCode
from app.modules.excel.workbook_creator import WorkbookCreator


def test_creates_typed_styled_multisheet_workbook(tmp_path: Path) -> None:
    output = tmp_path / "report.xlsx"
    request = ContentToExcelInput(
        filename="report.xlsx",
        sheets=[
            {
                "name": "销售",
                "columns": [
                    {"key": "date", "title": "日期", "data_type": "date"},
                    {
                        "key": "amount",
                        "title": "金额",
                        "data_type": "number",
                        "number_format": "#,##0.00",
                    },
                ],
                "rows": [{"date": "2026-07-18", "amount": 12000.5}],
            },
            {
                "name": "说明",
                "columns": [{"key": "text", "title": "内容"}],
                "rows": [{"text": "自动生成"}],
                "auto_filter": False,
            },
        ],
    )

    sheets = WorkbookCreator().create(output, request)

    workbook = load_workbook(output)
    assert sheets == ["销售", "说明"]
    assert workbook.sheetnames == sheets
    assert workbook["销售"]["A2"].value.date().isoformat() == "2026-07-18"
    assert workbook["销售"]["B2"].value == 12000.5
    assert workbook["销售"]["B2"].number_format == "#,##0.00"
    assert workbook["销售"].freeze_panes == "A2"
    assert workbook["销售"].auto_filter.ref == "A1:B2"
    assert workbook["销售"]["A1"].font.bold is True
    workbook.close()


def test_rejects_value_that_does_not_match_declared_type(tmp_path: Path) -> None:
    request = ContentToExcelInput(
        filename="report.xlsx",
        sheets=[
            {
                "name": "销售",
                "columns": [{"key": "amount", "title": "金额", "data_type": "number"}],
                "rows": [{"amount": "not-a-number"}],
            }
        ],
    )

    with pytest.raises(DocumentProcessorError) as exc_info:
        WorkbookCreator().create(tmp_path / "report.xlsx", request)

    assert exc_info.value.code is ErrorCode.INVALID_REQUEST
