"""Typed contracts for deterministic PDF text extraction."""

from __future__ import annotations

from pathlib import PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExtractPdfTextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_url: str = Field(min_length=1)
    filename: str

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        name = value.strip().replace("\\", "/")
        path = PurePosixPath(name)
        if not name or path.name != name or not name.lower().endswith(".pdf"):
            raise ValueError("filename must be a plain .pdf filename")
        return name


class PdfPageText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    text: str


class ExtractPdfTextResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_count: int = Field(ge=1)
    extracted_text: str
    pages: list[PdfPageText]
    warnings: list[str] = Field(default_factory=list)
