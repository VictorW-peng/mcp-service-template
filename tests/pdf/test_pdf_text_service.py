from unittest.mock import AsyncMock

import fitz
import pytest

from app.clients.dify_file_client import DifyFileDownloadError, DifyFileTooLargeError
from app.modules.pdf.config import PdfProcessorSettings
from app.modules.pdf.schemas.pdf_text import ExtractPdfTextInput
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode
from app.modules.pdf.pdf_text_service import PdfTextService


def make_pdf(*page_texts: str) -> bytes:
    document = fitz.open()
    for text in page_texts:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    data = document.tobytes()
    document.close()
    return data


def make_service(data: bytes, **overrides: int) -> PdfTextService:
    client = AsyncMock()
    client.download_bytes.return_value = data
    settings = PdfProcessorSettings(
        minimum_pdf_text_chars=1,
        **overrides,
    )
    return PdfTextService(client, settings)


@pytest.mark.asyncio
async def test_extracts_numbered_pages_and_combined_text() -> None:
    service = make_service(make_pdf("First page", "Second page"))

    result = await service.extract(
        ExtractPdfTextInput(
            file_url="http://dify.example/files/a.pdf",
            filename="a.pdf",
        )
    )

    assert result.page_count == 2
    assert [page.page_number for page in result.pages] == [1, 2]
    assert result.pages[0].text == "First page"
    assert result.pages[1].text == "Second page"
    assert result.extracted_text == "First page\n\nSecond page"
    assert result.warnings == []


@pytest.mark.asyncio
async def test_empty_text_pdf_returns_stable_error() -> None:
    service = make_service(make_pdf(""))

    with pytest.raises(DocumentProcessorError) as exc_info:
        await service.extract(
            ExtractPdfTextInput(
                file_url="http://dify.example/files/a.pdf",
                filename="a.pdf",
            )
        )

    assert exc_info.value.code is ErrorCode.PDF_TEXT_NOT_AVAILABLE


@pytest.mark.asyncio
async def test_damaged_pdf_returns_stable_parse_error() -> None:
    service = make_service(b"not-a-pdf")

    with pytest.raises(DocumentProcessorError) as exc_info:
        await service.extract(
            ExtractPdfTextInput(
                file_url="http://dify.example/files/a.pdf",
                filename="a.pdf",
            )
        )

    assert exc_info.value.code is ErrorCode.PDF_PARSE_FAILED
    assert "not-a-pdf" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_rejects_pdf_above_page_limit() -> None:
    service = make_service(make_pdf("one", "two"), maximum_pdf_pages=1)

    with pytest.raises(DocumentProcessorError) as exc_info:
        await service.extract(
            ExtractPdfTextInput(
                file_url="http://dify.example/files/a.pdf",
                filename="a.pdf",
            )
        )

    assert exc_info.value.code is ErrorCode.INVALID_REQUEST


@pytest.mark.asyncio
async def test_truncates_page_and_total_text_with_warnings() -> None:
    service = make_service(
        make_pdf("abcdefghij", "klmnopqrst"),
        maximum_page_text_chars=8,
        maximum_pdf_text_chars=12,
    )

    result = await service.extract(
        ExtractPdfTextInput(
            file_url="http://dify.example/files/a.pdf",
            filename="a.pdf",
        )
    )

    assert result.pages[0].text == "abcdefgh"
    assert result.pages[1].text == "kl"
    assert result.extracted_text == "abcdefgh\n\nkl"
    assert "PAGE_TEXT_TRUNCATED" in result.warnings
    assert "PDF_TEXT_TRUNCATED" in result.warnings


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("download_error", "expected_code"),
    [
        (DifyFileTooLargeError("too large"), ErrorCode.INPUT_FILE_TOO_LARGE),
        (DifyFileDownloadError("token=secret"), ErrorCode.INPUT_FILE_NOT_FOUND),
    ],
)
async def test_maps_download_failures_to_sanitized_errors(
    download_error: Exception,
    expected_code: ErrorCode,
) -> None:
    service = make_service(make_pdf("text"))
    service.dify_files.download_bytes.side_effect = download_error

    with pytest.raises(DocumentProcessorError) as exc_info:
        await service.extract(
            ExtractPdfTextInput(
                file_url="http://dify.example/files/a.pdf?token=secret",
                filename="a.pdf",
            )
        )

    assert exc_info.value.code is expected_code
    assert "secret" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_combined_text_never_exceeds_total_limit_with_many_pages() -> None:
    service = make_service(
        make_pdf("a", "b", "c", "d", "e"),
        maximum_pdf_text_chars=3,
    )

    result = await service.extract(
        ExtractPdfTextInput(
            file_url="http://dify.example/files/a.pdf",
            filename="a.pdf",
        )
    )

    assert len(result.extracted_text) <= 3
    assert result.extracted_text == "a\n\n"
    assert len(result.pages) == 5
