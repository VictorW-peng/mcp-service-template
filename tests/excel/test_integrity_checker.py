from pathlib import Path

from openpyxl import Workbook, load_workbook
import pytest

from app.modules.excel.errors import DocumentProcessorError, ErrorCode
from app.modules.excel.integrity_checker import WorkbookIntegrityChecker


def make_workbook(path: Path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["姓名", "显示名"])
    sheet.append(["Alice", '=A2&"!"'])
    sheet.freeze_panes = "A2"
    workbook.save(path)
    workbook.close()


def test_allows_only_declared_target_changes(tmp_path: Path) -> None:
    source = tmp_path / "source.xlsx"
    output = tmp_path / "output.xlsx"
    make_workbook(source)
    snapshot = WorkbookIntegrityChecker().capture(source)
    workbook = load_workbook(source)
    workbook["Sheet1"]["A2"] = "Bob"
    workbook.save(output)
    workbook.close()

    WorkbookIntegrityChecker().verify(snapshot, output, allowed_cells={"Sheet1!A2"})


def test_rejects_non_target_formula_change(tmp_path: Path) -> None:
    source = tmp_path / "source.xlsx"
    output = tmp_path / "output.xlsx"
    make_workbook(source)
    checker = WorkbookIntegrityChecker()
    snapshot = checker.capture(source)
    workbook = load_workbook(source)
    workbook["Sheet1"]["B2"] = "changed"
    workbook.save(output)
    workbook.close()

    with pytest.raises(DocumentProcessorError) as exc_info:
        checker.verify(snapshot, output, allowed_cells={"Sheet1!A2"})

    assert exc_info.value.code is ErrorCode.WORKBOOK_INTEGRITY_FAILED


def test_rejects_structure_change(tmp_path: Path) -> None:
    source = tmp_path / "source.xlsx"
    output = tmp_path / "output.xlsx"
    make_workbook(source)
    checker = WorkbookIntegrityChecker()
    snapshot = checker.capture(source)
    workbook = load_workbook(source)
    workbook.create_sheet("Unexpected")
    workbook.save(output)
    workbook.close()

    with pytest.raises(DocumentProcessorError) as exc_info:
        checker.verify(snapshot, output, allowed_cells=set())

    assert exc_info.value.code is ErrorCode.WORKBOOK_INTEGRITY_FAILED
