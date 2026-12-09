import pytest
from pydantic import ValidationError

from app.modules.pdf.schemas.pdf_generation import ContentToPdfInput


def test_markdown_mode_requires_content() -> None:
    request = ContentToPdfInput(filename="report.pdf", content="# Report")
    assert request.content_format == "markdown"

    with pytest.raises(ValidationError):
        ContentToPdfInput(filename="report.pdf", content="")


def test_template_mode_requires_safe_template_id_and_no_content() -> None:
    request = ContentToPdfInput(
        filename="report.pdf",
        content_format="template",
        template_id="default-report",
        template_data={"title": "报告"},
    )
    assert request.template_id == "default-report"

    with pytest.raises(ValidationError):
        ContentToPdfInput(
            filename="report.pdf",
            content_format="template",
            template_id="../secret",
        )
    with pytest.raises(ValidationError):
        ContentToPdfInput(
            filename="report.pdf",
            content_format="template",
            template_id="default-report",
            content="not allowed",
        )


@pytest.mark.parametrize("prefix", ["../outputs", "/outputs", "C:\\outputs", "http://host"])
def test_generation_rejects_unsafe_output_prefix(prefix: str) -> None:
    with pytest.raises(ValidationError):
        ContentToPdfInput(
            filename="report.pdf",
            content="report",
            output_prefix=prefix,
        )
