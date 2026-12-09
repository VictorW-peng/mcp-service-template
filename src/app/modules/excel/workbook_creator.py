"""Create bounded Excel workbooks from typed tabular content."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.modules.excel.schemas import ContentToExcelInput, ExcelColumnDefinition, ScalarValue
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class WorkbookCreator:
    def create(self, output: Path, request: ContentToExcelInput) -> list[str]:
        workbook = Workbook()
        workbook.remove(workbook.active)
        try:
            for sheet_payload in request.sheets:
                sheet = workbook.create_sheet(sheet_payload.name)
                for column_index, column in enumerate(sheet_payload.columns, start=1):
                    cell = sheet.cell(1, column_index, column.title)
                    if request.style_template == "company-default":
                        cell.font = Font(bold=True, color="FFFFFF")
                        cell.fill = PatternFill(fill_type="solid", fgColor="4472C4")
                        cell.alignment = Alignment(horizontal="center", vertical="center")
                    sheet.column_dimensions[get_column_letter(column_index)].width = (
                        column.width or self._default_width(column)
                    )
                for row_index, row_payload in enumerate(sheet_payload.rows, start=2):
                    for column_index, column in enumerate(sheet_payload.columns, start=1):
                        cell = sheet.cell(
                            row_index,
                            column_index,
                            self._coerce(row_payload.get(column.key), column),
                        )
                        if column.number_format:
                            cell.number_format = column.number_format
                        elif column.data_type == "date":
                            cell.number_format = "yyyy-mm-dd"
                        elif column.data_type == "datetime":
                            cell.number_format = "yyyy-mm-dd hh:mm:ss"
                if sheet_payload.freeze_header:
                    sheet.freeze_panes = "A2"
                if sheet_payload.auto_filter:
                    last_column = get_column_letter(len(sheet_payload.columns))
                    last_row = max(len(sheet_payload.rows) + 1, 1)
                    sheet.auto_filter.ref = f"A1:{last_column}{last_row}"
            workbook.save(output)
            return [sheet.name for sheet in request.sheets]
        except DocumentProcessorError:
            raise
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.INVALID_REQUEST,
                "Excel 创建参数无法转换为工作簿。",
            ) from None
        finally:
            workbook.close()

    @staticmethod
    def _default_width(column: ExcelColumnDefinition) -> float:
        if column.data_type in {"date", "datetime"}:
            return 20
        return min(max(len(column.title) * 2 + 4, 12), 40)

    @staticmethod
    def _coerce(value: ScalarValue, column: ExcelColumnDefinition) -> Any:
        if value is None or column.data_type == "auto":
            return value
        try:
            if column.data_type == "string":
                return str(value)
            if column.data_type == "integer" and not isinstance(value, bool):
                converted = int(value)
                if isinstance(value, float) and not value.is_integer():
                    raise ValueError
                return converted
            if column.data_type == "number" and not isinstance(value, bool):
                return float(value)
            if column.data_type == "boolean" and isinstance(value, bool):
                return value
            if column.data_type == "date" and isinstance(value, str):
                return date.fromisoformat(value)
            if column.data_type == "datetime" and isinstance(value, str):
                return datetime.fromisoformat(value)
        except (TypeError, ValueError, OverflowError):
            pass
        raise DocumentProcessorError(
            ErrorCode.INVALID_REQUEST,
            f"列 {column.key} 的值不符合声明的数据类型。",
        )
