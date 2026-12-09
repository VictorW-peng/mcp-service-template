"""Typed contracts for deterministic Excel inspection and writes."""

from __future__ import annotations

from pathlib import PurePosixPath
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


ScalarValue = str | int | float | bool | None
_A1_PATTERN = re.compile(r"^([A-Za-z]{1,3})([1-9][0-9]{0,6})$")
_A1_RANGE_PATTERN = re.compile(
    r"^(\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,6})"
    r"(?::(\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,6}))?$"
)
_DEFINED_NAME_PATTERN = re.compile(r"^[A-Za-z_\\][A-Za-z0-9_.\\]*$")


def _validate_xlsx_filename(value: str) -> str:
    name = value.strip().replace("\\", "/")
    if (
        not name
        or PurePosixPath(name).name != name
        or not name.lower().endswith(".xlsx")
        or any(ord(character) < 32 or character in '<>:"|?*' for character in name)
    ):
        raise ValueError("filename must be a plain .xlsx filename")
    return name


def _validate_sheet_name(value: str) -> str:
    name = value.strip()
    if not name or len(name) > 31 or any(character in "[]:*?/\\" for character in name):
        raise ValueError("sheet name is invalid")
    return name


def _validate_output_prefix(value: str | None) -> str | None:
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


def _reject_formula(value: ScalarValue) -> ScalarValue:
    if isinstance(value, str) and value.lstrip().startswith("="):
        raise ValueError("formula values are not allowed")
    return value


def _validate_a1_address(value: str) -> str:
    address = value.strip().upper().replace("$", "")
    match = _A1_PATTERN.fullmatch(address)
    if match is None:
        raise ValueError("cell must be a single A1 address")
    column, row = _a1_coordinates(match)
    if column > 16_384 or row > 1_048_576:
        raise ValueError("cell is outside Excel worksheet bounds")
    return address


def _a1_coordinates(match: re.Match[str]) -> tuple[int, int]:
    column_letters, row_text = match.groups()
    column = 0
    for character in column_letters:
        column = column * 26 + ord(character) - ord("A") + 1
    return column, int(row_text)


def _validate_a1_range(value: str) -> str:
    cell_range = value.strip().upper()
    match = _A1_RANGE_PATTERN.fullmatch(cell_range)
    if match is None:
        raise ValueError("range must be an A1 cell or rectangular A1 range")
    start, end = match.groups()
    normalized_start = _validate_a1_address(start)
    normalized_end = _validate_a1_address(end or start)
    start_match = _A1_PATTERN.fullmatch(normalized_start)
    end_match = _A1_PATTERN.fullmatch(normalized_end)
    assert start_match is not None and end_match is not None
    start_column, start_row = _a1_coordinates(start_match)
    end_column, end_row = _a1_coordinates(end_match)
    if start_column > end_column or start_row > end_row:
        raise ValueError("range start must be above and to the left of range end")
    return normalized_start if normalized_start == normalized_end else f"{normalized_start}:{normalized_end}"


class ReadExcelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_url: str = Field(min_length=1)
    filename: str
    sheet_names: list[str] | None = None
    max_rows: int | None = Field(default=None, ge=1)

    _filename = field_validator("filename")(_validate_xlsx_filename)

    @field_validator("sheet_names")
    @classmethod
    def normalize_sheet_names(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        result: list[str] = []
        for item in value:
            name = _validate_sheet_name(item)
            if name not in result:
                result.append(name)
        if not result:
            raise ValueError("sheet_names must not be empty")
        return result


class ExcelToContentInput(ReadExcelInput):
    ranges: dict[str, str] | None = None
    output_format: Literal["json", "markdown"] = "json"

    @field_validator("ranges")
    @classmethod
    def normalize_ranges(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        if not value:
            raise ValueError("ranges must not be empty")
        result: dict[str, str] = {}
        for raw_sheet_name, raw_range in value.items():
            sheet_name = _validate_sheet_name(raw_sheet_name)
            if sheet_name in result:
                raise ValueError("ranges contains duplicate sheet names")
            result[sheet_name] = _validate_a1_range(raw_range)
        return result

    @model_validator(mode="after")
    def validate_selected_sheets(self) -> "ExcelToContentInput":
        if self.ranges is not None and self.sheet_names is not None:
            unknown = set(self.ranges) - set(self.sheet_names)
            if unknown:
                raise ValueError("ranges must only reference selected sheet_names")
        return self


class WriteExcelRowsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_url: str = Field(min_length=1)
    filename: str
    sheet_name: str
    header_row: int = Field(ge=1)
    rows: list[dict[str, ScalarValue]] = Field(min_length=1)
    mode: Literal["append"] = "append"
    output_prefix: str | None = None
    download_url_expiry_seconds: int = Field(default=3600, ge=60, le=86_400)

    _filename = field_validator("filename")(_validate_xlsx_filename)
    _sheet_name = field_validator("sheet_name")(_validate_sheet_name)

    @field_validator("rows")
    @classmethod
    def validate_rows(cls, value: list[dict[str, ScalarValue]]) -> list[dict[str, ScalarValue]]:
        for row in value:
            if not row:
                raise ValueError("rows must contain non-empty objects")
            for header, item in row.items():
                if not header.strip():
                    raise ValueError("row headers must not be blank")
                _reject_formula(item)
        return value

    _output_prefix = field_validator("output_prefix")(_validate_output_prefix)


class CellWriteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cell: str
    value: ScalarValue = None

    @field_validator("cell")
    @classmethod
    def validate_cell(cls, value: str) -> str:
        return _validate_a1_address(value)

    @field_validator("value")
    @classmethod
    def reject_formula(cls, value: ScalarValue) -> ScalarValue:
        return _reject_formula(value)


class WriteExcelCellsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_url: str = Field(min_length=1)
    filename: str
    sheet_name: str
    writes: list[CellWriteInput] = Field(min_length=1)
    output_prefix: str | None = None
    download_url_expiry_seconds: int = Field(default=3600, ge=60, le=86_400)

    _filename = field_validator("filename")(_validate_xlsx_filename)
    _sheet_name = field_validator("sheet_name")(_validate_sheet_name)
    _output_prefix = field_validator("output_prefix")(_validate_output_prefix)


class ExcelCell(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str
    value: ScalarValue = None
    data_type: str
    is_formula: bool = False


class ExcelSheet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    state: str
    used_range: str
    selected_range: str | None = None
    max_row: int = Field(ge=1)
    max_column: int = Field(ge=1)
    merged_ranges: list[str] = Field(default_factory=list)
    freeze_panes: str | None = None
    header_candidates: list[int] = Field(default_factory=list)
    cells: list[list[ExcelCell]] = Field(default_factory=list)


class WorkbookReadResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    sheets: list[ExcelSheet]
    warnings: list[str] = Field(default_factory=list)


class ExcelContentResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    output_format: Literal["json", "markdown"]
    sheets: list[ExcelSheet] | None = None
    content: str | None = None
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_format_payload(self) -> "ExcelContentResult":
        if self.output_format == "json" and self.sheets is None:
            raise ValueError("json output requires sheets")
        if self.output_format == "markdown" and self.content is None:
            raise ValueError("markdown output requires content")
        return self


class ExcelColumnDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=255)
    data_type: Literal[
        "auto", "string", "integer", "number", "boolean", "date", "datetime"
    ] = "auto"
    number_format: str | None = Field(default=None, max_length=100)
    width: float | None = Field(default=None, ge=3, le=100)

    @field_validator("key", "title")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("column key and title must not be blank")
        return normalized


class ExcelSheetContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    columns: list[ExcelColumnDefinition] = Field(min_length=1)
    rows: list[dict[str, ScalarValue]] = Field(default_factory=list)
    freeze_header: bool = True
    auto_filter: bool = True

    _name = field_validator("name")(_validate_sheet_name)

    @model_validator(mode="after")
    def validate_table(self) -> "ExcelSheetContent":
        keys = [column.key for column in self.columns]
        titles = [column.title for column in self.columns]
        if len(keys) != len(set(keys)) or len(titles) != len(set(titles)):
            raise ValueError("column keys and titles must be unique")
        allowed = set(keys)
        for row in self.rows:
            if not row:
                raise ValueError("rows must contain non-empty objects")
            if not set(row).issubset(allowed):
                raise ValueError("row contains an unknown column key")
            for value in row.values():
                _reject_formula(value)
        return self


class ContentToExcelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    sheets: list[ExcelSheetContent] = Field(min_length=1)
    style_template: Literal["company-default", "plain"] = "company-default"
    output_prefix: str | None = None
    download_url_expiry_seconds: int = Field(default=3600, ge=60, le=86_400)

    _filename = field_validator("filename")(_validate_xlsx_filename)
    _output_prefix = field_validator("output_prefix")(_validate_output_prefix)

    @field_validator("sheets")
    @classmethod
    def validate_sheet_names(cls, value: list[ExcelSheetContent]) -> list[ExcelSheetContent]:
        names = [sheet.name for sheet in value]
        if len(names) != len(set(names)):
            raise ValueError("sheet names must be unique")
        return value


class SetCellsOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["set_cells"]
    sheet_name: str
    writes: list[CellWriteInput] = Field(min_length=1)

    _sheet_name = field_validator("sheet_name")(_validate_sheet_name)


class AppendRowsOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["append_rows"]
    sheet_name: str
    header_row: int = Field(ge=1, le=1_048_576)
    rows: list[dict[str, ScalarValue]] = Field(min_length=1)

    _sheet_name = field_validator("sheet_name")(_validate_sheet_name)

    @field_validator("rows")
    @classmethod
    def validate_rows(cls, value: list[dict[str, ScalarValue]]) -> list[dict[str, ScalarValue]]:
        for row in value:
            if not row:
                raise ValueError("rows must contain non-empty objects")
            for header, item in row.items():
                if not header.strip():
                    raise ValueError("row headers must not be blank")
                _reject_formula(item)
        return value


class FillNamedRangesOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["fill_named_ranges"]
    values: dict[str, ScalarValue] = Field(min_length=1)

    @field_validator("values")
    @classmethod
    def validate_values(cls, value: dict[str, ScalarValue]) -> dict[str, ScalarValue]:
        result: dict[str, ScalarValue] = {}
        for raw_name, item in value.items():
            name = raw_name.strip()
            if not _DEFINED_NAME_PATTERN.fullmatch(name):
                raise ValueError("defined name is invalid")
            _reject_formula(item)
            result[name] = item
        return result


class ReplaceRangeOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["replace_range"]
    sheet_name: str
    start_cell: str
    rows: list[list[ScalarValue]] = Field(min_length=1)

    _sheet_name = field_validator("sheet_name")(_validate_sheet_name)
    _start_cell = field_validator("start_cell")(_validate_a1_address)

    @field_validator("rows")
    @classmethod
    def validate_rows(cls, value: list[list[ScalarValue]]) -> list[list[ScalarValue]]:
        width = len(value[0]) if value else 0
        if width == 0 or any(len(row) != width for row in value):
            raise ValueError("replace_range rows must form a non-empty rectangle")
        for row in value:
            for item in row:
                _reject_formula(item)
        return value


TemplateOperation = Annotated[
    SetCellsOperation | AppendRowsOperation | FillNamedRangesOperation | ReplaceRangeOperation,
    Field(discriminator="type"),
]


class FillExcelTemplateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_url: str = Field(min_length=1)
    filename: str
    operations: list[TemplateOperation] = Field(min_length=1)
    output_prefix: str | None = None
    download_url_expiry_seconds: int = Field(default=3600, ge=60, le=86_400)

    _filename = field_validator("filename")(_validate_xlsx_filename)
    _output_prefix = field_validator("output_prefix")(_validate_output_prefix)


class ExcelOutputResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_object_name: str
    download_url: str
    filename: str
    size_bytes: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    modified_sheets: list[str] = Field(default_factory=list)
    written_cells: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ExcelWriteResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_object_name: str
    download_url: str
    modified_sheet: str
    written_cells: list[str]
    warnings: list[str] = Field(default_factory=list)
