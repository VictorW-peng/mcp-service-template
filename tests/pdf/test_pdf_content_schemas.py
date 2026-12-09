import pytest
from pydantic import ValidationError

from app.modules.pdf.schemas.pdf_content import PdfToContentInput


def test_pdf_to_content_defaults_are_llm_friendly() -> None:
    request = PdfToContentInput(
        file_url="http://dify.example/files/a.pdf",
        filename="a.pdf",
    )

    assert request.parse_mode == "auto"
    assert request.output_format == "markdown"
    assert request.include_tables is True


@pytest.mark.parametrize("pages", ["", "a", "1..2", "../1", "1;2"])
def test_pdf_to_content_rejects_unsafe_page_expressions(pages: str) -> None:
    with pytest.raises(ValidationError):
        PdfToContentInput(
            file_url="http://dify.example/files/a.pdf",
            filename="a.pdf",
            pages=pages,
        )


def test_pdf_to_content_rejects_paths_and_unknown_modes() -> None:
    with pytest.raises(ValidationError):
        PdfToContentInput(
            file_url="http://dify.example/files/a.pdf",
            filename="dir/a.pdf",
            parse_mode="vision",
        )
