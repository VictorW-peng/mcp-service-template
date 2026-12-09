"""Read bounded workbook structure without business interpretation."""

from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.worksheet.worksheet import Worksheet

from app.modules.excel.schemas import ExcelCell, ExcelSheet, ScalarValue, WorkbookReadResult
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class WorkbookReader:
    def __init__(self, *, max_rows: int, max_columns: int) -> None:
        self.max_rows = max_rows
        self.max_columns = max_columns

    def read(
        self,
        path: Path,
        *,
        filename: str,
        sheet_names: list[str] | None,
        max_rows: int | None,
        ranges: dict[str, str] | None = None,
    ) -> WorkbookReadResult:
        try:
            workbook = load_workbook(
                path,
                read_only=False,
                data_only=False,
                keep_links=False,
            )
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.WORKBOOK_PARSE_FAILED,
                "Excel 工作簿无法读取。",
            ) from None

        try:
            selected_names = sheet_names or (list(ranges) if ranges else None)
            selected = self._select_sheets(workbook, selected_names)
            row_limit = min(max_rows or self.max_rows, self.max_rows)
            warnings: list[str] = []
            sheets = [
                self._read_sheet(
                    sheet,
                    row_limit=row_limit,
                    cell_range=ranges.get(sheet.title) if ranges else None,
                    warnings=warnings,
                )
                for sheet in selected
            ]
            return WorkbookReadResult(filename=filename, sheets=sheets, warnings=warnings)
        finally:
            workbook.close()

    @staticmethod
    def _select_sheets(workbook: Any, sheet_names: list[str] | None) -> list[Worksheet]:
        if sheet_names is None:
            return [sheet for sheet in workbook.worksheets if sheet.sheet_state == "visible"]
        missing = [name for name in sheet_names if name not in workbook.sheetnames]
        if missing:
            raise DocumentProcessorError(
                ErrorCode.SHEET_NOT_FOUND,
                "指定的工作表不存在。",
            )
        return [workbook[name] for name in sheet_names]

    def _read_sheet(
        self,
        sheet: Worksheet,
        *,
        row_limit: int,
        cell_range: str | None,
        warnings: list[str],
    ) -> ExcelSheet:
        if cell_range:
            min_column, min_row, requested_max_column, requested_max_row = range_boundaries(
                cell_range
            )
        else:
            min_column, min_row = 1, 1
            requested_max_column = max(sheet.max_column, 1)
            requested_max_row = max(sheet.max_row, 1)

        max_row = min(requested_max_row, min_row + row_limit - 1)
        max_column = min(requested_max_column, min_column + self.max_columns - 1)
        if requested_max_row > max_row:
            warnings.append(f"ROWS_TRUNCATED:{sheet.title}")
        if requested_max_column > max_column:
            warnings.append(f"COLUMNS_TRUNCATED:{sheet.title}")

        cells: list[list[ExcelCell]] = []
        raw_values: list[list[ScalarValue]] = []
        for row in sheet.iter_rows(
            min_row=min_row,
            max_row=max_row,
            min_col=min_column,
            max_col=max_column,
        ):
            cell_row: list[ExcelCell] = []
            value_row: list[ScalarValue] = []
            for cell in row:
                value = self._serialize_value(cell.value)
                value_row.append(value)
                cell_row.append(
                    ExcelCell(
                        address=cell.coordinate,
                        value=value,
                        data_type=str(cell.data_type),
                        is_formula=cell.data_type == "f",
                    )
                )
            cells.append(cell_row)
            raw_values.append(value_row)

        freeze_panes = sheet.freeze_panes
        return ExcelSheet(
            name=sheet.title,
            state=sheet.sheet_state,
            used_range=sheet.calculate_dimension(),
            selected_range=(
                f"{get_column_letter(min_column)}{min_row}:"
                f"{get_column_letter(max_column)}{max_row}"
            ),
            max_row=max(sheet.max_row, 1),
            max_column=max(sheet.max_column, 1),
            merged_ranges=[str(item) for item in sheet.merged_cells.ranges],
            freeze_panes=(
                freeze_panes.coordinate
                if hasattr(freeze_panes, "coordinate")
                else str(freeze_panes)
                if freeze_panes
                else None
            ),
            header_candidates=self._header_candidates(raw_values, start_row=min_row),
            cells=cells,
        )

    @staticmethod
    def _header_candidates(rows: list[list[ScalarValue]], *, start_row: int = 1) -> list[int]:
        candidates: list[int] = []
        for index, row in enumerate(rows[:-1]):
            non_empty = [value for value in row if value not in (None, "")]
            if not non_empty or len(non_empty) * 2 < len(row):
                continue
            text_count = sum(isinstance(value, str) for value in non_empty)
            next_has_data = any(value not in (None, "") for value in rows[index + 1])
            if text_count * 2 >= len(non_empty) and next_has_data:
                candidates.append(start_row + index)
                break
        return candidates

    @staticmethod
    def _serialize_value(value: Any) -> ScalarValue:
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, datetime) and value.time() == time.min:
            return value.date().isoformat()
        if isinstance(value, (datetime, date, time)):
            return value.isoformat()
        return str(value)
