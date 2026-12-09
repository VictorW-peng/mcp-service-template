"""Verify that workbook writes do not mutate unrelated content or structure."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.modules.excel.errors import DocumentProcessorError, ErrorCode


@dataclass(frozen=True)
class SheetSnapshot:
    title: str
    state: str
    freeze_panes: str | None
    merged_ranges: tuple[str, ...]
    protection: bool
    cells: dict[str, tuple[Any, str, int]]


@dataclass(frozen=True)
class WorkbookSnapshot:
    sheets: tuple[SheetSnapshot, ...]


class WorkbookIntegrityChecker:
    def capture(self, path: Path) -> WorkbookSnapshot:
        workbook = self._load(path)
        try:
            return WorkbookSnapshot(
                sheets=tuple(self._sheet_snapshot(sheet) for sheet in workbook.worksheets)
            )
        finally:
            workbook.close()

    def verify(
        self,
        snapshot: WorkbookSnapshot,
        output: Path,
        *,
        allowed_cells: set[str],
    ) -> None:
        workbook = self._load(output)
        try:
            current = WorkbookSnapshot(
                sheets=tuple(self._sheet_snapshot(sheet) for sheet in workbook.worksheets)
            )
            if len(snapshot.sheets) != len(current.sheets):
                self._failed()
            for before, after in zip(snapshot.sheets, current.sheets, strict=True):
                if (
                    before.title != after.title
                    or before.state != after.state
                    or before.freeze_panes != after.freeze_panes
                    or before.merged_ranges != after.merged_ranges
                    or before.protection != after.protection
                ):
                    self._failed()
                for address, fingerprint in before.cells.items():
                    key = f"{before.title}!{address}"
                    if key not in allowed_cells and after.cells.get(address) != fingerprint:
                        self._failed()
                for address, fingerprint in after.cells.items():
                    key = f"{after.title}!{address}"
                    if address not in before.cells and key not in allowed_cells:
                        value, _, _ = fingerprint
                        if value not in (None, ""):
                            self._failed()
        finally:
            workbook.close()

    @staticmethod
    def _sheet_snapshot(sheet: Any) -> SheetSnapshot:
        cells: dict[str, tuple[Any, str, int]] = {}
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value not in (None, "") or cell.has_style:
                    cells[cell.coordinate] = (cell.value, str(cell.data_type), cell.style_id)
        freeze = sheet.freeze_panes
        return SheetSnapshot(
            title=sheet.title,
            state=sheet.sheet_state,
            freeze_panes=(
                freeze.coordinate
                if hasattr(freeze, "coordinate")
                else str(freeze)
                if freeze
                else None
            ),
            merged_ranges=tuple(str(item) for item in sheet.merged_cells.ranges),
            protection=bool(sheet.protection.sheet),
            cells=cells,
        )

    @staticmethod
    def _load(path: Path) -> Any:
        try:
            return load_workbook(path, data_only=False, keep_links=False)
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.WORKBOOK_INTEGRITY_FAILED,
                "输出工作簿完整性验证失败。",
            ) from None

    @staticmethod
    def _failed() -> None:
        raise DocumentProcessorError(
            ErrorCode.WORKBOOK_INTEGRITY_FAILED,
            "输出工作簿完整性验证失败。",
        )
