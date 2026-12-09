from io import BytesIO
from pathlib import Path

import fitz
import pytest

from app.modules.pdf.schemas.pdf_generation import ContentToPdfInput
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode
from app.modules.pdf.pdf_renderer import SafePdfRenderer


TEMPLATES = Path(__file__).resolve().parents[2] / "src/app/modules/pdf/templates"


def pdf_text(data: bytes) -> str:
    document = fitz.open(stream=data, filetype="pdf")
    try:
        return "\n".join(page.get_text() for page in document)
    finally:
        document.close()


def test_renders_chinese_markdown_to_valid_pdf() -> None:
    renderer = SafePdfRenderer(TEMPLATES)

    data = renderer.render(
        ContentToPdfInput(
            filename="报告.pdf",
            content="# 中文标题\n\n这是一份测试报告。",
        )
    )

    assert data.startswith(b"%PDF")
    assert "中文标题" in pdf_text(data)
    assert BytesIO(data).getbuffer().nbytes > 0


def test_restricted_html_removes_scripts_and_images() -> None:
    renderer = SafePdfRenderer(TEMPLATES)

    data = renderer.render(
        ContentToPdfInput(
            filename="report.pdf",
            content_format="html",
            content='<h1>Safe</h1><script>alert(1)</script><img src="https://evil/a.png">',
        )
    )

    text = pdf_text(data)
    assert "Safe" in text
    assert "evil" not in text


def test_renders_approved_template_and_rejects_unknown_template() -> None:
    renderer = SafePdfRenderer(TEMPLATES)
    data = renderer.render(
        ContentToPdfInput(
            filename="report.pdf",
            content_format="template",
            template_id="default-report",
            template_data={"title": "年度报告", "部门": "研发部"},
        )
    )
    assert "年度报告" in pdf_text(data)

    with pytest.raises(DocumentProcessorError) as captured:
        renderer.render(
            ContentToPdfInput(
                filename="report.pdf",
                content_format="template",
                template_id="missing-template",
            )
        )
    assert captured.value.code is ErrorCode.TEMPLATE_NOT_FOUND
