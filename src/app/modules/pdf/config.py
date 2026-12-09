from pydantic import BaseModel, Field, field_validator, model_validator


class PdfProcessorSettings(BaseModel):
    enabled: bool = True
    """Deterministic PDF conversion and generation limits."""

    max_pdf_bytes: int = Field(default=10_485_760, gt=0)
    maximum_pdf_pages: int = Field(default=100, ge=1)
    maximum_pdf_text_chars: int = Field(default=200_000, ge=1)
    maximum_page_text_chars: int = Field(default=20_000, ge=1)
    minimum_pdf_text_chars: int = Field(default=100, ge=1)
    maximum_selected_pages: int = Field(default=100, ge=1)
    minimum_page_text_chars_for_ocr: int = Field(default=20, ge=0)
    ocr_enabled: bool = False
    ocr_languages: str = "chi_sim+eng"
    ocr_dpi: int = Field(default=200, ge=72, le=600)
    ocr_tessdata_prefix: str | None = None
    maximum_generated_content_chars: int = Field(default=500_000, ge=1)
    maximum_generated_pdf_bytes: int = Field(default=20_971_520, ge=1)
    output_prefix: str = "outputs/pdf-processor"
    presign_min_seconds: int = Field(default=60, ge=1)
    presign_max_seconds: int = Field(default=86_400, ge=1)
    enable_legacy_extract_tool: bool = True

    @field_validator("ocr_languages")
    @classmethod
    def validate_ocr_languages(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("ocr_languages must not be blank")
        return normalized

    @field_validator("output_prefix")
    @classmethod
    def validate_output_prefix(cls, value: str) -> str:
        normalized = value.strip().replace("\\", "/").strip("/")
        if (
            not normalized
            or "://" in normalized
            or any(part in {"", ".", ".."} for part in normalized.split("/"))
        ):
            raise ValueError("output_prefix must be a safe relative prefix")
        return normalized

    @model_validator(mode="after")
    def validate_ranges(self) -> "PdfProcessorSettings":
        if self.presign_min_seconds > self.presign_max_seconds:
            raise ValueError("presign_min_seconds must not exceed presign_max_seconds")
        return self

