from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app.modules.excel.config import ExcelProcessorSettings
from app.modules.excel.schemas import (
    ContentToExcelInput,
    ExcelContentResult,
    ExcelSheet,
    ExcelToContentInput,
    ExcelWriteResult,
    FillExcelTemplateInput,
    ReadExcelInput,
    WorkbookReadResult,
    WriteExcelCellsInput,
    WriteExcelRowsInput,
)
from app.modules.excel.errors import DocumentProcessorError, ErrorCode
from app.modules.excel.service import ExcelService
from app.modules.excel.workbook_writer import TemplateWriteOutcome, WriteOutcome


def make_service() -> ExcelService:
    dify_files = AsyncMock()
    dify_files.download_bytes.return_value = b"source"
    minio = AsyncMock()
    minio.presigned_get_url.return_value = "https://objects.example/signed"
    reader = Mock()
    reader.read.return_value = WorkbookReadResult(
        filename="book.xlsx",
        sheets=[
            ExcelSheet(
                name="Sheet1",
                state="visible",
                used_range="A1:A1",
                max_row=1,
                max_column=1,
            )
        ],
    )
    writer = Mock()

    def write_output(source: Path, output: Path, **kwargs) -> WriteOutcome:
        output.write_bytes(b"result")
        return WriteOutcome(written_cells=["A2"])

    writer.append_rows.side_effect = write_output
    writer.write_cells.side_effect = write_output
    def fill_template_output(source: Path, output: Path, **kwargs) -> TemplateWriteOutcome:
        output.write_bytes(b"template-result")
        return TemplateWriteOutcome(
            written_cells=["Sheet1!B2"],
            modified_sheets=["Sheet1"],
        )

    writer.fill_template.side_effect = fill_template_output
    creator = Mock()

    def create_output(output: Path, request: ContentToExcelInput) -> list[str]:
        output.write_bytes(b"created-workbook")
        return ["Sheet1"]

    creator.create.side_effect = create_output
    content_formatter = Mock()
    content_formatter.format.return_value = ExcelContentResult(
        filename="book.xlsx",
        output_format="json",
        sheets=reader.read.return_value.sheets,
    )
    checker = Mock()
    checker.capture.return_value = object()
    return ExcelService(
        dify_files=dify_files,
        minio=minio,
        reader=reader,
        content_formatter=content_formatter,
        creator=creator,
        writer=writer,
        integrity_checker=checker,
        settings=ExcelProcessorSettings(),
    )


@pytest.mark.asyncio
async def test_reads_downloaded_workbook() -> None:
    service = make_service()
    request = ReadExcelInput(
        file_url="http://dify.example/files/book.xlsx",
        filename="book.xlsx",
        sheet_names=["Sheet1"],
        max_rows=20,
    )

    result = await service.read(request)

    assert result.filename == "book.xlsx"
    service.dify_files.download_bytes.assert_awaited_once_with(
        request.file_url,
        max_bytes=10_485_760,
    )
    service.reader.read.assert_called_once()


@pytest.mark.asyncio
async def test_converts_downloaded_workbook_to_requested_content_format() -> None:
    service = make_service()
    request = ExcelToContentInput(
        file_url="http://dify.example/files/book.xlsx",
        filename="book.xlsx",
        ranges={"Sheet1": "A1:B2"},
        output_format="json",
    )

    result = await service.to_content(request)

    assert result.output_format == "json"
    assert service.reader.read.call_args.kwargs["ranges"] == {"Sheet1": "A1:B2"}
    service.content_formatter.format.assert_called_once()


@pytest.mark.asyncio
async def test_creates_uploads_and_hashes_new_workbook() -> None:
    service = make_service()
    request = ContentToExcelInput(
        filename="report.xlsx",
        sheets=[
            {
                "name": "Sheet1",
                "columns": [{"key": "name", "title": "姓名"}],
                "rows": [{"name": "Alice"}],
            }
        ],
    )

    result = await service.create(request)

    assert result.filename == "report.xlsx"
    assert result.size_bytes == len(b"created-workbook")
    assert len(result.sha256) == 64
    assert result.modified_sheets == ["Sheet1"]
    assert result.output_object_name.endswith("/report.xlsx")
    service.dify_files.download_bytes.assert_not_awaited()
    service.minio.upload_bytes.assert_awaited_once()


@pytest.mark.asyncio
async def test_fills_template_verifies_and_returns_qualified_cells() -> None:
    service = make_service()
    request = FillExcelTemplateInput(
        template_url="http://dify.example/files/template.xlsx",
        filename="template.xlsx",
        operations=[
            {
                "type": "set_cells",
                "sheet_name": "Sheet1",
                "writes": [{"cell": "B2", "value": "Alice"}],
            }
        ],
    )

    result = await service.fill_template(request)

    assert result.filename == "template_filled.xlsx"
    assert result.written_cells == ["Sheet1!B2"]
    assert result.output_object_name.endswith("/template_filled.xlsx")
    service.integrity_checker.verify.assert_called_once()
    assert service.integrity_checker.verify.call_args.kwargs["allowed_cells"] == {
        "Sheet1!B2"
    }


@pytest.mark.asyncio
async def test_writes_verifies_uploads_and_presigns() -> None:
    service = make_service()
    request = WriteExcelRowsInput(
        file_url="http://dify.example/files/book.xlsx",
        filename="book.xlsx",
        sheet_name="Sheet1",
        header_row=1,
        rows=[{"姓名": "Alice"}],
    )

    result = await service.write_rows(request)

    assert isinstance(result, ExcelWriteResult)
    assert result.modified_sheet == "Sheet1"
    assert result.written_cells == ["A2"]
    assert result.output_object_name.startswith("outputs/excel-processor/")
    assert result.output_object_name.endswith("/book_filled.xlsx")
    service.integrity_checker.verify.assert_called_once()
    service.minio.upload_bytes.assert_awaited_once()
    service.minio.presigned_get_url.assert_awaited_once()


@pytest.mark.asyncio
async def test_integrity_failure_never_uploads() -> None:
    service = make_service()
    service.integrity_checker.verify.side_effect = DocumentProcessorError(
        ErrorCode.WORKBOOK_INTEGRITY_FAILED,
        "输出工作簿完整性验证失败。",
    )
    request = WriteExcelRowsInput(
        file_url="http://dify.example/files/book.xlsx",
        filename="book.xlsx",
        sheet_name="Sheet1",
        header_row=1,
        rows=[{"姓名": "Alice"}],
    )

    with pytest.raises(DocumentProcessorError) as exc_info:
        await service.write_rows(request)

    assert exc_info.value.code is ErrorCode.WORKBOOK_INTEGRITY_FAILED
    service.minio.upload_bytes.assert_not_awaited()


@pytest.mark.asyncio
async def test_presign_failure_removes_uploaded_object() -> None:
    service = make_service()
    service.minio.presigned_get_url.side_effect = RuntimeError("secret backend error")
    request = WriteExcelRowsInput(
        file_url="http://dify.example/files/book.xlsx",
        filename="book.xlsx",
        sheet_name="Sheet1",
        header_row=1,
        rows=[{"姓名": "Alice"}],
    )

    with pytest.raises(DocumentProcessorError) as exc_info:
        await service.write_rows(request)

    assert exc_info.value.code is ErrorCode.OUTPUT_UPLOAD_FAILED
    assert "secret" not in str(exc_info.value)
    service.minio.remove_object.assert_awaited_once()


@pytest.mark.asyncio
async def test_writes_explicit_cells_through_shared_output_pipeline() -> None:
    service = make_service()
    request = WriteExcelCellsInput(
        file_url="http://dify.example/files/book.xlsx",
        filename="book.xlsx",
        sheet_name="Sheet1",
        writes=[{"cell": "B2", "value": "Alice"}],
    )

    result = await service.write_cells(request)

    assert result.written_cells == ["A2"]
    service.writer.write_cells.assert_called_once()
    call = service.writer.write_cells.call_args
    assert call.kwargs["writes"] == [("B2", "Alice")]
    service.integrity_checker.verify.assert_called_once()
    service.minio.upload_bytes.assert_awaited_once()
