"""Deterministic workbook row and cell writes."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.formula.translate import Translator
from openpyxl.utils import coordinate_to_tuple, range_boundaries

from app.modules.excel.schemas import (
    AppendRowsOperation,
    FillNamedRangesOperation,
    ReplaceRangeOperation,
    ScalarValue,
    SetCellsOperation,
    TemplateOperation,
)
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


@dataclass(frozen=True)
class WriteOutcome:
    written_cells: list[str]
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TemplateWriteOutcome:
    written_cells: list[str]
    modified_sheets: list[str]
    warnings: list[str] = field(default_factory=list)


class WorkbookWriter:
    def append_rows(
        self,
        source: Path,
        output: Path,
        *,
        sheet_name: str,
        header_row: int,
        rows: list[dict[str, ScalarValue]],
    ) -> WriteOutcome:
        workbook = self._load(source)
        try:
            sheet = self._sheet(workbook, sheet_name)
            written, warnings = self._append_rows_to_sheet(sheet, header_row, rows)
            workbook.save(output)
            return WriteOutcome(written_cells=written, warnings=warnings)
        finally:
            workbook.close()

    def write_cells(
        self,
        source: Path,
        output: Path,
        *,
        sheet_name: str,
        writes: list[tuple[str, ScalarValue]],
    ) -> WriteOutcome:
        workbook = self._load(source)
        try:
            sheet = self._sheet(workbook, sheet_name)
            written = self._write_cells_to_sheet(sheet, writes)
            workbook.save(output)
            return WriteOutcome(written_cells=written)
        finally:
            workbook.close()

    def fill_template(
        self,
        source: Path,
        output: Path,
        *,
        operations: list[TemplateOperation],
    ) -> TemplateWriteOutcome:
        workbook = self._load(source)
        try:
            written: list[str] = []
            seen: set[str] = set()
            modified_sheets: list[str] = []
            warnings: list[str] = []
            for operation in operations:
                if isinstance(operation, SetCellsOperation):
                    sheet = self._sheet(workbook, operation.sheet_name)
                    addresses = self._write_cells_to_sheet(
                        sheet,
                        [(item.cell, item.value) for item in operation.writes],
                    )
                elif isinstance(operation, AppendRowsOperation):
                    sheet = self._sheet(workbook, operation.sheet_name)
                    addresses, operation_warnings = self._append_rows_to_sheet(
                        sheet,
                        operation.header_row,
                        operation.rows,
                    )
                    warnings.extend(operation_warnings)
                elif isinstance(operation, FillNamedRangesOperation):
                    named_writes = self._named_range_writes(workbook, operation)
                    addresses = []
                    for sheet_name, address, value in named_writes:
                        sheet = self._sheet(workbook, sheet_name)
                        self._write_cells_to_sheet(sheet, [(address, value)])
                        self._add_target(
                            sheet_name,
                            address,
                            seen=seen,
                            written=written,
                            modified_sheets=modified_sheets,
                        )
                    continue
                else:
                    assert isinstance(operation, ReplaceRangeOperation)
                    sheet = self._sheet(workbook, operation.sheet_name)
                    addresses = self._replace_range(sheet, operation)

                for address in addresses:
                    self._add_target(
                        sheet.title,
                        address,
                        seen=seen,
                        written=written,
                        modified_sheets=modified_sheets,
                    )
            workbook.save(output)
            return TemplateWriteOutcome(
                written_cells=written,
                modified_sheets=modified_sheets,
                warnings=warnings,
            )
        finally:
            workbook.close()

    def _append_rows_to_sheet(
        self,
        sheet: Any,
        header_row: int,
        rows: list[dict[str, ScalarValue]],
    ) -> tuple[list[str], list[str]]:
        self._ensure_writable_sheet(sheet)
        headers = self._headers(sheet, header_row)
        requested = {key.strip() for row in rows for key in row}
        if not requested.issubset(headers) or len(headers) != len(set(headers)):
            raise DocumentProcessorError(
                ErrorCode.HEADER_NOT_FOUND,
                "请求表头不存在、重复或不明确。",
            )

        append_row = self._append_row(sheet, header_row)
        style_source_row = append_row - 1 if append_row > header_row + 1 else None
        written: list[str] = []
        warnings: list[str] = []
        for offset, row_values in enumerate(rows):
            target_row = append_row + offset
            source_row = target_row - 1 if offset else style_source_row
            if source_row is not None:
                self._copy_row_style(
                    sheet,
                    source_row,
                    target_row,
                    max(headers.values(), default=0),
                )
            normalized = {key.strip(): value for key, value in row_values.items()}
            for header, column in headers.items():
                target = sheet.cell(target_row, column)
                if header in normalized:
                    self._reject_formula_value(normalized[header])
                    target.value = normalized[header]
                    written.append(target.coordinate)
                elif source_row is not None:
                    source_cell = sheet.cell(source_row, column)
                    if source_cell.data_type == "f" and source_cell.value:
                        target.value = Translator(
                            source_cell.value,
                            origin=source_cell.coordinate,
                        ).translate_formula(target.coordinate)
                        written.append(target.coordinate)
                        warnings.append(f"TEMPLATE_FORMULA_COPIED:{target.coordinate}")
        return written, warnings

    def _write_cells_to_sheet(
        self,
        sheet: Any,
        writes: list[tuple[str, ScalarValue]],
    ) -> list[str]:
        self._ensure_writable_sheet(sheet)
        for address, value in writes:
            target = sheet[address]
            if target.data_type == "f" or self._is_non_anchor_merged_cell(sheet, address):
                self._rejected()
            self._reject_formula_value(value)
        for address, value in writes:
            sheet[address].value = value
        return [address for address, _ in writes]

    def _replace_range(self, sheet: Any, operation: ReplaceRangeOperation) -> list[str]:
        start_row, start_column = coordinate_to_tuple(operation.start_cell)
        writes: list[tuple[str, ScalarValue]] = []
        for row_offset, values in enumerate(operation.rows):
            for column_offset, value in enumerate(values):
                row = start_row + row_offset
                column = start_column + column_offset
                if row > 1_048_576 or column > 16_384:
                    raise DocumentProcessorError(
                        ErrorCode.INVALID_REQUEST,
                        "替换区域超出 Excel 工作表边界。",
                    )
                writes.append((sheet.cell(row, column).coordinate, value))
        return self._write_cells_to_sheet(sheet, writes)

    def _named_range_writes(
        self,
        workbook: Any,
        operation: FillNamedRangesOperation,
    ) -> list[tuple[str, str, ScalarValue]]:
        writes: list[tuple[str, str, ScalarValue]] = []
        for name, value in operation.values.items():
            definition = workbook.defined_names.get(name)
            try:
                destinations = list(definition.destinations) if definition is not None else []
            except Exception:
                destinations = []
            if len(destinations) != 1:
                self._rejected()
            sheet_name, coordinate = destinations[0]
            min_column, min_row, max_column, max_row = range_boundaries(coordinate)
            if min_column != max_column or min_row != max_row:
                self._rejected()
            sheet = self._sheet(workbook, sheet_name)
            address = sheet.cell(min_row, min_column).coordinate
            writes.append((sheet_name, address, value))
        return writes

    @staticmethod
    def _add_target(
        sheet_name: str,
        address: str,
        *,
        seen: set[str],
        written: list[str],
        modified_sheets: list[str],
    ) -> None:
        key = f"{sheet_name}!{address}"
        if key in seen:
            raise DocumentProcessorError(
                ErrorCode.INVALID_REQUEST,
                "模板操作包含重复的目标单元格。",
            )
        seen.add(key)
        written.append(key)
        if sheet_name not in modified_sheets:
            modified_sheets.append(sheet_name)

    @staticmethod
    def _ensure_writable_sheet(sheet: Any) -> None:
        if sheet.protection.sheet:
            WorkbookWriter._rejected()

    @staticmethod
    def _load(path: Path) -> Any:
        try:
            return load_workbook(path, data_only=False, keep_links=False)
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.WORKBOOK_PARSE_FAILED,
                "Excel 工作簿无法读取。",
            ) from None

    @staticmethod
    def _sheet(workbook: Any, name: str) -> Any:
        if name not in workbook.sheetnames:
            raise DocumentProcessorError(ErrorCode.SHEET_NOT_FOUND, "指定的工作表不存在。")
        return workbook[name]

    @staticmethod
    def _headers(sheet: Any, header_row: int) -> dict[str, int]:
        values: list[str] = []
        mapping: dict[str, int] = {}
        for column in range(1, sheet.max_column + 1):
            value = sheet.cell(header_row, column).value
            if value in (None, ""):
                continue
            header = str(value).strip()
            values.append(header)
            mapping[header] = column
        if len(values) != len(set(values)):
            raise DocumentProcessorError(
                ErrorCode.HEADER_NOT_FOUND,
                "请求表头不存在、重复或不明确。",
            )
        return mapping

    @staticmethod
    def _append_row(sheet: Any, header_row: int) -> int:
        for row in range(sheet.max_row, header_row, -1):
            if any(sheet.cell(row, column).value not in (None, "") for column in range(1, sheet.max_column + 1)):
                return row + 1
        return header_row + 1

    @staticmethod
    def _copy_row_style(sheet: Any, source_row: int, target_row: int, max_column: int) -> None:
        for column in range(1, max_column + 1):
            source = sheet.cell(source_row, column)
            target = sheet.cell(target_row, column)
            if source.has_style:
                target._style = copy(source._style)
            if source.number_format:
                target.number_format = source.number_format

    @staticmethod
    def _is_non_anchor_merged_cell(sheet: Any, address: str) -> bool:
        for merged in sheet.merged_cells.ranges:
            if address in merged:
                return address != merged.start_cell.coordinate
        return False

    @staticmethod
    def _reject_formula_value(value: ScalarValue) -> None:
        if isinstance(value, str) and value.lstrip().startswith("="):
            WorkbookWriter._rejected()

    @staticmethod
    def _rejected() -> None:
        raise DocumentProcessorError(
            ErrorCode.CELL_WRITE_REJECTED,
            "目标单元格不允许写入。",
        )
