"""Strict public result models shared by every result-enabled tool."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.request_context import public_request_id

T = TypeVar("T")

MAX_SOURCE_CODE_LENGTH = 64
MAX_SOURCE_NAME_LENGTH = 128
MAX_SOURCE_REF_LENGTH = 256


class TruncationReason(str, Enum):
    """Why a successful list result is only a partial delivery."""

    ROW_LIMIT = "row_limit"
    SIZE_LIMIT = "size_limit"
    PAGINATION = "pagination"


class ResultSource(BaseModel):
    """One public business-system identity; never a technical adapter address."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(
        min_length=1,
        max_length=MAX_SOURCE_CODE_LENGTH,
        description="业务系统的稳定公开标识，非空，最多 64 个字符。",
    )
    name: str = Field(
        min_length=1,
        max_length=MAX_SOURCE_NAME_LENGTH,
        description="业务系统的公开名称，非空，最多 128 个字符。",
    )

    @field_validator("code", "name")
    @classmethod
    def non_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("source code and name must not be blank")
        return value


class ResultMeta(BaseModel):
    """Public provenance and invocation identity attached to one successful result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sources: list[ResultSource] = Field(
        min_length=1,
        max_length=16,
        description="产生本次数据的业务来源，至少 1 项，按声明顺序排列。",
    )
    data_time: datetime | None = Field(
        description="可信业务数据时间（ISO 8601，带时区）；证据不明时为 null，不用请求时间代替。",
    )
    generated_at: datetime = Field(
        description="模板生成本次结果的 UTC 时间（ISO 8601，带时区）。",
    )
    request_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^\S+$",
        description="服务端为本次工具调用生成的公开追溯标识，不取自调用方请求。",
    )
    source_ref: str | None = Field(
        default=None,
        max_length=MAX_SOURCE_REF_LENGTH,
        description="业务审核过的可选公开引用；未知时为 null，禁止内部主键或签名地址。",
    )

    @field_validator("data_time")
    @classmethod
    def data_time_is_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("data_time must include a timezone")
        return value

    @field_validator("generated_at")
    @classmethod
    def generated_at_is_utc(cls, value: datetime) -> datetime:
        if value.utcoffset() != timedelta(0):
            raise ValueError("generated_at must be a UTC time with a timezone")
        return value.astimezone(timezone.utc)

    @field_validator("source_ref")
    @classmethod
    def source_ref_non_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("source_ref must be omitted or non-blank")
        return value


def build_result_meta(
    *,
    sources: list[ResultSource],
    data_time: datetime | None,
    source_ref: str | None = None,
) -> ResultMeta:
    """Build metadata from business facts and the current call's public identity."""
    request_id = public_request_id.get()
    if request_id is None:
        raise RuntimeError("build_result_meta requires an active result tool call")
    return ResultMeta(
        sources=sources,
        data_time=data_time,
        generated_at=datetime.now(timezone.utc),
        request_id=request_id,
        source_ref=source_ref,
    )


class PageInfo(BaseModel):
    """Optional cursor contract for tools that explicitly expose external pagination."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    has_next: bool = Field(description="本次交付之后是否还有可继续读取的下一页。")
    next_cursor: str | None = Field(
        default=None,
        min_length=1,
        max_length=2048,
        pattern=r"^\S+$",
        description="可从实际交付位置安全续读的不透明游标；无安全位置时为 null。",
    )

    @model_validator(mode="after")
    def cursor_only_when_more(self) -> "PageInfo":
        if not self.has_next and self.next_cursor is not None:
            raise ValueError("next_cursor must be null when has_next is false")
        return self


class ListResult(BaseModel, Generic[T]):
    """Common completeness facts for one named public list result."""

    model_config = ConfigDict(extra="forbid")

    items: list[T] = Field(description="本次实际交付的有序记录。")
    count: int = Field(ge=0, description="本次实际交付的记录数，单位条，必须等于 items 长度。")
    total: int | None = Field(
        description="同一查询范围和授权范围内的可信总数，单位条；完整列表等于 count，未知为 null。",
    )
    truncated: bool = Field(description="是否还有未交付的记录；true 表示只是部分结果。")
    truncation_reason: TruncationReason | None = Field(
        description="部分交付的主要原因：row_limit、size_limit 或 pagination；完整时为 null。",
    )
    result_meta: ResultMeta = Field(description="本次结果的来源、时间与公开调用标识。")

    @model_validator(mode="after")
    def consistent_completeness(self) -> "ListResult[T]":
        if self.count != len(self.items):
            raise ValueError("count must equal len(items)")
        if self.truncated and self.truncation_reason is None:
            raise ValueError("a truncated list must state truncation_reason")
        if not self.truncated and self.truncation_reason is not None:
            raise ValueError("a complete list must have null truncation_reason")
        if not self.truncated and self.total != self.count:
            raise ValueError("a complete list must have total equal to count")
        if self.total is not None:
            if self.total < self.count:
                raise ValueError("total must not be less than count")
            if (
                self.truncated
                and self.truncation_reason is not TruncationReason.PAGINATION
                and self.total <= self.count
            ):
                raise ValueError("a partial non-paginated list must have total greater than count")
        return self
