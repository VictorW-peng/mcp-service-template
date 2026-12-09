import pytest
from pydantic import ValidationError

from app.modules.pdf.schemas.pdf_text import ExtractPdfTextInput


def test_accepts_plain_pdf_filename() -> None:
    request = ExtractPdfTextInput(
        file_url="http://dify.example/files/a.pdf",
        filename="candidate.pdf",
    )

    assert request.filename == "candidate.pdf"


@pytest.mark.parametrize("filename", ["dir/a.pdf", "..\\a.pdf", "a.docx", ""])
def test_rejects_paths_and_non_pdf_filenames(filename: str) -> None:
    with pytest.raises(ValidationError):
        ExtractPdfTextInput(
            file_url="http://dify.example/files/a.pdf",
            filename=filename,
        )


def test_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ExtractPdfTextInput.model_validate(
            {
                "file_url": "http://dify.example/files/a.pdf",
                "filename": "a.pdf",
                "business_type": "resume",
            }
        )
