"""Typed contracts for deterministic PDF generation."""

from __future__ import annotations

from pathlib import PurePosixPath
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from app.modules.pdf.schemas.pdf_content import validate_pdf_filename


ContentFormat = Literal["markdown", "html", "template"]
_TEMPLATE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def validate_output_prefix(value: str | None) -> str | None:
    if value is None:
        return None
    raw = value.strip()
    if (
        not raw
        or raw.startswith(("/", "\\"))
        or "://" in raw
        or "\x00" in raw
        or re.match(r"^[A-Za-z]:", raw)
    ):
        raise ValueError("output_prefix must be a safe relative prefix")
    prefix = raw.replace("\\", "/").rstrip("/")
    if not prefix or any(part in {"", ".", ".."} for part in PurePosixPath(prefix).parts):
        raise ValueError("output_prefix must be a safe relative prefix")
    return prefix


class ContentToPdfInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    content_format: ContentFormat = "markdown"
    content: str | None = None
    template_id: str | None = None
    template_data: dict[str, JsonValue] | None = None
    output_prefix: str | None = None
    download_url_expiry_seconds: int = Field(default=3600, ge=60, le=86_400)

    _filename = field_validator("filename")(validate_pdf_filename)
    _output_prefix = field_validator("output_prefix")(validate_output_prefix)

    @field_validator("template_id")
    @classmethod
    def validate_template_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if _TEMPLATE_ID_PATTERN.fullmatch(normalized) is None:
            raise ValueError("template_id is invalid")
        return normalized

    @model_validator(mode="after")
    def validate_mode_fields(self) -> "ContentToPdfInput":
        if self.content_format == "template":
            if self.template_id is None or self.content not in (None, ""):
                raise ValueError("template mode requires template_id and no content")
            return self
        if self.content is None or not self.content.strip():
            raise ValueError("markdown and html modes require non-empty content")
        if self.template_id is not None or self.template_data not in (None, {}):
            raise ValueError("template fields are only allowed in template mode")
        return self


class ContentToPdfResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_object_name: str
    download_url: str
    filename: str
    size_bytes: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    warnings: list[str] = Field(default_factory=list)
