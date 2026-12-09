from unittest.mock import AsyncMock

import pytest

from app.modules.pdf.config import PdfProcessorSettings
from app.modules.pdf.schemas.pdf_generation import ContentToPdfInput
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode
from app.modules.pdf.pdf_generation_service import PdfGenerationService


def make_service(data: bytes = b"%PDF-test"):
    minio = AsyncMock()
    minio.presigned_get_url.return_value = "https://objects.example/signed"
    renderer = AsyncMock()
    renderer.render = lambda _: data
    service = PdfGenerationService(
        minio=minio,
        renderer=renderer,
        settings=PdfProcessorSettings(),
    )
    return service, minio


@pytest.mark.asyncio
async def test_generates_uploads_and_returns_file_reference() -> None:
    service, minio = make_service()

    result = await service.generate(
        ContentToPdfInput(filename="report.pdf", content="# Report")
    )

    assert result.filename == "report.pdf"
    assert result.output_object_name.startswith("outputs/pdf-processor/")
    assert result.output_object_name.endswith("/report.pdf")
    assert result.download_url == "https://objects.example/signed"
    assert len(result.sha256) == 64
    minio.upload_bytes.assert_awaited_once()


@pytest.mark.asyncio
async def test_presign_failure_removes_uploaded_object() -> None:
    service, minio = make_service()
    minio.presigned_get_url.side_effect = RuntimeError("secret")

    with pytest.raises(DocumentProcessorError) as captured:
        await service.generate(
            ContentToPdfInput(filename="report.pdf", content="# Report")
        )

    assert captured.value.code is ErrorCode.OUTPUT_UPLOAD_FAILED
    minio.remove_object.assert_awaited_once()
    assert "secret" not in str(captured.value)


@pytest.mark.asyncio
async def test_rejects_prefix_outside_configured_root() -> None:
    service, minio = make_service()

    with pytest.raises(DocumentProcessorError) as captured:
        await service.generate(
            ContentToPdfInput(
                filename="report.pdf",
                content="# Report",
                output_prefix="other/prefix",
            )
        )

    assert captured.value.code is ErrorCode.INVALID_REQUEST
    minio.upload_bytes.assert_not_awaited()
