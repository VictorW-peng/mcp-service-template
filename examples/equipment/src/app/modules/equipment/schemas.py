"""Public equipment tool models and the internal ownership records."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.extensions import ListResult, ResultMeta


class DeviceRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    workshop_id: str = Field(min_length=1, description="设备所属车间编号，只能是 W01。")
    device_id: str = Field(min_length=1, description="设备编号，只能是 A08 或 B09。")

    @field_validator("workshop_id", "device_id")
    @classmethod
    def non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("device identifier must not be blank")
        return stripped


class DeviceStatusRecord(BaseModel):
    """Internal upstream status record; the public model requires result_meta."""

    model_config = ConfigDict(extra="ignore")
    workshop_id: str = Field(min_length=1)
    device_id: str = Field(min_length=1)
    status: str = Field(min_length=1)
    data_time: datetime | None = None

    @field_validator("status")
    @classmethod
    def non_empty_status(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("status must not be blank")
        return stripped

    @field_validator("data_time")
    @classmethod
    def data_time_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("data_time must include a timezone")
        return value


class DeviceStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workshop_id: str = Field(description="设备所属车间编号。")
    device_id: str = Field(description="设备编号。")
    status: str = Field(description="设备当前状态的非空文本。")
    result_meta: ResultMeta = Field(description="本次结果的来源、时间与公开调用标识。")

    @field_validator("status")
    @classmethod
    def non_empty_status(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("status must not be blank")
        return stripped


class Alarm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alarm_ref: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$", description="单次告警的公开引用。")
    alarm_code: str = Field(min_length=1, description="告警编码。")
    level: str = Field(min_length=1, description="告警级别。")
    message: str = Field(min_length=1, description="可公开的告警说明。")
    occurred_at: datetime = Field(description="告警实际发生时间，ISO 8601 且带时区。")

    @field_validator("occurred_at")
    @classmethod
    def timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value


class AlarmResult(ListResult[Alarm]):
    """Named public list result for the equipment alarm query.

    The descriptions of fields inherited from ListResult keep the original 1.2
    wording because a definition-version upgrade must not rewrite existing field
    documentation.
    """

    items: list[Alarm] = Field(
        description="本次实际返回的告警，按发生时间倒序、唯一键升序排列。"
    )
    count: int = Field(
        ge=0,
        description="本次实际返回的告警数，单位条，等于 items 的长度。",
    )
    truncated: bool = Field(description="是否还有未交付的告警；true 表示结果被截断。")


class AlarmRecord(BaseModel):
    """Internal upstream record: ownership and sort key are removed before output."""

    model_config = ConfigDict(extra="ignore")
    workshop_id: str = Field(min_length=1)
    device_id: str = Field(min_length=1)
    alarm_id: str = Field(min_length=1)
    alarm_ref: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$", description="单次告警的公开引用。")
    alarm_code: str = Field(min_length=1)
    level: str = Field(min_length=1)
    message: str = Field(min_length=1)
    occurred_at: datetime

    @field_validator("occurred_at")
    @classmethod
    def timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value

    def public_alarm(self) -> Alarm:
        return Alarm(
            alarm_ref=self.alarm_ref,
            alarm_code=self.alarm_code,
            level=self.level,
            message=self.message,
            occurred_at=self.occurred_at,
        )


class AcknowledgeAlarmResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alarm_ref: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    acknowledged: Literal[True]
    result_meta: ResultMeta


class AlarmPage(BaseModel):
    """Internal page returned by a gateway; has_more is trusted evidence."""

    model_config = ConfigDict(frozen=True)
    items: tuple[AlarmRecord, ...] = ()
    has_more: bool
    total: int | None = Field(default=None, ge=0)
    data_time: datetime | None = None

    @field_validator("data_time")
    @classmethod
    def data_time_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("data_time must include a timezone")
        return value
