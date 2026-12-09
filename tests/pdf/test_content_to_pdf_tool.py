from unittest.mock import AsyncMock

import pytest

from app.modules.pdf.schemas.pdf_generation import ContentToPdfResult
from app.modules.pdf.tools.content_to_pdf import invoke_content_to_pdf


@pytest.mark.asyncio
async def test_content_to_pdf_tool_validates_and_delegates() -> None:
    service = AsyncMock()
    service.generate.return_value = ContentToPdfResult(
        output_object_name="outputs/pdf/id/report.pdf",
        download_url="https://objects.example/signed",
        filename="report.pdf",
        size_bytes=100,
        sha256="a" * 64,
    )

    result = await invoke_content_to_pdf(
        {"filename": "report.pdf", "content": "# Report"},
        service,
    )

    service.generate.assert_awaited_once()
    assert result["filename"] == "report.pdf"


@pytest.mark.asyncio
async def test_content_to_pdf_tool_rejects_path_without_leaking_content() -> None:
    service = AsyncMock()
    secret = "do-not-expose"

    with pytest.raises(RuntimeError, match="INVALID_REQUEST") as captured:
        await invoke_content_to_pdf(
            {"filename": "../report.pdf", "content": secret},
            service,
        )

    assert secret not in str(captured.value)
    service.generate.assert_not_awaited()
