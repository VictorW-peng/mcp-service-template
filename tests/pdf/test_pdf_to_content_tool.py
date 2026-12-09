from unittest.mock import AsyncMock

import pytest

from app.modules.pdf.schemas.pdf_content import PdfMetadata, PdfToContentResult
from app.modules.pdf.tools.pdf_to_content import invoke_pdf_to_content


@pytest.mark.asyncio
async def test_pdf_to_content_tool_validates_and_delegates() -> None:
    service = AsyncMock()
    service.convert.return_value = PdfToContentResult(
        filename="a.pdf",
        page_count=1,
        selected_pages=[1],
        content="content",
        pages=[],
        metadata=PdfMetadata(),
        parse_method="text",
        output_format="markdown",
    )

    result = await invoke_pdf_to_content(
        {"file_url": "http://dify.example/a.pdf", "filename": "a.pdf"},
        service,
    )

    service.convert.assert_awaited_once()
    assert result["content"] == "content"


@pytest.mark.asyncio
async def test_pdf_to_content_tool_error_is_sanitized() -> None:
    service = AsyncMock()

    with pytest.raises(RuntimeError, match="INVALID_REQUEST") as captured:
        await invoke_pdf_to_content(
            {
                "file_url": "http://dify.example/a.pdf?token=secret",
                "filename": "a.docx",
            },
            service,
        )

    assert "secret" not in str(captured.value)
    service.convert.assert_not_awaited()
