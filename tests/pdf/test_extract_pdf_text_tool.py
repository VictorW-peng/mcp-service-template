from unittest.mock import AsyncMock

import pytest

from app.modules.pdf.schemas.pdf_text import ExtractPdfTextResult, PdfPageText
from app.modules.pdf.tools.extract_pdf_text import invoke_extract_pdf_text


@pytest.mark.asyncio
async def test_tool_validates_and_delegates_once() -> None:
    service = AsyncMock()
    service.extract.return_value = ExtractPdfTextResult(
        page_count=1,
        extracted_text="hello",
        pages=[PdfPageText(page_number=1, text="hello")],
    )

    result = await invoke_extract_pdf_text(
        {
            "file_url": "http://dify.example/files/a.pdf",
            "filename": "a.pdf",
        },
        service,
    )

    service.extract.assert_awaited_once()
    assert result["page_count"] == 1
    assert result["extracted_text"] == "hello"
    assert "text" not in result
    assert result["pages"] == [{"page_number": 1, "text": "hello"}]


@pytest.mark.asyncio
async def test_tool_rejects_invalid_filename_before_service_call() -> None:
    service = AsyncMock()

    with pytest.raises(RuntimeError, match="INVALID_REQUEST") as exc_info:
        await invoke_extract_pdf_text(
            {
                "file_url": "http://dify.example/files/a.pdf?token=secret",
                "filename": "a.docx",
            },
            service,
        )

    service.extract.assert_not_awaited()
    assert "secret" not in str(exc_info.value)
