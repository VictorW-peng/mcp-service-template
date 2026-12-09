"""Convert deterministic workbook reads into model-friendly content."""

from __future__ import annotations

from app.modules.excel.schemas import ExcelContentResult, WorkbookReadResult


class WorkbookContentFormatter:
    def format(self, result: WorkbookReadResult, *, output_format: str) -> ExcelContentResult:
        if output_format == "json":
            return ExcelContentResult(
                filename=result.filename,
                output_format="json",
                sheets=result.sheets,
                warnings=result.warnings,
            )
        return ExcelContentResult(
            filename=result.filename,
            output_format="markdown",
            content=self._markdown(result),
            warnings=result.warnings,
        )

    def _markdown(self, result: WorkbookReadResult) -> str:
        lines = [f"# {self._escape(result.filename)}"]
        for sheet in result.sheets:
            lines.extend(
                [
                    "",
                    f"## {self._escape(sheet.name)}",
                    "",
                    f"- 工作表状态：`{self._escape(sheet.state)}`",
                    f"- 已使用区域：`{self._escape(sheet.used_range)}`",
                    f"- 返回区域：`{self._escape(sheet.selected_range or sheet.used_range)}`",
                ]
            )
            if sheet.merged_ranges:
                lines.append(
                    f"- 合并区域：{', '.join(f'`{self._escape(item)}`' for item in sheet.merged_ranges)}"
                )
            if not sheet.cells:
                lines.extend(["", "该工作表没有可返回的单元格。"])
                continue
            width = max((len(row) for row in sheet.cells), default=0)
            column_labels = [
                row[index].address.rstrip("0123456789")
                for index in range(width)
                for row in sheet.cells[:1]
                if index < len(row)
            ]
            lines.extend(
                [
                    "",
                    "| 行号 | " + " | ".join(column_labels) + " |",
                    "| --- | " + " | ".join("---" for _ in column_labels) + " |",
                ]
            )
            for row in sheet.cells:
                row_number = row[0].address.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ") if row else ""
                values = [self._escape(cell.value) for cell in row]
                values.extend([""] * (width - len(values)))
                lines.append(f"| {row_number} | " + " | ".join(values) + " |")
        if result.warnings:
            lines.extend(["", "## 告警", ""])
            lines.extend(f"- `{self._escape(item)}`" for item in result.warnings)
        return "\n".join(lines)

    @staticmethod
    def _escape(value: object) -> str:
        if value is None:
            return ""
        return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", "<br>")
