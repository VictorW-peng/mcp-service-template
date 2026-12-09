from unittest.mock import AsyncMock

import fitz
import pytest

from app.modules.pdf.config import PdfProcessorSettings
from app.modules.pdf.schemas.pdf_content import PdfToContentInput
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode
from app.modules.pdf.pdf_content_service import PdfContentService


def make_pdf(*page_texts: str) -> bytes:
    document = fitz.open()
    document.set_metadata({"title": "Example", "author": "Codex"})
    for text in page_texts:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    data = document.tobytes()
    document.close()
    return data


def make_table_pdf() -> bytes:
    document = fitz.open()
    page = document.new_page()
    xs = [72, 172, 272]
    ys = [72, 102, 132]
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]))
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y))
    for x, y, text in [
        (82, 92, "Name"),
        (182, 92, "Score"),
        (82, 122, "Alice"),
        (182, 122, "90"),
    ]:
        page.insert_text((x, y), text)
    data = document.tobytes()
    document.close()
    return data


def make_service(data: bytes, **overrides) -> PdfContentService:
    client = AsyncMock()
    client.download_bytes.return_value = data
    return PdfContentService(client, PdfProcessorSettings(**overrides))


@pytest.mark.asyncio
async def test_converts_selected_pages_to_markdown_with_metadata() -> None:
    service = make_service(make_pdf("First page content", "Second page content"))

    result = await service.convert(
        PdfToContentInput(
            file_url="http://dify.example/files/a.pdf",
            filename="a.pdf",
            pages="2",
            output_format="markdown",
            include_tables=False,
        )
    )

    assert result.page_count == 2
    assert result.selected_pages == [2]
    assert result.pages[0].content == "Second page content"
    assert "## 第 2 页" in result.content
    assert result.metadata.title == "Example"
    assert result.metadata.author == "Codex"
    assert result.parse_method == "text"


@pytest.mark.asyncio
async def test_json_output_contains_structured_pages() -> None:
    service = make_service(make_pdf("Enough text content for one page"))

    result = await service.convert(
        PdfToContentInput(
            file_url="http://dify.example/files/a.pdf",
            filename="a.pdf",
            output_format="json",
            include_tables=False,
        )
    )

    assert '"page_number":1' in result.content
    assert '"title":"Example"' in result.content


@pytest.mark.asyncio
async def test_extracts_text_layer_table_as_rows_and_markdown() -> None:
    service = make_service(make_table_pdf())

    result = await service.convert(
        PdfToContentInput(
            file_url="http://dify.example/files/table.pdf",
            filename="table.pdf",
        )
    )

    assert result.tables[0].rows == [["Name", "Score"], ["Alice", "90"]]
    assert "| Name | Score |" in result.tables[0].markdown
    assert "### 表格 1" in result.content


@pytest.mark.asyncio
async def test_rejects_out_of_range_and_excessive_page_selection() -> None:
    service = make_service(make_pdf("one", "two"), maximum_selected_pages=1)

    with pytest.raises(DocumentProcessorError) as captured:
        await service.convert(
            PdfToContentInput(
                file_url="http://dify.example/files/a.pdf",
                filename="a.pdf",
                pages="1-2",
            )
        )

    assert captured.value.code is ErrorCode.INVALID_REQUEST


@pytest.mark.asyncio
async def test_explicit_ocr_requires_enabled_engine() -> None:
    service = make_service(make_pdf(""), ocr_enabled=False)

    with pytest.raises(DocumentProcessorError) as captured:
        await service.convert(
            PdfToContentInput(
                file_url="http://dify.example/files/a.pdf",
                filename="a.pdf",
                parse_mode="ocr",
            )
        )

    assert captured.value.code is ErrorCode.OCR_NOT_AVAILABLE


@pytest.mark.asyncio
async def test_auto_mode_keeps_short_text_and_reports_missing_ocr() -> None:
    service = make_service(make_pdf("short"), ocr_enabled=False)

    result = await service.convert(
        PdfToContentInput(
            file_url="http://dify.example/files/a.pdf",
            filename="a.pdf",
            include_tables=False,
        )
    )

    assert result.pages[0].content == "short"
    assert result.warnings == ["OCR_NOT_AVAILABLE:PAGE_1"]


@pytest.mark.asyncio
async def test_content_is_bounded_with_stable_warning() -> None:
    service = make_service(
        make_pdf("abcdefghij"),
        maximum_pdf_text_chars=8,
        maximum_page_text_chars=20,
    )

    result = await service.convert(
        PdfToContentInput(
            file_url="http://dify.example/files/a.pdf",
            filename="a.pdf",
            output_format="text",
            include_tables=False,
        )
    )

    assert result.content == "abcdefgh"
    assert "PDF_TEXT_TRUNCATED" in result.warnings
