"""Typed contracts for converting PDF files into LLM-ready content."""

from __future__ import annotations

from pathlib import PurePosixPath
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


ParseMode = Literal["auto", "text", "ocr"]
OutputFormat = Literal["markdown", "text", "json"]
PageParseMethod = Literal["text", "ocr"]
DocumentParseMethod = Literal["text", "ocr", "mixed"]
_PAGE_SELECTION_PATTERN = re.compile(r"^[0-9,\-\s]+$")


def validate_pdf_filename(value: str) -> str:
    name = value.strip().replace("\\", "/")
    path = PurePosixPath(name)
    if not name or path.name != name or not name.lower().endswith(".pdf"):
        raise ValueError("filename must be a plain .pdf filename")
    return name


class PdfToContentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_url: str = Field(min_length=1)
    filename: str
    pages: str | None = None
    parse_mode: ParseMode = "auto"
    output_format: OutputFormat = "markdown"
    include_tables: bool = True

    _filename = field_validator("filename")(validate_pdf_filename)

    @field_validator("pages")
    @classmethod
    def validate_pages(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized or _PAGE_SELECTION_PATTERN.fullmatch(normalized) is None:
            raise ValueError("pages must contain positive page numbers and ranges")
        return normalized


class PdfMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = ""
    author: str = ""
    subject: str = ""
    keywords: str = ""
    creator: str = ""
    producer: str = ""


class PdfTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    table_index: int = Field(ge=1)
    rows: list[list[str]]
    markdown: str


class PdfContentPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    content: str
    parse_method: PageParseMethod
    table_indexes: list[int] = Field(default_factory=list)


class PdfToContentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    page_count: int = Field(ge=1)
    selected_pages: list[int]
    content: str
    pages: list[PdfContentPage]
    tables: list[PdfTable] = Field(default_factory=list)
    metadata: PdfMetadata
    parse_method: DocumentParseMethod
    output_format: OutputFormat
    warnings: list[str] = Field(default_factory=list)
