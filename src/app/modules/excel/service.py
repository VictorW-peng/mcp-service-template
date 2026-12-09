"""Application orchestration for bounded Excel reads and writes."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from app.clients.dify_file_client import DifyFileDownloadError, DifyFileTooLargeError
from app.modules.excel.config import ExcelProcessorSettings
from app.modules.excel.schemas import (
    AppendRowsOperation,
    ContentToExcelInput,
    ExcelContentResult,
    ExcelOutputResult,
    ExcelWriteResult,
    ExcelToContentInput,
    FillExcelTemplateInput,
    FillNamedRangesOperation,
    ReadExcelInput,
    ReplaceRangeOperation,
    SetCellsOperation,
    WorkbookReadResult,
    WriteExcelCellsInput,
    WriteExcelRowsInput,
)
from app.modules.excel.errors import DocumentProcessorError, ErrorCode


class ExcelService:
    def __init__(
        self,
        *,
        dify_files: Any,
        minio: Any,
        reader: Any,
        content_formatter: Any,
        creator: Any,
        writer: Any,
        integrity_checker: Any,
        settings: ExcelProcessorSettings,
    ) -> None:
        self.dify_files = dify_files
        self.minio = minio
        self.reader = reader
        self.content_formatter = content_formatter
        self.creator = creator
        self.writer = writer
        self.integrity_checker = integrity_checker
        self.settings = settings

    async def read(self, request: ReadExcelInput) -> WorkbookReadResult:
        data = await self._download(request.file_url)
        with TemporaryDirectory(prefix="excel-processor-") as temp_dir:
            source = Path(temp_dir) / "input.xlsx"
            source.write_bytes(data)
            return self.reader.read(
                source,
                filename=request.filename,
                sheet_names=request.sheet_names,
                max_rows=request.max_rows,
            )

    async def to_content(self, request: ExcelToContentInput) -> ExcelContentResult:
        data = await self._download(request.file_url)
        with TemporaryDirectory(prefix="excel-processor-") as temp_dir:
            source = Path(temp_dir) / "input.xlsx"
            source.write_bytes(data)
            result = self.reader.read(
                source,
                filename=request.filename,
                sheet_names=request.sheet_names,
                max_rows=request.max_rows,
                ranges=request.ranges,
            )
            return self.content_formatter.format(
                result,
                output_format=request.output_format,
            )

    async def create(self, request: ContentToExcelInput) -> ExcelOutputResult:
        self._validate_output_options(
            request.output_prefix,
            request.download_url_expiry_seconds,
        )
        if len(request.sheets) > self.settings.max_create_sheets:
            self._invalid_request("工作表数量超过服务允许范围。")
        if sum(len(sheet.rows) for sheet in request.sheets) > self.settings.max_create_rows:
            self._invalid_request("创建行数超过服务允许范围。")
        if any(
            len(sheet.columns) > self.settings.max_create_columns
            for sheet in request.sheets
        ):
            self._invalid_request("创建列数超过服务允许范围。")

        with TemporaryDirectory(prefix="excel-processor-") as temp_dir:
            output = Path(temp_dir) / "output.xlsx"
            modified_sheets = self.creator.create(output, request)
            data = output.read_bytes()
            if len(data) > self.settings.max_excel_bytes:
                self._invalid_request("创建的 Excel 文件超过服务允许范围。")
            object_name = self._output_name(
                request.filename,
                request.output_prefix,
                suffix=None,
            )
            download_url = await self._upload_and_presign(
                object_name,
                data,
                request.download_url_expiry_seconds,
            )
        return self._output_result(
            object_name=object_name,
            download_url=download_url,
            filename=request.filename,
            data=data,
            modified_sheets=modified_sheets,
            written_cells=[],
            warnings=[],
        )

    async def fill_template(self, request: FillExcelTemplateInput) -> ExcelOutputResult:
        self._validate_output_options(
            request.output_prefix,
            request.download_url_expiry_seconds,
        )
        self._validate_template_limits(request)
        data = await self._download(request.template_url)
        with TemporaryDirectory(prefix="excel-processor-") as temp_dir:
            source = Path(temp_dir) / "input.xlsx"
            output = Path(temp_dir) / "output.xlsx"
            source.write_bytes(data)
            snapshot = self.integrity_checker.capture(source)
            outcome = self.writer.fill_template(
                source,
                output,
                operations=request.operations,
            )
            if len(outcome.written_cells) > self.settings.max_cell_writes:
                self._invalid_request("模板写入单元格数量超过服务允许范围。")
            self.integrity_checker.verify(
                snapshot,
                output,
                allowed_cells=set(outcome.written_cells),
            )
            output_data = output.read_bytes()
            if len(output_data) > self.settings.max_excel_bytes:
                self._invalid_request("填写后的 Excel 文件超过服务允许范围。")
            output_filename = f"{PurePosixPath(request.filename).stem}_filled.xlsx"
            object_name = self._output_name(
                request.filename,
                request.output_prefix,
                suffix="filled",
            )
            download_url = await self._upload_and_presign(
                object_name,
                output_data,
                request.download_url_expiry_seconds,
            )
        return self._output_result(
            object_name=object_name,
            download_url=download_url,
            filename=output_filename,
            data=output_data,
            modified_sheets=outcome.modified_sheets,
            written_cells=outcome.written_cells,
            warnings=outcome.warnings,
        )

    async def write_rows(self, request: WriteExcelRowsInput) -> ExcelWriteResult:
        if len(request.rows) > self.settings.max_write_rows:
            raise DocumentProcessorError(
                ErrorCode.INVALID_REQUEST,
                "写入行数超过服务允许范围。",
            )
        return await self._write(
            request=request,
            operation="rows",
            writes=None,
        )

    async def write_cells(self, request: WriteExcelCellsInput) -> ExcelWriteResult:
        if len(request.writes) > self.settings.max_cell_writes:
            raise DocumentProcessorError(
                ErrorCode.INVALID_REQUEST,
                "单元格写入数量超过服务允许范围。",
            )
        return await self._write(
            request=request,
            operation="cells",
            writes=[(item.cell, item.value) for item in request.writes],
        )

    async def _write(
        self,
        *,
        request: WriteExcelRowsInput | WriteExcelCellsInput,
        operation: str,
        writes: list[tuple[str, Any]] | None,
    ) -> ExcelWriteResult:
        self._validate_output_options(
            request.output_prefix,
            request.download_url_expiry_seconds,
        )
        data = await self._download(request.file_url)
        with TemporaryDirectory(prefix="excel-processor-") as temp_dir:
            source = Path(temp_dir) / "input.xlsx"
            output = Path(temp_dir) / "output.xlsx"
            source.write_bytes(data)
            snapshot = self.integrity_checker.capture(source)
            if operation == "rows":
                assert isinstance(request, WriteExcelRowsInput)
                outcome = self.writer.append_rows(
                    source,
                    output,
                    sheet_name=request.sheet_name,
                    header_row=request.header_row,
                    rows=request.rows,
                )
            else:
                assert writes is not None
                outcome = self.writer.write_cells(
                    source,
                    output,
                    sheet_name=request.sheet_name,
                    writes=writes,
                )
            allowed = {f"{request.sheet_name}!{cell}" for cell in outcome.written_cells}
            self.integrity_checker.verify(snapshot, output, allowed_cells=allowed)
            object_name = self._output_name(
                request.filename,
                request.output_prefix,
                suffix="filled",
            )
            await self._upload(object_name, output.read_bytes())
            try:
                download_url = await self.minio.presigned_get_url(
                    object_name,
                    expiry_seconds=request.download_url_expiry_seconds,
                )
            except Exception:
                await self._remove_best_effort(object_name)
                raise DocumentProcessorError(
                    ErrorCode.OUTPUT_UPLOAD_FAILED,
                    "无法生成输出文件下载地址。",
                ) from None
        return ExcelWriteResult(
            output_object_name=object_name,
            download_url=download_url,
            modified_sheet=request.sheet_name,
            written_cells=outcome.written_cells,
            warnings=outcome.warnings,
        )

    async def _download(self, url: str) -> bytes:
        try:
            return await self.dify_files.download_bytes(
                url,
                max_bytes=self.settings.max_excel_bytes,
            )
        except DifyFileTooLargeError:
            raise DocumentProcessorError(
                ErrorCode.INPUT_FILE_TOO_LARGE,
                "Excel 文件超过允许的大小限制。",
            ) from None
        except DifyFileDownloadError:
            raise DocumentProcessorError(
                ErrorCode.INPUT_FILE_NOT_FOUND,
                "Excel 文件下载失败。",
            ) from None

    async def _upload(self, object_name: str, data: bytes) -> None:
        try:
            await self.minio.upload_bytes(
                object_name,
                data,
                content_type=(
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet"
                ),
            )
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.OUTPUT_UPLOAD_FAILED,
                "输出 Excel 上传失败。",
            ) from None

    async def _upload_and_presign(
        self,
        object_name: str,
        data: bytes,
        expiry_seconds: int,
    ) -> str:
        await self._upload(object_name, data)
        try:
            return await self.minio.presigned_get_url(
                object_name,
                expiry_seconds=expiry_seconds,
            )
        except Exception:
            await self._remove_best_effort(object_name)
            raise DocumentProcessorError(
                ErrorCode.OUTPUT_UPLOAD_FAILED,
                "无法生成输出文件下载地址。",
            ) from None

    async def _remove_best_effort(self, object_name: str) -> None:
        try:
            await self.minio.remove_object(object_name)
        except Exception:
            return

    def _validate_output_options(self, prefix: str | None, expiry: int) -> None:
        if not self.settings.presign_min_seconds <= expiry <= self.settings.presign_max_seconds:
            raise DocumentProcessorError(
                ErrorCode.INVALID_REQUEST,
                "下载地址有效期超出服务允许范围。",
            )
        if prefix is not None:
            allowed = self.settings.output_prefix.rstrip("/")
            requested = prefix.rstrip("/")
            if requested != allowed and not requested.startswith(allowed + "/"):
                raise DocumentProcessorError(
                    ErrorCode.INVALID_REQUEST,
                    "输出对象前缀不在服务允许范围内。",
                )

    def _validate_template_limits(self, request: FillExcelTemplateInput) -> None:
        if len(request.operations) > self.settings.max_template_operations:
            self._invalid_request("模板操作数量超过服务允许范围。")
        append_rows = 0
        requested_cells = 0
        for operation in request.operations:
            if isinstance(operation, AppendRowsOperation):
                append_rows += len(operation.rows)
                requested_cells += sum(len(row) for row in operation.rows)
            elif isinstance(operation, SetCellsOperation):
                requested_cells += len(operation.writes)
            elif isinstance(operation, FillNamedRangesOperation):
                requested_cells += len(operation.values)
            elif isinstance(operation, ReplaceRangeOperation):
                requested_cells += sum(len(row) for row in operation.rows)
        if append_rows > self.settings.max_write_rows:
            self._invalid_request("模板追加行数超过服务允许范围。")
        if requested_cells > self.settings.max_cell_writes:
            self._invalid_request("模板写入单元格数量超过服务允许范围。")

    @staticmethod
    def _invalid_request(message: str) -> None:
        raise DocumentProcessorError(ErrorCode.INVALID_REQUEST, message)

    @staticmethod
    def _output_result(
        *,
        object_name: str,
        download_url: str,
        filename: str,
        data: bytes,
        modified_sheets: list[str],
        written_cells: list[str],
        warnings: list[str],
    ) -> ExcelOutputResult:
        return ExcelOutputResult(
            output_object_name=object_name,
            download_url=download_url,
            filename=filename,
            size_bytes=len(data),
            sha256=sha256(data).hexdigest(),
            modified_sheets=modified_sheets,
            written_cells=written_cells,
            warnings=warnings,
        )

    def _output_name(
        self,
        filename: str,
        prefix: str | None,
        *,
        suffix: str | None,
    ) -> str:
        root = (prefix or self.settings.output_prefix).strip("/")
        stem = PurePosixPath(filename).stem
        output_filename = f"{stem}_{suffix}.xlsx" if suffix else f"{stem}.xlsx"
        return f"{root}/{uuid4().hex}/{output_filename}"
