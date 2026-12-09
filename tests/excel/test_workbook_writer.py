from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill
from openpyxl.workbook.defined_name import DefinedName
import pytest

from app.modules.excel.schemas import FillExcelTemplateInput
from app.modules.excel.errors import DocumentProcessorError, ErrorCode
from app.modules.excel.integrity_checker import WorkbookIntegrityChecker
from app.modules.excel.workbook_writer import WorkbookWriter


@pytest.fixture
def workbook_file(tmp_path: Path) -> Path:
    path = tmp_path / "book.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "人才储备"
    sheet.append([" 姓名 ", "电话", "显示名"])
    sheet.append(["Existing", "13700000000", '=A2&"-"&B2'])
    sheet["A2"].fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    workbook.save(path)
    workbook.close()
    return path


def test_appends_rows_by_exact_trimmed_header_and_copies_formula(
    workbook_file: Path,
    tmp_path: Path,
) -> None:
    output = tmp_path / "output.xlsx"

    outcome = WorkbookWriter().append_rows(
        workbook_file,
        output,
        sheet_name="人才储备",
        header_row=1,
        rows=[{"姓名": "Alice", "电话": "13800000000"}],
    )

    workbook = load_workbook(output, data_only=False)
    sheet = workbook["人才储备"]
    assert sheet["A3"].value == "Alice"
    assert sheet["B3"].value == "13800000000"
    assert sheet["C3"].value == '=A3&"-"&B3'
    assert sheet["A3"].style_id == sheet["A2"].style_id
    workbook.close()
    assert outcome.written_cells == ["A3", "B3", "C3"]
    assert outcome.warnings == ["TEMPLATE_FORMULA_COPIED:C3"]


@pytest.mark.parametrize("headers", [["姓名", "姓名"], ["姓名", "电话"]])
def test_rejects_duplicate_or_missing_requested_headers(
    headers: list[str],
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.xlsx"
    output = tmp_path / "output.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(headers)
    workbook.save(source)
    workbook.close()

    with pytest.raises(DocumentProcessorError) as exc_info:
        WorkbookWriter().append_rows(
            source,
            output,
            sheet_name="Sheet",
            header_row=1,
            rows=[{"姓名": "Alice", "邮箱": "a@example.com"}],
        )

    assert exc_info.value.code is ErrorCode.HEADER_NOT_FOUND
    assert not output.exists()


def test_writes_explicit_cells_and_preserves_other_values(
    workbook_file: Path,
    tmp_path: Path,
) -> None:
    output = tmp_path / "output.xlsx"

    outcome = WorkbookWriter().write_cells(
        workbook_file,
        output,
        sheet_name="人才储备",
        writes=[("B2", "13900000000")],
    )

    workbook = load_workbook(output, data_only=False)
    sheet = workbook["人才储备"]
    assert sheet["A2"].value == "Existing"
    assert sheet["B2"].value == "13900000000"
    assert sheet["C2"].value == '=A2&"-"&B2'
    workbook.close()
    assert outcome.written_cells == ["B2"]


def test_rejects_formula_merged_and_protected_targets(tmp_path: Path) -> None:
    source = tmp_path / "source.xlsx"
    output = tmp_path / "output.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "=1+1"
    sheet.merge_cells("B1:C1")
    sheet["B1"] = "merged"
    workbook.save(source)
    workbook.close()

    writer = WorkbookWriter()
    for cell in ("A1", "C1"):
        with pytest.raises(DocumentProcessorError) as exc_info:
            writer.write_cells(source, output, sheet_name="Sheet", writes=[(cell, "x")])
        assert exc_info.value.code is ErrorCode.CELL_WRITE_REJECTED

    workbook = load_workbook(source)
    workbook["Sheet"].protection.sheet = True
    workbook.save(source)
    workbook.close()
    with pytest.raises(DocumentProcessorError) as exc_info:
        writer.write_cells(source, output, sheet_name="Sheet", writes=[("D1", "x")])
    assert exc_info.value.code is ErrorCode.CELL_WRITE_REJECTED


def test_fills_template_with_all_controlled_operation_types(tmp_path: Path) -> None:
    source = tmp_path / "template.xlsx"
    output = tmp_path / "filled.xlsx"
    workbook = Workbook()
    report = workbook.active
    report.title = "报表"
    report["A1"] = "原标题"
    report["B2"] = "=1+1"
    details = workbook.create_sheet("明细")
    details.append(["姓名", "金额"])
    details.append(["Existing", 1])
    workbook.defined_names.add(
        DefinedName("ReportTitle", attr_text="'报表'!$A$1")
    )
    workbook.save(source)
    workbook.close()
    request = FillExcelTemplateInput(
        template_url="http://dify.example/template",
        filename="template.xlsx",
        operations=[
            {"type": "fill_named_ranges", "values": {"ReportTitle": "七月报表"}},
            {
                "type": "set_cells",
                "sheet_name": "报表",
                "writes": [{"cell": "D2", "value": "已确认"}],
            },
            {
                "type": "append_rows",
                "sheet_name": "明细",
                "header_row": 1,
                "rows": [{"姓名": "Alice", "金额": 10}],
            },
            {
                "type": "replace_range",
                "sheet_name": "报表",
                "start_cell": "A3",
                "rows": [["部门", "金额"], ["研发", 20]],
            },
        ],
    )

    checker = WorkbookIntegrityChecker()
    snapshot = checker.capture(source)
    outcome = WorkbookWriter().fill_template(
        source,
        output,
        operations=request.operations,
    )
    checker.verify(snapshot, output, allowed_cells=set(outcome.written_cells))

    workbook = load_workbook(output, data_only=False)
    assert workbook["报表"]["A1"].value == "七月报表"
    assert workbook["报表"]["B2"].value == "=1+1"
    assert workbook["报表"]["D2"].value == "已确认"
    assert workbook["报表"]["A4"].value == "研发"
    assert workbook["明细"]["A3"].value == "Alice"
    workbook.close()
    assert outcome.modified_sheets == ["报表", "明细"]
    assert "报表!A1" in outcome.written_cells
    assert "明细!B3" in outcome.written_cells


def test_template_fill_rejects_duplicate_target_cells(tmp_path: Path) -> None:
    source = tmp_path / "template.xlsx"
    output = tmp_path / "filled.xlsx"
    workbook = Workbook()
    workbook.save(source)
    workbook.close()
    request = FillExcelTemplateInput(
        template_url="http://dify.example/template",
        filename="template.xlsx",
        operations=[
            {
                "type": "set_cells",
                "sheet_name": "Sheet",
                "writes": [{"cell": "A1", "value": "one"}],
            },
            {
                "type": "replace_range",
                "sheet_name": "Sheet",
                "start_cell": "A1",
                "rows": [["two"]],
            },
        ],
    )

    with pytest.raises(DocumentProcessorError) as exc_info:
        WorkbookWriter().fill_template(
            source,
            output,
            operations=request.operations,
        )

    assert exc_info.value.code is ErrorCode.INVALID_REQUEST
    assert not output.exists()
